"""Mixin de cambios de mercaderia (CU 6.2) para ServicioVentas."""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
import logging
import uuid
from uuid import UUID

from sqlalchemy.orm import Session

from acceso_datos import Comprobante, ItemVenta, Pago, Producto, Venta
from integracion_arca import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    ComprobanteEmitidoARCA,
    TipoComprobanteFiscal,
)
from logica.caja import MedioPago
from logica.catalogo import ErrorDatosProductoInvalidos, ErrorProductoNoEncontrado
from logica.stock import ErrorProductoStockNoEncontrado, ErrorStockInsuficiente
from logica.usuarios import Permiso, RolUsuario
from logica.ventas._base import _BaseServicioVentas
from logica.ventas._estado import (
    CERO,
    CUANTIZACION_MONEDA,
    _CambioEnCursoInterno,
    _RenglonEnCurso,
    ahora_buenos_aires,
)
from logica.ventas._validaciones import (
    calcular_precio_unitario_item,
    normalizar_codigo,
    normalizar_importe_pago,
    validar_cantidad_positiva,
)
from logica.ventas.errores import (
    ErrorCambioEnCursoNoEncontrado,
    ErrorCambioMenorAlSaldo,
    ErrorCancelacionCambioConNotaCreditoEmitida,
    ErrorDatosVentaInvalidos,
    ErrorEmisionNotaCreditoARCA,
    ErrorPagoExcedeTotal,
    ErrorPagoInsuficiente,
    ErrorPagoInvalidoVenta,
    ErrorPrendaDevueltaInvalida,
    ErrorPrendaYaDevuelta,
    ErrorProductoNoDisponibleVenta,
    ErrorStockInsuficienteVenta,
    ErrorVentaNoEncontrada,
    ErrorVentaYaAnulada,
)
from logica.ventas.modelos import (
    DatosCambio,
    DatosCambioEnCurso,
    DatosComprobanteVenta,
    DatosItemVenta,
    DatosPagoVenta,
    DatosPrendaDevuelta,
    DatosVenta,
    ItemVentaEntrada,
    TipoComprobanteVenta,
)

logger = logging.getLogger("indumentaria.logica.ventas")


class _CambiosMixin(_BaseServicioVentas):
    """Flujo completo de cambios de mercaderia y generacion de Nota de Credito B (CU 6.2)."""

    def iniciar_cambio(
        self,
        *,
        actor_id: UUID,
        venta_origen_id: UUID | None = None,
        codigo_prenda_devuelta: str | None = None,
        es_anterior_al_sistema: bool = False,
        saldo_a_favor_manual: Decimal | None = None,
    ) -> DatosCambioEnCurso:
        """Inicia un cambio de mercaderia verificando caja abierta y permisos (CU 6.2 pasos 1 a 5 y Ext 2c)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        jornada = self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)

        if es_anterior_al_sistema and venta_origen_id is not None:
            raise ErrorDatosVentaInvalidos(
                "Una prenda anterior al sistema no puede tener una venta de origen asociada."
            )
        if not es_anterior_al_sistema and saldo_a_favor_manual is not None:
            raise ErrorDatosVentaInvalidos(
                "El saldo a favor manual solo se admite para prendas anteriores al sistema."
            )

        factura_origen_dto: DatosComprobanteVenta | None = None
        if venta_origen_id is not None:
            if not isinstance(venta_origen_id, UUID):
                raise ErrorDatosVentaInvalidos(
                    "El campo 'venta_origen_id' debe ser un UUID valido."
                )
            venta_origen = self.obtener_venta(venta_origen_id, actor_id=actor_id)
            if venta_origen.estado == "anulada":
                raise ErrorVentaYaAnulada(
                    f"No se puede realizar un cambio sobre la venta '{venta_origen_id}' porque esta anulada."
                )
            if (
                venta_origen.comprobante.tipo_comprobante
                == TipoComprobanteVenta.FACTURA_B
            ):
                factura_origen_dto = venta_origen.comprobante

        cambio_interno = _CambioEnCursoInterno(
            id=uuid.uuid4(),
            jornada_id=jornada.id,
            usuario_id=actor_id,
            venta_origen_id=venta_origen_id,
            es_anterior_al_sistema=bool(es_anterior_al_sistema),
            factura_origen=factura_origen_dto,
        )

        if codigo_prenda_devuelta is not None:
            es_anterior_efectivo = bool(es_anterior_al_sistema) or (
                venta_origen_id is None
            )
            prenda_dto, factura_dto = self._resolver_prenda_devuelta(
                codigo_prenda_devuelta=codigo_prenda_devuelta,
                venta_origen_id=venta_origen_id,
                es_anterior_al_sistema=es_anterior_efectivo,
                saldo_a_favor_manual=saldo_a_favor_manual,
                actor_id=actor_id,
            )
            cambio_interno.prenda_devuelta = prenda_dto
            cambio_interno.es_anterior_al_sistema = es_anterior_efectivo
            cambio_interno.factura_origen = factura_dto

        self._cambios_en_curso[cambio_interno.id] = cambio_interno
        self._gestion_caja.registrar_inicio_operacion()

        logger.info(
            "Cambio en curso iniciado (cambio_id=%s, jornada_id=%s, venta_origen_id=%s, anterior_sistema=%s) por actor_id=%s.",
            cambio_interno.id,
            jornada.id,
            cambio_interno.venta_origen_id,
            cambio_interno.es_anterior_al_sistema,
            actor_id,
        )
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def obtener_cambio_en_curso(
        self,
        cambio_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Devuelve el estado actual de un cambio en curso."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def seleccionar_prenda_devuelta_en_cambio(
        self,
        cambio_id: UUID,
        codigo_prenda_devuelta: str,
        *,
        actor_id: UUID,
        venta_origen_id: UUID | None = None,
        es_anterior_al_sistema: bool = False,
        saldo_a_favor_manual: Decimal | None = None,
    ) -> DatosCambioEnCurso:
        """Selecciona la prenda a devolver y calcula el saldo a favor (CU 6.2 pasos 2 a 5 y Ext 2c)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)

        if cambio_interno.nota_credito_arca is not None:
            raise ErrorCancelacionCambioConNotaCreditoEmitida(
                "No se puede modificar la prenda devuelta porque la Nota de Credito B ya fue autorizada ante ARCA."
            )

        venta_origen_efectiva = (
            venta_origen_id
            if venta_origen_id is not None
            else cambio_interno.venta_origen_id
        )
        if es_anterior_al_sistema and venta_origen_id is not None:
            raise ErrorDatosVentaInvalidos(
                "Una prenda anterior al sistema no puede tener una venta de origen asociada."
            )
        if es_anterior_al_sistema:
            venta_origen_efectiva = None

        es_anterior_efectivo = bool(es_anterior_al_sistema) or (
            venta_origen_efectiva is None and cambio_interno.es_anterior_al_sistema
        )
        if venta_origen_efectiva is None and not es_anterior_efectivo:
            es_anterior_efectivo = True

        prenda_dto, factura_dto = self._resolver_prenda_devuelta(
            codigo_prenda_devuelta=codigo_prenda_devuelta,
            venta_origen_id=venta_origen_efectiva,
            es_anterior_al_sistema=es_anterior_efectivo,
            saldo_a_favor_manual=saldo_a_favor_manual,
            actor_id=actor_id,
        )
        cambio_interno.venta_origen_id = venta_origen_efectiva
        cambio_interno.es_anterior_al_sistema = es_anterior_efectivo
        cambio_interno.prenda_devuelta = prenda_dto
        cambio_interno.factura_origen = factura_dto
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def agregar_producto_a_cambio(
        self,
        cambio_id: UUID,
        codigo_producto: str,
        cantidad: int = 1,
        *,
        actor_id: UUID,
        precio_unitario: Decimal | None = None,
        porcentaje_descuento: Decimal | None = None,
        monto_descuento_unitario: Decimal | None = None,
    ) -> DatosCambioEnCurso:
        """Agrega una prenda nueva al cambio verificando stock y recalculando diferencia (CU 6.2 pasos 6 y 7)."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_CAMBIO
        )
        cambio_interno = self._obtener_cambio_interno(cambio_id)

        codigo_limpio = normalizar_codigo(codigo_producto)
        cantidad_valida = validar_cantidad_positiva(cantidad, "cantidad")

        try:
            producto = self._gestion_catalogo.obtener_producto(
                codigo_limpio, actor_id=actor_id
            )
        except (ErrorProductoNoEncontrado, ErrorDatosProductoInvalidos) as exc:
            logger.warning(
                "Rechazo al agregar producto nuevo a cambio: codigo '%s' inexistente o no disponible.",
                codigo_limpio,
            )
            raise ErrorProductoNoDisponibleVenta(codigo_limpio) from exc

        if not producto.activo:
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
            for r in cambio_interno.renglones_nuevos
            if r.codigo_producto == codigo_limpio
        )
        cantidad_total_solicitada = cantidad_previa + cantidad_valida
        stock_disponible = producto.stock

        if stock_disponible <= 0 or cantidad_total_solicitada > stock_disponible:
            es_admin = actor.rol == RolUsuario.ADMINISTRADOR
            logger.warning(
                "Bloqueo por stock insuficiente en cambio (CU 6.2 Extension 6a): codigo='%s', disponible=%d, solicitado=%d.",
                codigo_limpio,
                stock_disponible,
                cantidad_total_solicitada,
            )
            raise ErrorStockInsuficienteVenta(
                codigo_producto=codigo_limpio,
                stock_disponible=stock_disponible,
                cantidad_solicitada=cantidad_total_solicitada,
                ofrece_ajuste_stock=es_admin,
            )

        renglon_existente = next(
            (
                r
                for r in cambio_interno.renglones_nuevos
                if r.codigo_producto == codigo_limpio
            ),
            None,
        )
        if renglon_existente is not None:
            renglon_existente.cantidad += cantidad_valida
            if tiene_ajuste_explicito:
                renglon_existente.precio_unitario_base = precio_calculado
        else:
            cambio_interno.renglones_nuevos.append(
                _RenglonEnCurso(
                    codigo_producto=producto.codigo,
                    nombre=producto.nombre,
                    talle=producto.talle,
                    cantidad=cantidad_valida,
                    precio_lista=producto.precio_venta.quantize(CUANTIZACION_MONEDA),
                    precio_unitario_base=precio_calculado,
                )
            )

        return self._construir_datos_cambio_en_curso(cambio_interno)

    def quitar_producto_de_cambio(
        self,
        cambio_id: UUID,
        codigo_producto: str,
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Quita un renglon de prenda nueva del cambio en curso y recalcula la diferencia."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)
        codigo_limpio = normalizar_codigo(codigo_producto)

        indice = next(
            (
                idx
                for idx, r in enumerate(cambio_interno.renglones_nuevos)
                if r.codigo_producto == codigo_limpio
            ),
            None,
        )
        if indice is None:
            raise ErrorDatosVentaInvalidos(
                f"El producto '{codigo_limpio}' no se encuentra entre las prendas nuevas del cambio."
            )

        cambio_interno.renglones_nuevos.pop(indice)
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def actualizar_cantidad_producto_en_cambio(
        self,
        cambio_id: UUID,
        codigo_producto: str,
        cantidad_nueva: int,
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Actualiza la cantidad de una prenda nueva en el cambio en curso (o la quita si es 0) verificando stock."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_CAMBIO
        )
        cambio_interno = self._obtener_cambio_interno(cambio_id)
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
            return self.quitar_producto_de_cambio(
                cambio_id, codigo_limpio, actor_id=actor_id
            )

        renglon_existente = next(
            (
                r
                for r in cambio_interno.renglones_nuevos
                if r.codigo_producto == codigo_limpio
            ),
            None,
        )
        if renglon_existente is None:
            raise ErrorDatosVentaInvalidos(
                f"El producto '{codigo_limpio}' no se encuentra entre las prendas nuevas del cambio."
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
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def seleccionar_comprobante_cambio(
        self,
        cambio_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str,
        *,
        actor_id: UUID,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosCambioEnCurso:
        """Elige el comprobante (factura_b o ticket_no_fiscal) para la nueva venta del cambio (CU 6.2 paso 8)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)
        tipo_valido = self._validar_tipo_comprobante_habilitado(tipo_comprobante)
        cambio_interno.tipo_comprobante = tipo_valido
        cambio_interno.doc_tipo_comprador = doc_tipo
        cambio_interno.doc_nro_comprador = doc_nro
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def registrar_pago_en_cambio(
        self,
        cambio_id: UUID,
        medio_pago: MedioPago | str,
        importe: Decimal,
        *,
        actor_id: UUID,
        promocion_id: UUID | None = None,
    ) -> DatosCambioEnCurso:
        """Registra un medio de pago para cubrir la diferencia en un cambio (CU 6.2 paso 9 y Subfuncion 6.14)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)

        if isinstance(medio_pago, str) and medio_pago.strip().lower() == "saldo_a_favor":
            if promocion_id is not None:
                raise ErrorPagoInvalidoVenta(
                    "No se puede asociar una promocion al medio de pago 'saldo_a_favor'."
                )
            importe_valido = normalizar_importe_pago(importe)
            saldo_actual = (
                cambio_interno.prenda_devuelta.saldo_a_favor
                if cambio_interno.prenda_devuelta is not None
                else CERO
            )
            if importe_valido != saldo_actual:
                raise ErrorPagoInvalidoVenta(
                    f"El importe de 'saldo_a_favor' ({importe_valido}) debe coincidir con el saldo a favor de la prenda devuelta ({saldo_actual})."
                )
            return self._construir_datos_cambio_en_curso(cambio_interno)

        pago_valido = self._crear_pago_validado(
            medio_pago, importe, promocion_id=promocion_id
        )
        cambio_interno.pagos.append(pago_valido)
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def reemplazar_pagos_en_cambio(
        self,
        cambio_id: UUID,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ],
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Reemplaza la lista de pagos de la diferencia en un cambio en curso."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)

        saldo_actual = (
            cambio_interno.prenda_devuelta.saldo_a_favor
            if cambio_interno.prenda_devuelta is not None
            else CERO
        )
        pagos_normalizados = self._normalizar_secuencia_pagos_cambio(
            pagos, saldo_a_favor=saldo_actual
        )
        cambio_interno.pagos = list(pagos_normalizados)
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def confirmar_cambio(
        self,
        cambio_id: UUID,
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
    ) -> DatosCambio:
        """Verifica que el total cubra el saldo y los pagos la diferencia, emite comprobantes, actualiza stock y persiste (CU 6.2 pasos 7 a 13)."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_CAMBIO
        )
        cambio_interno = self._obtener_cambio_interno(cambio_id)

        if cambio_interno.prenda_devuelta is None:
            raise ErrorDatosVentaInvalidos(
                "Debe seleccionar la prenda a devolver antes de confirmar el cambio."
            )
        if not cambio_interno.renglones_nuevos:
            raise ErrorDatosVentaInvalidos(
                "Debe agregar al menos una prenda nueva para confirmar el cambio."
            )

        if tipo_comprobante is not None:
            cambio_interno.tipo_comprobante = (
                self._validar_tipo_comprobante_habilitado(tipo_comprobante)
            )
        else:
            self._validar_tipo_comprobante_habilitado(cambio_interno.tipo_comprobante)

        if doc_tipo is not None:
            cambio_interno.doc_tipo_comprador = doc_tipo
        if doc_nro is not None:
            cambio_interno.doc_nro_comprador = doc_nro

        if pagos is not None:
            cambio_interno.pagos = list(
                self._normalizar_secuencia_pagos_cambio(
                    pagos,
                    saldo_a_favor=cambio_interno.prenda_devuelta.saldo_a_favor,
                )
            )
        else:
            self._revalidar_promociones_pagos(cambio_interno.pagos)

        estado = self._construir_datos_cambio_en_curso(cambio_interno)

        if estado.total < estado.saldo_a_favor:
            logger.warning(
                "Cambio rechazado (CU 6.2 Extension 7a): total_nuevo=%s < saldo_a_favor=%s (cambio_id=%s).",
                estado.total,
                estado.saldo_a_favor,
                cambio_id,
            )
            raise ErrorCambioMenorAlSaldo(
                saldo_a_favor=estado.saldo_a_favor,
                total_nuevo=estado.total,
            )

        if estado.total_pagado < estado.diferencia_a_pagar:
            logger.warning(
                "Confirmacion de cambio rechazada: pagos=%s < diferencia_a_pagar=%s (cambio_id=%s).",
                estado.total_pagado,
                estado.diferencia_a_pagar,
                cambio_id,
            )
            raise ErrorPagoInsuficiente(
                total_venta=estado.diferencia_a_pagar,
                total_pagado=estado.total_pagado,
            )

        if estado.total_pagado > estado.diferencia_a_pagar:
            logger.warning(
                "Confirmacion de cambio rechazada: pagos=%s > diferencia_a_pagar=%s (cambio_id=%s).",
                estado.total_pagado,
                estado.diferencia_a_pagar,
                cambio_id,
            )
            raise ErrorPagoExcedeTotal(
                total_venta=estado.diferencia_a_pagar,
                total_pagado=estado.total_pagado,
            )

        jornada_abierta = self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)
        cambio_interno.jornada_id = jornada_abierta.id

        for item_calc in estado.items_nuevos:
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

        if (
            not cambio_interno.es_anterior_al_sistema
            and cambio_interno.venta_origen_id is not None
        ):
            self._verificar_prenda_origen_aun_disponible(
                venta_origen_id=cambio_interno.venta_origen_id,
                codigo_prenda_devuelta=cambio_interno.prenda_devuelta.codigo_producto,
            )

        if (
            cambio_interno.factura_origen is not None
            and cambio_interno.nota_credito_arca is None
        ):
            valor_nc = cambio_interno.prenda_devuelta.valor_venta_original
            if valor_nc is None or valor_nc <= CERO:
                raise ErrorDatosVentaInvalidos(
                    "El valor de venta original de la prenda devuelta debe ser mayor a cero para emitir la Nota de Credito B."
                )
            cambio_interno.nota_credito_arca = self.emitir_nota_credito_fiscal(
                importe_total=valor_nc,
                factura_asociada=cambio_interno.factura_origen,
                actor_id=actor_id,
                doc_tipo=estado.doc_tipo_comprador,
                doc_nro=estado.doc_nro_comprador,
            )

        comprobante_nueva_venta_arca: ComprobanteEmitidoARCA | None = None
        if estado.tipo_comprobante == TipoComprobanteVenta.FACTURA_B:
            comprobante_nueva_venta_arca = self._solicitar_factura_b_arca(
                venta_id=cambio_id,
                importe_total=estado.total,
                doc_tipo=estado.doc_tipo_comprador,
                doc_nro=estado.doc_nro_comprador,
            )

        par_devolucion = [(cambio_interno.prenda_devuelta.codigo_producto, 1)]
        pares_descuento = [
            (item.codigo_producto, item.cantidad) for item in estado.items_nuevos
        ]
        self._gestion_stock.reponer_stock(par_devolucion, actor_id=actor_id)
        try:
            self._gestion_stock.descontar_stock(pares_descuento, actor_id=actor_id)
        except Exception as exc:
            self._revertir_reposicion_stock_en_emergencia(par_devolucion)
            if isinstance(exc, ErrorStockInsuficiente):
                raise ErrorStockInsuficienteVenta(
                    codigo_producto=exc.codigo_producto,
                    stock_disponible=exc.stock_disponible,
                    cantidad_solicitada=exc.cantidad_solicitada,
                    ofrece_ajuste_stock=(actor.rol == RolUsuario.ADMINISTRADOR),
                ) from exc
            if isinstance(exc, ErrorProductoStockNoEncontrado):
                raise ErrorProductoNoDisponibleVenta(
                    pares_descuento[0][0], str(exc)
                ) from exc
            raise

        try:
            datos_cambio = self._persistir_cambio_confirmado(
                cambio_interno=cambio_interno,
                estado=estado,
                jornada_id=jornada_abierta.id,
                actor_id=actor_id,
                comprobante_nueva_venta_arca=comprobante_nueva_venta_arca,
            )
        except Exception:
            self._revertir_descuento_stock_en_emergencia(pares_descuento)
            self._revertir_reposicion_stock_en_emergencia(par_devolucion)
            raise

        self._cambios_en_curso.pop(cambio_id, None)
        self._gestion_caja.registrar_fin_operacion()

        advertencia_imp = self._imprimir_comprobante_seguro(
            datos_cambio.venta_nueva.comprobante, datos_cambio.venta_nueva
        )
        if advertencia_imp is not None:
            datos_cambio = replace(
                datos_cambio, advertencia_impresion=advertencia_imp
            )

        logger.info(
            "Cambio confirmado (cambio_id=%s, venta_nueva_id=%s, prenda_devuelta=%s, saldo_a_favor=%s, diferencia=%s, nc_cae=%s, comprobante_nuevo=%s #%d) por actor_id=%s.",
            cambio_id,
            datos_cambio.venta_nueva.id,
            datos_cambio.prenda_devuelta.codigo_producto,
            datos_cambio.saldo_a_favor_aplicado,
            datos_cambio.diferencia_abonada,
            datos_cambio.nota_credito.cae if datos_cambio.nota_credito else None,
            datos_cambio.venta_nueva.comprobante.tipo_comprobante,
            datos_cambio.venta_nueva.comprobante.numero_comprobante,
            actor_id,
        )
        return datos_cambio

    def cancelar_cambio(
        self,
        cambio_id: UUID,
        *,
        actor_id: UUID,
    ) -> None:
        """Cancela un cambio en curso salvo que ya se haya emitido la Nota de Credito B en ARCA (CU 6.2 Ext *a)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._cambios_en_curso.get(cambio_id)
        if cambio_interno is None:
            raise ErrorCambioEnCursoNoEncontrado(
                f"No existe un cambio en curso activo con id '{cambio_id}'."
            )

        if cambio_interno.nota_credito_arca is not None:
            logger.warning(
                "Intento rechazado de cancelar cambio con Nota de Credito B ya emitida (cambio_id=%s, cae_nc=%s).",
                cambio_id,
                cambio_interno.nota_credito_arca.cae,
            )
            raise ErrorCancelacionCambioConNotaCreditoEmitida(
                "No se puede cancelar el cambio porque la Nota de Credito B ya fue emitida ante ARCA. "
                "Debe reintentar la emision de la nueva Factura B o finalizar emitiendo un Ticket no fiscal."
            )

        self._cambios_en_curso.pop(cambio_id, None)
        self._gestion_caja.registrar_fin_operacion()
        logger.info(
            "Cambio en curso cancelado sin efectos (CU 6.2 Extension *a, cambio_id=%s) por actor_id=%s.",
            cambio_id,
            actor_id,
        )

    def realizar_cambio(
        self,
        *,
        codigo_prenda_devuelta: str,
        items_nuevos: Sequence[ItemVentaEntrada | tuple[str, int]],
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ] = (),
        actor_id: UUID,
        venta_origen_id: UUID | None = None,
        es_anterior_al_sistema: bool = False,
        saldo_a_favor_manual: Decimal | None = None,
        tipo_comprobante: TipoComprobanteVenta | str = TipoComprobanteVenta.TICKET_NO_FISCAL,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosCambio:
        """Ejecuta el flujo completo de un cambio en una sola operacion (CU 6.2)."""
        if not items_nuevos:
            self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
            self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)
            raise ErrorDatosVentaInvalidos(
                "Debe incluir al menos una prenda nueva para realizar un cambio."
            )

        cambio_en_curso = self.iniciar_cambio(
            actor_id=actor_id,
            venta_origen_id=venta_origen_id,
            codigo_prenda_devuelta=codigo_prenda_devuelta,
            es_anterior_al_sistema=es_anterior_al_sistema,
            saldo_a_favor_manual=saldo_a_favor_manual,
        )
        try:
            for item_raw in items_nuevos:
                if isinstance(item_raw, ItemVentaEntrada):
                    self.agregar_producto_a_cambio(
                        cambio_en_curso.id,
                        item_raw.codigo_producto,
                        item_raw.cantidad,
                        actor_id=actor_id,
                        precio_unitario=item_raw.precio_unitario,
                        porcentaje_descuento=item_raw.porcentaje_descuento,
                        monto_descuento_unitario=item_raw.monto_descuento_unitario,
                    )
                elif isinstance(item_raw, tuple) and len(item_raw) == 2:
                    codigo_item, cantidad_item = item_raw
                    self.agregar_producto_a_cambio(
                        cambio_en_curso.id,
                        codigo_item,
                        cantidad_item,
                        actor_id=actor_id,
                    )
                else:
                    raise ErrorDatosVentaInvalidos(
                        "Cada item nuevo del cambio debe ser ItemVentaEntrada o una tupla (codigo_producto, cantidad)."
                    )

            self.seleccionar_comprobante_cambio(
                cambio_en_curso.id,
                tipo_comprobante,
                actor_id=actor_id,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
            )

            return self.confirmar_cambio(
                cambio_en_curso.id,
                actor_id=actor_id,
                pagos=pagos,
            )
        except Exception:
            interno = self._cambios_en_curso.get(cambio_en_curso.id)
            if interno is not None and interno.nota_credito_arca is None:
                self.cancelar_cambio(cambio_en_curso.id, actor_id=actor_id)
            raise

    def _obtener_cambio_interno(self, cambio_id: UUID) -> _CambioEnCursoInterno:
        """Busca un cambio en curso activo o lanza ErrorCambioEnCursoNoEncontrado."""
        cambio_interno = self._cambios_en_curso.get(cambio_id)
        if cambio_interno is None:
            raise ErrorCambioEnCursoNoEncontrado(
                f"No existe un cambio en curso activo con id '{cambio_id}'."
            )
        return cambio_interno

    def _resolver_prenda_devuelta(
        self,
        *,
        codigo_prenda_devuelta: str,
        venta_origen_id: UUID | None,
        es_anterior_al_sistema: bool,
        saldo_a_favor_manual: Decimal | None,
        actor_id: UUID,
    ) -> tuple[DatosPrendaDevuelta, DatosComprobanteVenta | None]:
        """Valida la prenda devuelta y calcula su saldo a favor (precio actual o manual) y valor de venta original."""
        codigo_limpio = normalizar_codigo(codigo_prenda_devuelta)

        if not es_anterior_al_sistema and saldo_a_favor_manual is not None:
            raise ErrorDatosVentaInvalidos(
                "El saldo a favor manual solo se admite para prendas anteriores al sistema."
            )

        with self._persistencia.sesion_lectura() as sesion:
            producto = sesion.get(Producto, codigo_limpio)
            if producto is None:
                raise ErrorPrendaDevueltaInvalida(
                    f"El producto con codigo '{codigo_limpio}' no existe en el catalogo."
                )

            precio_actual = producto.precio_venta.quantize(CUANTIZACION_MONEDA)

            if es_anterior_al_sistema:
                saldo_a_favor = (
                    normalizar_importe_pago(saldo_a_favor_manual)
                    if saldo_a_favor_manual is not None
                    else precio_actual
                )
                return (
                    DatosPrendaDevuelta(
                        codigo_producto=producto.codigo,
                        nombre=producto.nombre,
                        talle=producto.talle,
                        saldo_a_favor=saldo_a_favor,
                        valor_venta_original=None,
                        es_anterior_al_sistema=True,
                        item_venta_origen_id=None,
                    ),
                    None,
                )

            if venta_origen_id is None:
                raise ErrorDatosVentaInvalidos(
                    "Debe indicar 'venta_origen_id' o marcar 'es_anterior_al_sistema=True'."
                )

            entidad_venta = self._cargar_entidad_venta_en_sesion(
                sesion, venta_origen_id
            )
            if entidad_venta is None:
                raise ErrorVentaNoEncontrada(
                    f"No se encontro una venta registrada con id '{venta_origen_id}'."
                )
            if entidad_venta.estado == "anulada":
                raise ErrorVentaYaAnulada(
                    f"No se puede realizar un cambio sobre la venta '{venta_origen_id}' porque esta anulada."
                )

            items_del_codigo = [
                item
                for item in entidad_venta.items
                if item.codigo_producto == codigo_limpio
            ]
            if not items_del_codigo:
                raise ErrorPrendaDevueltaInvalida(
                    f"La prenda con codigo '{codigo_limpio}' no pertenece a la venta original '{venta_origen_id}'."
                )

            item_disponible = next(
                (
                    item
                    for item in items_del_codigo
                    if not item.devuelto and item.cantidad > 0
                ),
                None,
            )
            if item_disponible is None:
                logger.warning(
                    "Rechazo de segundo cambio sobre la misma prenda (CU 6.2): codigo='%s', venta_origen_id=%s.",
                    codigo_limpio,
                    venta_origen_id,
                )
                raise ErrorPrendaYaDevuelta(codigo_limpio)

            datos_venta_origen = self._construir_datos_venta_desde_entidad(
                sesion, entidad_venta
            )
            factura_origen_dto: DatosComprobanteVenta | None = None
            if (
                datos_venta_origen.comprobante.tipo_comprobante
                == TipoComprobanteVenta.FACTURA_B
            ):
                factura_origen_dto = datos_venta_origen.comprobante

            valor_original = item_disponible.precio_unitario.quantize(
                CUANTIZACION_MONEDA
            )

            return (
                DatosPrendaDevuelta(
                    codigo_producto=producto.codigo,
                    nombre=producto.nombre,
                    talle=producto.talle,
                    saldo_a_favor=precio_actual,
                    valor_venta_original=valor_original,
                    es_anterior_al_sistema=False,
                    item_venta_origen_id=item_disponible.id,
                ),
                factura_origen_dto,
            )

    def _verificar_prenda_origen_aun_disponible(
        self,
        *,
        venta_origen_id: UUID,
        codigo_prenda_devuelta: str,
    ) -> None:
        """Verifica en lectura que la prenda de la venta origen siga disponible para devolucion."""
        with self._persistencia.sesion_lectura() as sesion:
            entidad_venta = self._cargar_entidad_venta_en_sesion(
                sesion, venta_origen_id
            )
            if entidad_venta is None:
                raise ErrorVentaNoEncontrada(
                    f"No se encontro una venta registrada con id '{venta_origen_id}'."
                )
            if entidad_venta.estado == "anulada":
                raise ErrorVentaYaAnulada(
                    f"No se puede realizar un cambio sobre la venta '{venta_origen_id}' porque esta anulada."
                )
            items_del_codigo = [
                item
                for item in entidad_venta.items
                if item.codigo_producto == codigo_prenda_devuelta
            ]
            if not items_del_codigo:
                raise ErrorPrendaDevueltaInvalida(
                    f"La prenda con codigo '{codigo_prenda_devuelta}' no pertenece a la venta original '{venta_origen_id}'."
                )
            item_disponible = next(
                (
                    item
                    for item in items_del_codigo
                    if not item.devuelto and item.cantidad > 0
                ),
                None,
            )
            if item_disponible is None:
                raise ErrorPrendaYaDevuelta(codigo_prenda_devuelta)

    def _normalizar_secuencia_pagos_cambio(
        self,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ],
        *,
        saldo_a_favor: Decimal,
    ) -> list[DatosPagoVenta]:
        """Valida los pagos de la diferencia en un cambio, admitiendo opcionalmente la mencion de 'saldo_a_favor'."""
        if not isinstance(pagos, Sequence) or isinstance(pagos, (str, bytes)):
            raise ErrorPagoInvalidoVenta(
                "Los pagos deben suministrarse como una secuencia de pagos."
            )

        resultado: list[DatosPagoVenta] = []
        for elemento in pagos:
            if isinstance(elemento, DatosPagoVenta):
                resultado.append(self._validar_datos_pago_existente(elemento))
            elif isinstance(elemento, tuple) and len(elemento) in (2, 3):
                medio_raw = elemento[0]
                importe_raw = elemento[1]
                promocion_id_raw = elemento[2] if len(elemento) == 3 else None
                if (
                    isinstance(medio_raw, str)
                    and medio_raw.strip().lower() == "saldo_a_favor"
                ):
                    if promocion_id_raw is not None:
                        raise ErrorPagoInvalidoVenta(
                            "No se puede asociar una promocion al medio de pago 'saldo_a_favor'."
                        )
                    importe_valido = normalizar_importe_pago(importe_raw)
                    if importe_valido != saldo_a_favor:
                        raise ErrorPagoInvalidoVenta(
                            f"El importe de 'saldo_a_favor' ({importe_valido}) debe coincidir con el saldo a favor de la prenda devuelta ({saldo_a_favor})."
                        )
                    continue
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
    def _construir_datos_cambio_en_curso(
        cambio_interno: _CambioEnCursoInterno,
    ) -> DatosCambioEnCurso:
        """Calcula importes, saldo a favor, diferencia a pagar y saldo pendiente de un cambio en curso (CU 6.2)."""
        subtotal_lista = CERO
        subtotal_final = CERO
        items_calculados: list[DatosItemVenta] = []

        for r in cambio_interno.renglones_nuevos:
            sub_lista = (r.precio_lista * r.cantidad).quantize(CUANTIZACION_MONEDA)
            sub_renglon = (r.precio_unitario_base * r.cantidad).quantize(
                CUANTIZACION_MONEDA
            )
            subtotal_lista += sub_lista
            subtotal_final += sub_renglon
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

        descuento_total = max(
            CERO, (subtotal_lista - subtotal_final).quantize(CUANTIZACION_MONEDA)
        )
        recargo_total = sum(
            (p.recargo for p in cambio_interno.pagos), CERO
        ).quantize(CUANTIZACION_MONEDA)
        total = (subtotal_final + recargo_total).quantize(CUANTIZACION_MONEDA)

        saldo_a_favor = (
            cambio_interno.prenda_devuelta.saldo_a_favor.quantize(
                CUANTIZACION_MONEDA
            )
            if cambio_interno.prenda_devuelta is not None
            else CERO
        )
        diferencia_a_pagar = max(
            CERO, (total - saldo_a_favor).quantize(CUANTIZACION_MONEDA)
        )
        total_pagado = sum(
            (p.importe for p in cambio_interno.pagos), CERO
        ).quantize(CUANTIZACION_MONEDA)
        saldo_pendiente = max(
            CERO, (diferencia_a_pagar - total_pagado).quantize(CUANTIZACION_MONEDA)
        )

        return DatosCambioEnCurso(
            id=cambio_interno.id,
            jornada_id=cambio_interno.jornada_id,
            usuario_id=cambio_interno.usuario_id,
            venta_origen_id=cambio_interno.venta_origen_id,
            prenda_devuelta=cambio_interno.prenda_devuelta,
            es_anterior_al_sistema=cambio_interno.es_anterior_al_sistema,
            requiere_nota_credito=(cambio_interno.factura_origen is not None),
            nota_credito_emitida=(cambio_interno.nota_credito_arca is not None),
            items_nuevos=tuple(items_calculados),
            pagos=tuple(cambio_interno.pagos),
            tipo_comprobante=cambio_interno.tipo_comprobante,
            subtotal_lista=subtotal_lista,
            descuento_total=descuento_total,
            subtotal=subtotal_final,
            recargo_total=recargo_total,
            total=total,
            saldo_a_favor=saldo_a_favor,
            diferencia_a_pagar=diferencia_a_pagar,
            total_pagado=total_pagado,
            saldo_pendiente=saldo_pendiente,
            doc_tipo_comprador=cambio_interno.doc_tipo_comprador,
            doc_nro_comprador=cambio_interno.doc_nro_comprador,
        )

    def _persistir_cambio_confirmado(
        self,
        *,
        cambio_interno: _CambioEnCursoInterno,
        estado: DatosCambioEnCurso,
        jornada_id: UUID,
        actor_id: UUID,
        comprobante_nueva_venta_arca: ComprobanteEmitidoARCA | None,
    ) -> DatosCambio:
        """Persiste en una transaccion el marcado de prenda devuelta, la Nota de Credito B (si aplica) y la nueva venta del cambio."""
        assert cambio_interno.prenda_devuelta is not None
        prenda_devuelta = cambio_interno.prenda_devuelta

        def _operacion_guardar_cambio(sesion: Session) -> DatosCambio:
            ahora = ahora_buenos_aires()
            nota_credito_dto: DatosComprobanteVenta | None = None

            if (
                not cambio_interno.es_anterior_al_sistema
                and cambio_interno.venta_origen_id is not None
            ):
                venta_origen = self._cargar_entidad_venta_en_sesion(
                    sesion, cambio_interno.venta_origen_id
                )
                if venta_origen is None:
                    raise ErrorVentaNoEncontrada(
                        f"No se encontro la venta original '{cambio_interno.venta_origen_id}'."
                    )
                if venta_origen.estado == "anulada":
                    raise ErrorVentaYaAnulada(
                        f"La venta original '{cambio_interno.venta_origen_id}' se encuentra anulada."
                    )

                item_objetivo = next(
                    (
                        it
                        for it in venta_origen.items
                        if it.codigo_producto == prenda_devuelta.codigo_producto
                        and not it.devuelto
                        and it.cantidad > 0
                    ),
                    None,
                )
                if item_objetivo is None:
                    raise ErrorPrendaYaDevuelta(prenda_devuelta.codigo_producto)

                if item_objetivo.cantidad == 1:
                    item_objetivo.devuelto = True
                else:
                    item_objetivo.cantidad -= 1
                    item_devuelto_unidad = ItemVenta(
                        venta_id=venta_origen.id,
                        codigo_producto=item_objetivo.codigo_producto,
                        cantidad=1,
                        precio_unitario=item_objetivo.precio_unitario,
                        devuelto=True,
                    )
                    sesion.add(item_devuelto_unidad)
                sesion.flush()

                if (
                    cambio_interno.nota_credito_arca is not None
                    and cambio_interno.factura_origen is not None
                ):
                    nc_arca = cambio_interno.nota_credito_arca
                    cae_nc = (
                        nc_arca.cae.strip() if isinstance(nc_arca.cae, str) else ""
                    )
                    if not cae_nc:
                        raise ErrorEmisionNotaCreditoARCA(
                            causa="Nunca se puede registrar una Nota de Credito B sin su CAE."
                        )
                    importe_nc = (
                        prenda_devuelta.valor_venta_original
                        if prenda_devuelta.valor_venta_original is not None
                        else nc_arca.importe_total
                    ).quantize(CUANTIZACION_MONEDA)
                    entidad_nc = Comprobante(
                        venta_id=venta_origen.id,
                        tipo_comprobante=TipoComprobanteFiscal.NOTA_CREDITO_B.value,
                        punto_venta=nc_arca.punto_venta,
                        numero_comprobante=nc_arca.numero_comprobante,
                        cae=cae_nc,
                        vencimiento_cae=nc_arca.vencimiento_cae,
                        importe_total=importe_nc,
                        doc_tipo_receptor=nc_arca.doc_tipo,
                        doc_nro_receptor=nc_arca.doc_nro,
                        comprobante_asociado_id=cambio_interno.factura_origen.id,
                        emitido_en=nc_arca.emitido_en,
                    )
                    sesion.add(entidad_nc)
                    sesion.flush()
                    nota_credito_dto = DatosComprobanteVenta(
                        id=entidad_nc.id,
                        venta_id=venta_origen.id,
                        tipo_comprobante=entidad_nc.tipo_comprobante,
                        punto_venta=entidad_nc.punto_venta,
                        numero_comprobante=entidad_nc.numero_comprobante,
                        cae=entidad_nc.cae,
                        vencimiento_cae=entidad_nc.vencimiento_cae,
                        importe_total=entidad_nc.importe_total.quantize(
                            CUANTIZACION_MONEDA
                        ),
                        emitido_en=entidad_nc.emitido_en,
                        comprobante_asociado_id=entidad_nc.comprobante_asociado_id,
                        doc_tipo_receptor=entidad_nc.doc_tipo_receptor,
                        doc_nro_receptor=entidad_nc.doc_nro_receptor,
                    )

            (
                punto_venta_bd,
                numero_comprobante_bd,
                cae_bd,
                vencimiento_cae_bd,
                emitido_en_bd,
            ) = self._resolver_datos_comprobante_para_bd(
                sesion,
                referencia_id=estado.id,
                ahora=ahora,
                comprobante_arca=comprobante_nueva_venta_arca,
            )

            entidad_venta = Venta(
                id=estado.id,
                jornada_id=jornada_id,
                usuario_id=actor_id,
                fecha_hora=ahora,
                subtotal=estado.subtotal,
                recargo_total=estado.recargo_total,
                total=estado.total,
                estado="completada",
                es_cambio=True,
                venta_origen_id=cambio_interno.venta_origen_id,
                codigo_prenda_devuelta=prenda_devuelta.codigo_producto,
                saldo_a_favor_aplicado=estado.saldo_a_favor,
            )
            sesion.add(entidad_venta)
            sesion.flush()

            items_dto: list[DatosItemVenta] = []
            for item in estado.items_nuevos:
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
                        devuelto=False,
                    )
                )

            pagos_dto: list[DatosPagoVenta] = []
            for pago in estado.pagos:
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
                tipo_comprobante=estado.tipo_comprobante.value,
                punto_venta=punto_venta_bd,
                numero_comprobante=numero_comprobante_bd,
                cae=cae_bd,
                vencimiento_cae=vencimiento_cae_bd,
                importe_total=estado.total,
                doc_tipo_receptor=(
                    comprobante_nueva_venta_arca.doc_tipo
                    if comprobante_nueva_venta_arca is not None
                    else None
                ),
                doc_nro_receptor=(
                    comprobante_nueva_venta_arca.doc_nro
                    if comprobante_nueva_venta_arca is not None
                    else None
                ),
                comprobante_asociado_id=None,
                emitido_en=emitido_en_bd,
            )
            sesion.add(entidad_comprobante)
            sesion.flush()

            comprobante_dto = DatosComprobanteVenta(
                id=entidad_comprobante.id,
                venta_id=entidad_venta.id,
                tipo_comprobante=estado.tipo_comprobante,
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

            venta_nueva_dto = DatosVenta(
                id=entidad_venta.id,
                jornada_id=entidad_venta.jornada_id,
                usuario_id=entidad_venta.usuario_id,
                fecha_hora=entidad_venta.fecha_hora,
                subtotal_lista=estado.subtotal_lista,
                descuento_total=estado.descuento_total,
                subtotal=entidad_venta.subtotal.quantize(CUANTIZACION_MONEDA),
                recargo_total=entidad_venta.recargo_total.quantize(
                    CUANTIZACION_MONEDA
                ),
                total=entidad_venta.total.quantize(CUANTIZACION_MONEDA),
                estado=entidad_venta.estado,
                items=tuple(items_dto),
                pagos=tuple(pagos_dto),
                comprobante=comprobante_dto,
                es_cambio=True,
                venta_origen_id=entidad_venta.venta_origen_id,
                codigo_prenda_devuelta=entidad_venta.codigo_prenda_devuelta,
                saldo_a_favor_aplicado=entidad_venta.saldo_a_favor_aplicado.quantize(
                    CUANTIZACION_MONEDA
                ),
                nota_credito=nota_credito_dto,
            )

            return DatosCambio(
                venta_nueva=venta_nueva_dto,
                venta_origen_id=cambio_interno.venta_origen_id,
                prenda_devuelta=prenda_devuelta,
                saldo_a_favor_aplicado=estado.saldo_a_favor,
                diferencia_abonada=estado.diferencia_a_pagar,
                nota_credito=nota_credito_dto,
            )

        return self._persistencia.ejecutar_escritura(_operacion_guardar_cambio)
