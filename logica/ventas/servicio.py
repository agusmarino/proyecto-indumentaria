"""Implementacion del servicio de Ventas: Realizar una venta, Realizar un cambio, Anular una venta, Gestionar promociones, Registrar pago y Emitir comprobante fiscal (CU 6.1, 6.2, 6.10, 6.11 y 6.14)."""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal, ROUND_HALF_UP
import logging
import uuid
from uuid import UUID

from sqlalchemy.orm import Session

from acceso_datos import Comprobante, ItemVenta, Pago, Venta
from integracion_arca import DOC_TIPO_CONSUMIDOR_FINAL, ComprobanteEmitidoARCA
from logica.caja import MedioPago
from logica.catalogo import ErrorDatosProductoInvalidos, ErrorProductoNoEncontrado
from logica.stock import (
    DatosAjusteStock,
    ErrorProductoStockNoEncontrado,
    ErrorStockInsuficiente,
)
from logica.usuarios import Permiso, RolUsuario
from logica.ventas._anulaciones import _AnulacionesMixin
from logica.ventas._base import _BaseServicioVentas
from logica.ventas._cambios import _CambiosMixin
from logica.ventas._estado import (
    CERO,
    CIEN,
    CUANTIZACION_MONEDA,
    DobleEmisionComprobantes,
    _RenglonEnCurso,
    _VentaEnCursoInterna,
    ahora_buenos_aires,
)
from logica.ventas._promociones import _PromocionesMixin
from logica.ventas._validaciones import (
    calcular_precio_unitario_item,
    normalizar_codigo,
    normalizar_decimal_no_negativo,
    validar_cantidad_positiva,
)
from logica.ventas.errores import (
    ErrorDatosVentaInvalidos,
    ErrorPagoExcedeTotal,
    ErrorPagoInsuficiente,
    ErrorPagoInvalidoVenta,
    ErrorProductoNoDisponibleVenta,
    ErrorStockInsuficienteVenta,
    ErrorVentaEnCursoNoEncontrada,
)
from logica.ventas.modelos import (
    DatosComprobanteVenta,
    DatosItemVenta,
    DatosPagoVenta,
    DatosVenta,
    DatosVentaEnCurso,
    ItemVentaEntrada,
    TipoComprobanteVenta,
)

__all__ = ["DobleEmisionComprobantes", "ServicioVentas"]

logger = logging.getLogger("indumentaria.logica.ventas")


class ServicioVentas(
    _PromocionesMixin,
    _CambiosMixin,
    _AnulacionesMixin,
    _BaseServicioVentas,
):
    """Implementacion de la interfaz ``GestionVentas`` (CU 6.1, 6.2, 6.10, 6.11 y 6.14)."""

    def iniciar_venta(
        self,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Inicia una nueva venta verificando usuario autenticado, permiso y caja abierta (CU 6.1 paso 1)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        jornada = self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)

        venta_interna = _VentaEnCursoInterna(
            id=uuid.uuid4(),
            jornada_id=jornada.id,
            usuario_id=actor_id,
        )
        self._ventas_en_curso[venta_interna.id] = venta_interna
        self._gestion_caja.registrar_inicio_operacion()

        logger.info(
            "Venta en curso iniciada (venta_id=%s, jornada_id=%s) por actor_id=%s.",
            venta_interna.id,
            jornada.id,
            actor_id,
        )
        return self._construir_datos_venta_en_curso(venta_interna)

    def obtener_venta_en_curso(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Devuelve el estado actual de una venta en curso."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)
        return self._construir_datos_venta_en_curso(venta_interna)

    def agregar_producto_a_venta(
        self,
        venta_id: UUID,
        codigo_producto: str,
        cantidad: int = 1,
        *,
        actor_id: UUID,
        precio_unitario: Decimal | None = None,
        porcentaje_descuento: Decimal | None = None,
        monto_descuento_unitario: Decimal | None = None,
    ) -> DatosVentaEnCurso:
        """Agrega un producto por codigo, verifica stock y recalcula el total (CU 6.1 pasos 2 y 3)."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_VENTA
        )
        venta_interna = self._obtener_venta_interna(venta_id)

        codigo_limpio = normalizar_codigo(codigo_producto)
        cantidad_valida = validar_cantidad_positiva(cantidad, "cantidad")

        try:
            producto = self._gestion_catalogo.obtener_producto(
                codigo_limpio, actor_id=actor_id
            )
        except (ErrorProductoNoEncontrado, ErrorDatosProductoInvalidos) as exc:
            logger.warning(
                "Rechazo al agregar producto a venta (CU 6.1 Extension 2a): codigo '%s' inexistente o no disponible.",
                codigo_limpio,
            )
            raise ErrorProductoNoDisponibleVenta(codigo_limpio) from exc

        if not producto.activo:
            logger.warning(
                "Rechazo al agregar producto a venta (CU 6.1 Extension 2a): codigo '%s' desactivado.",
                codigo_limpio,
            )
            raise ErrorProductoNoDisponibleVenta(codigo_limpio)

        precio_calculado = calcular_precio_unitario_item(
            producto.precio_venta,
            precio_unitario=precio_unitario,
            porcentaje_descuento=porcentaje_descuento,
            monto_descuento_unitario=monto_descuento_unitario,
        )
        tiene_ajuste_explicito = any(
            opt is not None
            for opt in (precio_unitario, porcentaje_descuento, monto_descuento_unitario)
        )

        cantidad_previa = sum(
            r.cantidad
            for r in venta_interna.renglones
            if r.codigo_producto == codigo_limpio
        )
        cantidad_total_solicitada = cantidad_previa + cantidad_valida
        stock_disponible = producto.stock

        if stock_disponible <= 0 or cantidad_total_solicitada > stock_disponible:
            es_admin = actor.rol == RolUsuario.ADMINISTRADOR
            logger.warning(
                "Bloqueo por stock insuficiente en venta (CU 6.1 Extension 2b): codigo='%s', disponible=%d, solicitado=%d, actor_rol=%s.",
                codigo_limpio,
                stock_disponible,
                cantidad_total_solicitada,
                actor.rol.value,
            )
            raise ErrorStockInsuficienteVenta(
                codigo_producto=codigo_limpio,
                stock_disponible=stock_disponible,
                cantidad_solicitada=cantidad_total_solicitada,
                ofrece_ajuste_stock=es_admin,
            )

        renglon_existente = next(
            (r for r in venta_interna.renglones if r.codigo_producto == codigo_limpio),
            None,
        )
        if renglon_existente is not None:
            renglon_existente.cantidad += cantidad_valida
            if tiene_ajuste_explicito:
                renglon_existente.precio_unitario_base = precio_calculado
        else:
            venta_interna.renglones.append(
                _RenglonEnCurso(
                    codigo_producto=producto.codigo,
                    nombre=producto.nombre,
                    talle=producto.talle,
                    cantidad=cantidad_valida,
                    precio_lista=producto.precio_venta.quantize(CUANTIZACION_MONEDA),
                    precio_unitario_base=precio_calculado,
                )
            )

        return self._construir_datos_venta_en_curso(venta_interna)

    def quitar_producto_de_venta(
        self,
        venta_id: UUID,
        codigo_producto: str,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Quita un renglon de producto de la venta en curso y recalcula el total."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)
        codigo_limpio = normalizar_codigo(codigo_producto)

        indice = next(
            (
                idx
                for idx, r in enumerate(venta_interna.renglones)
                if r.codigo_producto == codigo_limpio
            ),
            None,
        )
        if indice is None:
            raise ErrorDatosVentaInvalidos(
                f"El producto '{codigo_limpio}' no se encuentra en la venta en curso."
            )

        venta_interna.renglones.pop(indice)
        if venta_interna.monto_descuento_global is not None:
            subtotal_base = sum(
                (r.precio_unitario_base * r.cantidad for r in venta_interna.renglones),
                CERO,
            ).quantize(CUANTIZACION_MONEDA)
            if venta_interna.monto_descuento_global > subtotal_base:
                venta_interna.monto_descuento_global = subtotal_base

        return self._construir_datos_venta_en_curso(venta_interna)

    def actualizar_cantidad_producto_en_venta(
        self,
        venta_id: UUID,
        codigo_producto: str,
        cantidad_nueva: int,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Actualiza la cantidad de un renglon en la venta en curso (o lo quita si es 0) verificando stock."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_VENTA
        )
        venta_interna = self._obtener_venta_interna(venta_id)
        codigo_limpio = normalizar_codigo(codigo_producto)

        if isinstance(cantidad_nueva, bool) or not isinstance(cantidad_nueva, int):
            raise ErrorDatosVentaInvalidos(
                "El campo 'cantidad_nueva' debe ser un numero entero."
            )
        if cantidad_nueva < 0:
            raise ErrorDatosVentaInvalidos(
                "El campo 'cantidad_nueva' no puede ser negativo."
            )
        if cantidad_nueva == 0:
            return self.quitar_producto_de_venta(
                venta_id, codigo_limpio, actor_id=actor_id
            )

        renglon_existente = next(
            (r for r in venta_interna.renglones if r.codigo_producto == codigo_limpio),
            None,
        )
        if renglon_existente is None:
            raise ErrorDatosVentaInvalidos(
                f"El producto '{codigo_limpio}' no se encuentra en la venta en curso."
            )

        try:
            producto = self._gestion_catalogo.obtener_producto(
                codigo_limpio, actor_id=actor_id
            )
        except (ErrorProductoNoEncontrado, ErrorDatosProductoInvalidos) as exc:
            raise ErrorProductoNoDisponibleVenta(codigo_limpio) from exc

        if not producto.activo:
            raise ErrorProductoNoDisponibleVenta(codigo_limpio)

        if producto.stock <= 0 or cantidad_nueva > producto.stock:
            es_admin = actor.rol == RolUsuario.ADMINISTRADOR
            raise ErrorStockInsuficienteVenta(
                codigo_producto=codigo_limpio,
                stock_disponible=producto.stock,
                cantidad_solicitada=cantidad_nueva,
                ofrece_ajuste_stock=es_admin,
            )

        renglon_existente.cantidad = cantidad_nueva
        if venta_interna.monto_descuento_global is not None:
            subtotal_base = sum(
                (r.precio_unitario_base * r.cantidad for r in venta_interna.renglones),
                CERO,
            ).quantize(CUANTIZACION_MONEDA)
            if venta_interna.monto_descuento_global > subtotal_base:
                venta_interna.monto_descuento_global = subtotal_base

        return self._construir_datos_venta_en_curso(venta_interna)

    def aplicar_descuento_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        porcentaje_descuento: Decimal | None = None,
        monto_descuento: Decimal | None = None,
    ) -> DatosVentaEnCurso:
        """Aplica o actualiza un descuento global sobre la venta en curso sin alterar el catalogo."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)

        if porcentaje_descuento is not None and monto_descuento is not None:
            raise ErrorDatosVentaInvalidos(
                "No se puede indicar simultaneamente porcentaje_descuento y monto_descuento global."
            )

        if porcentaje_descuento is not None:
            porc = normalizar_decimal_no_negativo(
                porcentaje_descuento, "porcentaje_descuento"
            )
            if porc > CIEN:
                raise ErrorDatosVentaInvalidos(
                    "El porcentaje de descuento global no puede superar el 100%."
                )
            venta_interna.porcentaje_descuento_global = porc
            venta_interna.monto_descuento_global = None
        elif monto_descuento is not None:
            monto = normalizar_decimal_no_negativo(
                monto_descuento, "monto_descuento"
            )
            subtotal_base = sum(
                (r.precio_unitario_base * r.cantidad for r in venta_interna.renglones),
                CERO,
            ).quantize(CUANTIZACION_MONEDA)
            if venta_interna.renglones and monto > subtotal_base:
                raise ErrorDatosVentaInvalidos(
                    f"El monto de descuento global ({monto}) no puede superar el subtotal de la venta ({subtotal_base})."
                )
            venta_interna.monto_descuento_global = monto
            venta_interna.porcentaje_descuento_global = None
        else:
            venta_interna.porcentaje_descuento_global = None
            venta_interna.monto_descuento_global = None

        return self._construir_datos_venta_en_curso(venta_interna)

    def seleccionar_comprobante_venta(
        self,
        venta_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str,
        *,
        actor_id: UUID,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosVentaEnCurso:
        """Elige el tipo de comprobante (factura_b o ticket_no_fiscal) para la venta en curso (CU 6.1 paso 4 y Extension 4a)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)
        tipo_valido = self._validar_tipo_comprobante_habilitado(tipo_comprobante)
        venta_interna.tipo_comprobante = tipo_valido
        venta_interna.doc_tipo_comprador = doc_tipo
        venta_interna.doc_nro_comprador = doc_nro
        return self._construir_datos_venta_en_curso(venta_interna)

    def registrar_pago_en_venta(
        self,
        venta_id: UUID,
        medio_pago: MedioPago | str,
        importe: Decimal,
        *,
        actor_id: UUID,
        promocion_id: UUID | None = None,
    ) -> DatosVentaEnCurso:
        """Registra un medio de pago y su importe en la venta en curso (CU 6.1 paso 5, 5a, 5b y 6.14)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)

        pago_valido = self._crear_pago_validado(
            medio_pago, importe, promocion_id=promocion_id
        )
        venta_interna.pagos.append(pago_valido)
        return self._construir_datos_venta_en_curso(venta_interna)

    def reemplazar_pagos_en_venta(
        self,
        venta_id: UUID,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ],
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Reemplaza la lista de pagos de la venta en curso (util para ajustar pagos tras Extension 6a)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)

        pagos_normalizados = self._normalizar_secuencia_pagos(pagos)
        venta_interna.pagos = list(pagos_normalizados)
        return self._construir_datos_venta_en_curso(venta_interna)

    def confirmar_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ]
        | None = None,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
        doc_tipo: int | None = None,
        doc_nro: int | None = None,
    ) -> DatosVenta:
        """Verifica pagos, solicita CAE a ARCA si es factura_b, registra la venta, descuenta stock y emite el comprobante (CU 6.1 pasos 6 a 9)."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_VENTA
        )
        venta_interna = self._obtener_venta_interna(venta_id)

        if not venta_interna.renglones:
            raise ErrorDatosVentaInvalidos(
                "No se puede confirmar una venta sin productos agregados."
            )

        if tipo_comprobante is not None:
            venta_interna.tipo_comprobante = (
                self._validar_tipo_comprobante_habilitado(tipo_comprobante)
            )
        else:
            self._validar_tipo_comprobante_habilitado(venta_interna.tipo_comprobante)

        if doc_tipo is not None:
            venta_interna.doc_tipo_comprador = doc_tipo
        if doc_nro is not None:
            venta_interna.doc_nro_comprador = doc_nro

        if pagos is not None:
            if not pagos:
                raise ErrorPagoInsuficiente(
                    total_venta=self._construir_datos_venta_en_curso(venta_interna).total,
                    total_pagado=CERO,
                )
            venta_interna.pagos = list(self._normalizar_secuencia_pagos(pagos))
        else:
            self._revalidar_promociones_pagos(venta_interna.pagos)

        estado_calculado = self._construir_datos_venta_en_curso(venta_interna)

        if estado_calculado.total_pagado < estado_calculado.total:
            logger.warning(
                "Confirmacion de venta rechazada (CU 6.1 Extension 6a): pagos=%s < total=%s (venta_id=%s).",
                estado_calculado.total_pagado,
                estado_calculado.total,
                venta_id,
            )
            raise ErrorPagoInsuficiente(
                total_venta=estado_calculado.total,
                total_pagado=estado_calculado.total_pagado,
            )

        if estado_calculado.total_pagado > estado_calculado.total:
            logger.warning(
                "Confirmacion de venta rechazada (Subfuncion 6.14): pagos=%s > total=%s (venta_id=%s).",
                estado_calculado.total_pagado,
                estado_calculado.total,
                venta_id,
            )
            raise ErrorPagoExcedeTotal(
                total_venta=estado_calculado.total,
                total_pagado=estado_calculado.total_pagado,
            )

        jornada_abierta = self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)
        venta_interna.jornada_id = jornada_abierta.id

        for item_calc in estado_calculado.items:
            try:
                prod_actual = self._gestion_catalogo.obtener_producto(
                    item_calc.codigo_producto, actor_id=actor_id
                )
            except ErrorProductoNoEncontrado as exc:
                raise ErrorProductoNoDisponibleVenta(item_calc.codigo_producto) from exc

            if not prod_actual.activo:
                raise ErrorProductoNoDisponibleVenta(item_calc.codigo_producto)

            if prod_actual.stock <= 0 or prod_actual.stock < item_calc.cantidad:
                raise ErrorStockInsuficienteVenta(
                    codigo_producto=item_calc.codigo_producto,
                    stock_disponible=prod_actual.stock,
                    cantidad_solicitada=item_calc.cantidad,
                    ofrece_ajuste_stock=(actor.rol == RolUsuario.ADMINISTRADOR),
                )

        comprobante_arca: ComprobanteEmitidoARCA | None = None
        if estado_calculado.tipo_comprobante == TipoComprobanteVenta.FACTURA_B:
            comprobante_arca = self._solicitar_factura_b_arca(
                venta_id=venta_id,
                importe_total=estado_calculado.total,
                doc_tipo=estado_calculado.doc_tipo_comprador,
                doc_nro=estado_calculado.doc_nro_comprador,
            )

        pares_descuento = [
            (item.codigo_producto, item.cantidad) for item in estado_calculado.items
        ]
        try:
            self._gestion_stock.descontar_stock(pares_descuento, actor_id=actor_id)
        except ErrorStockInsuficiente as exc:
            raise ErrorStockInsuficienteVenta(
                codigo_producto=exc.codigo_producto,
                stock_disponible=exc.stock_disponible,
                cantidad_solicitada=exc.cantidad_solicitada,
                ofrece_ajuste_stock=(actor.rol == RolUsuario.ADMINISTRADOR),
            ) from exc
        except ErrorProductoStockNoEncontrado as exc:
            raise ErrorProductoNoDisponibleVenta(
                pares_descuento[0][0], str(exc)
            ) from exc

        try:
            datos_venta = self._persistir_venta_confirmada(
                estado_calculado=estado_calculado,
                jornada_id=jornada_abierta.id,
                actor_id=actor_id,
                comprobante_arca=comprobante_arca,
            )
        except Exception:
            self._revertir_descuento_stock_en_emergencia(pares_descuento)
            raise

        self._ventas_en_curso.pop(venta_id, None)
        self._gestion_caja.registrar_fin_operacion()

        advertencia_imp = self._imprimir_comprobante_seguro(
            datos_venta.comprobante, datos_venta
        )
        if advertencia_imp is not None:
            datos_venta = replace(
                datos_venta, advertencia_impresion=advertencia_imp
            )

        logger.info(
            "Venta confirmada (venta_id=%s, jornada_id=%s, total=%s, comprobante=%s #%d, cae=%s) por actor_id=%s.",
            datos_venta.id,
            datos_venta.jornada_id,
            datos_venta.total,
            getattr(
                datos_venta.comprobante.tipo_comprobante,
                "value",
                datos_venta.comprobante.tipo_comprobante,
            ),
            datos_venta.comprobante.numero_comprobante,
            datos_venta.comprobante.cae,
            actor_id,
        )
        return datos_venta

    def cancelar_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
    ) -> None:
        """Cancela una venta en curso sin registrar nada ni descontar stock (CU 6.1 Extension 2c)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._ventas_en_curso.pop(venta_id, None)
        if venta_interna is None:
            raise ErrorVentaEnCursoNoEncontrada(
                f"No existe una venta en curso activa con id '{venta_id}'."
            )

        self._gestion_caja.registrar_fin_operacion()
        logger.info(
            "Venta en curso cancelada sin efectos (CU 6.1 Extension 2c, venta_id=%s) por actor_id=%s.",
            venta_id,
            actor_id,
        )

    def ajustar_stock_desde_venta(
        self,
        codigo_producto: str,
        cantidad_nueva: int,
        motivo: str = "Ajuste desde venta por stock 0",
        *,
        actor_id: UUID,
    ) -> DatosAjusteStock:
        """Permite al Administrador ajustar el stock de un producto bloqueado en la venta (CU 6.1 Extension 2b)."""
        return self._gestion_stock.ajustar_stock(
            codigo_producto=codigo_producto,
            cantidad_nueva=cantidad_nueva,
            motivo=motivo,
            actor_id=actor_id,
        )

    def realizar_venta(
        self,
        items: Sequence[ItemVentaEntrada | tuple[str, int]],
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ],
        *,
        actor_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str = TipoComprobanteVenta.TICKET_NO_FISCAL,
        porcentaje_descuento_global: Decimal | None = None,
        monto_descuento_global: Decimal | None = None,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosVenta:
        """Ejecuta el flujo completo de una venta en una sola operacion garantizando atomicidad (CU 6.1)."""
        if not items:
            self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
            self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)
            raise ErrorDatosVentaInvalidos(
                "Debe incluir al menos un producto para realizar una venta."
            )

        venta_en_curso = self.iniciar_venta(actor_id=actor_id)
        try:
            for item_raw in items:
                if isinstance(item_raw, ItemVentaEntrada):
                    self.agregar_producto_a_venta(
                        venta_en_curso.id,
                        item_raw.codigo_producto,
                        item_raw.cantidad,
                        actor_id=actor_id,
                        precio_unitario=item_raw.precio_unitario,
                        porcentaje_descuento=item_raw.porcentaje_descuento,
                        monto_descuento_unitario=item_raw.monto_descuento_unitario,
                    )
                elif isinstance(item_raw, tuple) and len(item_raw) == 2:
                    codigo_item, cantidad_item = item_raw
                    self.agregar_producto_a_venta(
                        venta_en_curso.id,
                        codigo_item,
                        cantidad_item,
                        actor_id=actor_id,
                    )
                else:
                    raise ErrorDatosVentaInvalidos(
                        "Cada item de la venta debe ser ItemVentaEntrada o una tupla (codigo_producto, cantidad)."
                    )

            if (
                porcentaje_descuento_global is not None
                or monto_descuento_global is not None
            ):
                self.aplicar_descuento_venta(
                    venta_en_curso.id,
                    actor_id=actor_id,
                    porcentaje_descuento=porcentaje_descuento_global,
                    monto_descuento=monto_descuento_global,
                )

            self.seleccionar_comprobante_venta(
                venta_en_curso.id,
                tipo_comprobante,
                actor_id=actor_id,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
            )

            return self.confirmar_venta(
                venta_en_curso.id,
                actor_id=actor_id,
                pagos=pagos,
            )
        except Exception:
            if venta_en_curso.id in self._ventas_en_curso:
                self.cancelar_venta(venta_en_curso.id, actor_id=actor_id)
            raise

    def _obtener_venta_interna(self, venta_id: UUID) -> _VentaEnCursoInterna:
        """Busca una venta en curso activa o lanza ErrorVentaEnCursoNoEncontrada."""
        venta_interna = self._ventas_en_curso.get(venta_id)
        if venta_interna is None:
            raise ErrorVentaEnCursoNoEncontrada(
                f"No existe una venta en curso activa con id '{venta_id}'."
            )
        return venta_interna

    def _normalizar_secuencia_pagos(
        self,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ],
    ) -> list[DatosPagoVenta]:
        """Valida una secuencia de pagos en formato DatosPagoVenta o tupla (medio, importe[, promocion_id])."""
        if not isinstance(pagos, Sequence) or isinstance(pagos, (str, bytes)):
            raise ErrorPagoInvalidoVenta(
                "Los pagos deben suministrarse como una secuencia de pagos."
            )

        resultado: list[DatosPagoVenta] = []
        for elemento in pagos:
            if isinstance(elemento, DatosPagoVenta):
                resultado.append(self._validar_datos_pago_existente(elemento))
            elif isinstance(elemento, tuple) and len(elemento) == 2:
                medio_raw, importe_raw = elemento
                resultado.append(self._crear_pago_validado(medio_raw, importe_raw))
            elif isinstance(elemento, tuple) and len(elemento) == 3:
                medio_raw, importe_raw, promocion_id_raw = elemento
                resultado.append(
                    self._crear_pago_validado(
                        medio_raw, importe_raw, promocion_id=promocion_id_raw
                    )
                )
            else:
                raise ErrorPagoInvalidoVenta(
                    "Cada pago debe ser una instancia de DatosPagoVenta o una tupla (medio_pago, importe[, promocion_id])."
                )
        return resultado

    @staticmethod
    def _construir_datos_venta_en_curso(
        venta_interna: _VentaEnCursoInterna,
    ) -> DatosVentaEnCurso:
        """Calcula los importes de cada renglon, descuentos, subtotal, total y saldo pendiente (CU 6.1 paso 3)."""
        subtotal_lista = CERO
        subtotal_base = CERO
        for r in venta_interna.renglones:
            subtotal_lista += (r.precio_lista * r.cantidad).quantize(
                CUANTIZACION_MONEDA
            )
            subtotal_base += (r.precio_unitario_base * r.cantidad).quantize(
                CUANTIZACION_MONEDA
            )

        items_calculados: list[DatosItemVenta] = []
        if venta_interna.porcentaje_descuento_global is not None:
            factor = (CIEN - venta_interna.porcentaje_descuento_global) / CIEN
            for r in venta_interna.renglones:
                precio_final = (r.precio_unitario_base * factor).quantize(
                    CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
                )
                sub_renglon = (precio_final * r.cantidad).quantize(
                    CUANTIZACION_MONEDA
                )
                items_calculados.append(
                    DatosItemVenta(
                        codigo_producto=r.codigo_producto,
                        nombre=r.nombre,
                        talle=r.talle,
                        cantidad=r.cantidad,
                        precio_lista=r.precio_lista,
                        precio_unitario=precio_final,
                        subtotal=sub_renglon,
                    )
                )
            subtotal_final = sum(
                (i.subtotal for i in items_calculados), CERO
            ).quantize(CUANTIZACION_MONEDA)
        elif (
            venta_interna.monto_descuento_global is not None
            and venta_interna.renglones
        ):
            descuento_global = venta_interna.monto_descuento_global
            if descuento_global > subtotal_base:
                raise ErrorDatosVentaInvalidos(
                    f"El monto de descuento global ({descuento_global}) supera el subtotal ({subtotal_base})."
                )
            subtotal_final = (subtotal_base - descuento_global).quantize(
                CUANTIZACION_MONEDA
            )
            for r in venta_interna.renglones:
                if subtotal_base > CERO:
                    proporcion = (r.precio_unitario_base * subtotal_final) / subtotal_base
                    precio_final = proporcion.quantize(
                        CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
                    )
                else:
                    precio_final = CERO
                sub_renglon = (precio_final * r.cantidad).quantize(
                    CUANTIZACION_MONEDA
                )
                items_calculados.append(
                    DatosItemVenta(
                        codigo_producto=r.codigo_producto,
                        nombre=r.nombre,
                        talle=r.talle,
                        cantidad=r.cantidad,
                        precio_lista=r.precio_lista,
                        precio_unitario=precio_final,
                        subtotal=sub_renglon,
                    )
                )
            suma_subtotales_items = sum(
                (i.subtotal for i in items_calculados), CERO
            ).quantize(CUANTIZACION_MONEDA)
            diferencia_redondeo = (subtotal_final - suma_subtotales_items).quantize(
                CUANTIZACION_MONEDA
            )
            if diferencia_redondeo != CERO and items_calculados[-1].cantidad == 1:
                ultimo = items_calculados[-1]
                nuevo_precio_ultimo = (
                    ultimo.precio_unitario + diferencia_redondeo
                ).quantize(CUANTIZACION_MONEDA)
                if nuevo_precio_ultimo >= CERO:
                    items_calculados[-1] = DatosItemVenta(
                        codigo_producto=ultimo.codigo_producto,
                        nombre=ultimo.nombre,
                        talle=ultimo.talle,
                        cantidad=ultimo.cantidad,
                        precio_lista=ultimo.precio_lista,
                        precio_unitario=nuevo_precio_ultimo,
                        subtotal=nuevo_precio_ultimo,
                    )
        else:
            for r in venta_interna.renglones:
                sub_renglon = (r.precio_unitario_base * r.cantidad).quantize(
                    CUANTIZACION_MONEDA
                )
                items_calculados.append(
                    DatosItemVenta(
                        codigo_producto=r.codigo_producto,
                        nombre=r.nombre,
                        talle=r.talle,
                        cantidad=r.cantidad,
                        precio_lista=r.precio_lista,
                        precio_unitario=r.precio_unitario_base,
                        subtotal=sub_renglon,
                    )
                )
            subtotal_final = subtotal_base

        descuento_total = max(
            CERO, (subtotal_lista - subtotal_final).quantize(CUANTIZACION_MONEDA)
        )
        recargo_total = sum(
            (p.recargo for p in venta_interna.pagos), CERO
        ).quantize(CUANTIZACION_MONEDA)
        total = (subtotal_final + recargo_total).quantize(CUANTIZACION_MONEDA)
        total_pagado = sum(
            (p.importe for p in venta_interna.pagos), CERO
        ).quantize(CUANTIZACION_MONEDA)
        saldo_pendiente = max(CERO, (total - total_pagado).quantize(CUANTIZACION_MONEDA))

        return DatosVentaEnCurso(
            id=venta_interna.id,
            jornada_id=venta_interna.jornada_id,
            usuario_id=venta_interna.usuario_id,
            items=tuple(items_calculados),
            pagos=tuple(venta_interna.pagos),
            tipo_comprobante=venta_interna.tipo_comprobante,
            subtotal_lista=subtotal_lista,
            descuento_total=descuento_total,
            subtotal=subtotal_final,
            recargo_total=recargo_total,
            total=total,
            total_pagado=total_pagado,
            saldo_pendiente=saldo_pendiente,
            doc_tipo_comprador=venta_interna.doc_tipo_comprador,
            doc_nro_comprador=venta_interna.doc_nro_comprador,
        )

    def _persistir_venta_confirmada(
        self,
        *,
        estado_calculado: DatosVentaEnCurso,
        jornada_id: UUID,
        actor_id: UUID,
        comprobante_arca: ComprobanteEmitidoARCA | None = None,
    ) -> DatosVenta:
        """Persiste en una transaccion las entidades Venta, ItemVenta, Pago y Comprobante."""
        def _operacion_guardar(sesion: Session) -> DatosVenta:
            ahora = ahora_buenos_aires()
            (
                punto_venta_bd,
                numero_comprobante_bd,
                cae_bd,
                vencimiento_cae_bd,
                emitido_en_bd,
            ) = self._resolver_datos_comprobante_para_bd(
                sesion,
                referencia_id=estado_calculado.id,
                ahora=ahora,
                comprobante_arca=comprobante_arca,
            )

            entidad_venta = Venta(
                id=estado_calculado.id,
                jornada_id=jornada_id,
                usuario_id=actor_id,
                fecha_hora=ahora,
                subtotal=estado_calculado.subtotal,
                recargo_total=estado_calculado.recargo_total,
                total=estado_calculado.total,
                estado="completada",
                es_cambio=False,
                saldo_a_favor_aplicado=CERO,
            )
            sesion.add(entidad_venta)
            sesion.flush()

            items_dto: list[DatosItemVenta] = []
            for item in estado_calculado.items:
                entidad_item = ItemVenta(
                    venta_id=entidad_venta.id,
                    codigo_producto=item.codigo_producto,
                    cantidad=item.cantidad,
                    precio_unitario=item.precio_unitario,
                    devuelto=False,
                )
                sesion.add(entidad_item)
                sesion.flush()
                items_dto.append(
                    DatosItemVenta(
                        id=entidad_item.id,
                        codigo_producto=item.codigo_producto,
                        nombre=item.nombre,
                        talle=item.talle,
                        cantidad=item.cantidad,
                        precio_lista=item.precio_lista,
                        precio_unitario=item.precio_unitario,
                        subtotal=item.subtotal,
                    )
                )

            pagos_dto: list[DatosPagoVenta] = []
            for pago in estado_calculado.pagos:
                entidad_pago = Pago(
                    venta_id=entidad_venta.id,
                    medio_pago=pago.medio_pago.value,
                    cuotas=pago.cuotas,
                    promocion_id=pago.promocion_id,
                    recargo=pago.recargo,
                    importe=pago.importe,
                )
                sesion.add(entidad_pago)
                sesion.flush()
                pagos_dto.append(
                    DatosPagoVenta(
                        id=entidad_pago.id,
                        medio_pago=pago.medio_pago,
                        importe=pago.importe,
                        cuotas=pago.cuotas,
                        recargo=pago.recargo,
                        promocion_id=entidad_pago.promocion_id,
                    )
                )

            entidad_comprobante = Comprobante(
                venta_id=entidad_venta.id,
                tipo_comprobante=estado_calculado.tipo_comprobante.value,
                punto_venta=punto_venta_bd,
                numero_comprobante=numero_comprobante_bd,
                cae=cae_bd,
                vencimiento_cae=vencimiento_cae_bd,
                importe_total=estado_calculado.total,
                doc_tipo_receptor=(
                    comprobante_arca.doc_tipo if comprobante_arca is not None else None
                ),
                doc_nro_receptor=(
                    comprobante_arca.doc_nro if comprobante_arca is not None else None
                ),
                comprobante_asociado_id=None,
                emitido_en=emitido_en_bd,
            )
            sesion.add(entidad_comprobante)
            sesion.flush()

            comprobante_dto = DatosComprobanteVenta(
                id=entidad_comprobante.id,
                venta_id=entidad_venta.id,
                tipo_comprobante=estado_calculado.tipo_comprobante,
                punto_venta=entidad_comprobante.punto_venta,
                numero_comprobante=entidad_comprobante.numero_comprobante,
                cae=entidad_comprobante.cae,
                vencimiento_cae=entidad_comprobante.vencimiento_cae,
                importe_total=entidad_comprobante.importe_total.quantize(
                    CUANTIZACION_MONEDA
                ),
                emitido_en=entidad_comprobante.emitido_en,
                doc_tipo_receptor=entidad_comprobante.doc_tipo_receptor,
                doc_nro_receptor=entidad_comprobante.doc_nro_receptor,
            )

            return DatosVenta(
                id=entidad_venta.id,
                jornada_id=entidad_venta.jornada_id,
                usuario_id=entidad_venta.usuario_id,
                fecha_hora=entidad_venta.fecha_hora,
                subtotal_lista=estado_calculado.subtotal_lista,
                descuento_total=estado_calculado.descuento_total,
                subtotal=entidad_venta.subtotal.quantize(CUANTIZACION_MONEDA),
                recargo_total=entidad_venta.recargo_total.quantize(
                    CUANTIZACION_MONEDA
                ),
                total=entidad_venta.total.quantize(CUANTIZACION_MONEDA),
                estado=entidad_venta.estado,
                items=tuple(items_dto),
                pagos=tuple(pagos_dto),
                comprobante=comprobante_dto,
            )

        return self._persistencia.ejecutar_escritura(_operacion_guardar)
