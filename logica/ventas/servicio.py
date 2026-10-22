"""Implementacion del servicio de Ventas: Realizar una venta y Registrar pago (CU 6.1 y 6.14)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import logging
import uuid
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from acceso_datos import Comprobante, ItemVenta, Pago, Persistencia, Stock, Venta
from configuracion import ZONA_HORARIA
from integracion_arca import EmisionComprobantes
from logica.caja import ErrorDatosCajaInvalidos, GestionCaja, MedioPago
from logica.catalogo import ErrorDatosProductoInvalidos, ErrorProductoNoEncontrado, GestionCatalogo
from logica.stock import (
    DatosAjusteStock,
    ErrorProductoStockNoEncontrado,
    ErrorStockInsuficiente,
    GestionStock,
)
from logica.usuarios import GestionUsuarios, Permiso, RolUsuario
from logica.ventas.errores import (
    ErrorComprobanteNoSoportado,
    ErrorDatosVentaInvalidos,
    ErrorPagoExcedeTotal,
    ErrorPagoInsuficiente,
    ErrorPagoInvalidoVenta,
    ErrorProductoNoDisponibleVenta,
    ErrorStockInsuficienteVenta,
    ErrorVentaEnCursoNoEncontrada,
)
from logica.ventas.modelos import (
    MEDIOS_PAGO_VENTA_MVP,
    DatosComprobanteVenta,
    DatosItemVenta,
    DatosPagoVenta,
    DatosVenta,
    DatosVentaEnCurso,
    ItemVentaEntrada,
    TipoComprobanteVenta,
)
from logica.ventas.protocolo import Impresion

logger = logging.getLogger("indumentaria.logica.ventas")

_CUANTIZACION_MONEDA = Decimal("0.01")
_CERO = Decimal("0.00")
_CIEN = Decimal("100.00")


def _ahora_buenos_aires() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Buenos Aires."""
    return datetime.now(tz=ZONA_HORARIA)


def _normalizar_codigo(codigo: str) -> str:
    """Valida que el codigo de producto sea una cadena no vacia de hasta 64 caracteres."""
    if not isinstance(codigo, str):
        raise ErrorDatosVentaInvalidos(
            "El campo 'codigo_producto' debe ser una cadena de texto."
        )
    limpio = codigo.strip()
    if not limpio:
        raise ErrorDatosVentaInvalidos(
            "El campo 'codigo_producto' es obligatorio y no puede estar vacio."
        )
    if len(limpio) > 64:
        raise ErrorDatosVentaInvalidos(
            "El campo 'codigo_producto' no puede superar los 64 caracteres."
        )
    return limpio


def _validar_cantidad_positiva(cantidad: int, nombre_campo: str = "cantidad") -> int:
    """Valida que la cantidad sea un numero entero estrictamente mayor a cero."""
    if isinstance(cantidad, bool) or not isinstance(cantidad, int):
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' debe ser un numero entero."
        )
    if cantidad <= 0:
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' debe ser mayor a cero."
        )
    return cantidad


def _normalizar_decimal_no_negativo(valor: Decimal, nombre_campo: str) -> Decimal:
    """Valida que un valor monetario o porcentaje sea un Decimal >= 0.00 (prohibiendo float)."""
    if isinstance(valor, float) or not isinstance(valor, Decimal):
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' debe expresarse como Decimal (no se admite float)."
        )
    if valor.is_nan() or valor.is_infinite():
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' no contiene un valor Decimal valido."
        )
    try:
        cuantizado = valor.quantize(_CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' excede la precision permitida."
        ) from exc

    if cuantizado < _CERO:
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' no puede ser negativo."
        )
    return cuantizado


def _normalizar_importe_pago(valor: Decimal) -> Decimal:
    """Valida que el importe de un pago sea un Decimal estrictamente positivo (Subfuncion 6.14)."""
    if isinstance(valor, float) or not isinstance(valor, Decimal):
        raise ErrorPagoInvalidoVenta(
            "El importe del pago debe expresarse como Decimal (no se admite float)."
        )
    if valor.is_nan() or valor.is_infinite():
        raise ErrorPagoInvalidoVenta(
            "El importe del pago no contiene un valor Decimal valido."
        )
    try:
        cuantizado = valor.quantize(_CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ErrorPagoInvalidoVenta(
            "El importe del pago excede la precision monetaria permitida."
        ) from exc

    if cuantizado <= _CERO:
        raise ErrorPagoInvalidoVenta(
            "El importe de cada pago debe ser mayor a cero."
        )
    return cuantizado


def _normalizar_medio_pago_venta(medio_pago: MedioPago | str) -> MedioPago:
    """Valida que el medio de pago sea admitido en una venta sin promociones (CU 6.1 y 6.14)."""
    if isinstance(medio_pago, str) and medio_pago.strip().lower() == "saldo_a_favor":
        raise ErrorPagoInvalidoVenta(
            "El medio de pago 'saldo_a_favor' solo esta disponible en un cambio de mercaderia."
        )
    try:
        medio = MedioPago.desde_valor(medio_pago)
    except ErrorDatosCajaInvalidos as exc:
        raise ErrorPagoInvalidoVenta(str(exc)) from exc

    if medio == MedioPago.CREDITO_CUOTAS:
        raise ErrorPagoInvalidoVenta(
            "El pago con credito en cuotas requiere una promocion vigente (fuera del MVP)."
        )
    if medio not in MEDIOS_PAGO_VENTA_MVP:
        raise ErrorPagoInvalidoVenta(
            f"El medio de pago '{medio.value}' no esta habilitado para esta venta."
        )
    return medio


def _calcular_precio_unitario_item(
    precio_lista: Decimal,
    *,
    precio_unitario: Decimal | None = None,
    porcentaje_descuento: Decimal | None = None,
    monto_descuento_unitario: Decimal | None = None,
) -> Decimal:
    """Calcula el precio unitario efectivo de un item aplicando edicion manual o descuento."""
    opciones_indicadas = sum(
        1
        for opt in (precio_unitario, porcentaje_descuento, monto_descuento_unitario)
        if opt is not None
    )
    if opciones_indicadas > 1:
        raise ErrorDatosVentaInvalidos(
            "Debe indicar a lo sumo una modalidad de ajuste de precio por item "
            "(precio_unitario, porcentaje_descuento o monto_descuento_unitario)."
        )

    if precio_unitario is not None:
        return _normalizar_decimal_no_negativo(precio_unitario, "precio_unitario")

    if porcentaje_descuento is not None:
        porcentaje = _normalizar_decimal_no_negativo(
            porcentaje_descuento, "porcentaje_descuento"
        )
        if porcentaje > _CIEN:
            raise ErrorDatosVentaInvalidos(
                "El porcentaje de descuento no puede superar el 100%."
            )
        descuento = (precio_lista * porcentaje / _CIEN).quantize(
            _CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
        )
        return (precio_lista - descuento).quantize(_CUANTIZACION_MONEDA)

    if monto_descuento_unitario is not None:
        descuento_monto = _normalizar_decimal_no_negativo(
            monto_descuento_unitario, "monto_descuento_unitario"
        )
        if descuento_monto > precio_lista:
            raise ErrorDatosVentaInvalidos(
                f"El descuento unitario ({descuento_monto}) no puede superar el precio de lista ({precio_lista})."
            )
        return (precio_lista - descuento_monto).quantize(_CUANTIZACION_MONEDA)

    return precio_lista.quantize(_CUANTIZACION_MONEDA)


@dataclass
class _RenglonEnCurso:
    """Estado mutable interno de un renglon dentro de una venta en curso."""

    codigo_producto: str
    nombre: str
    talle: str
    cantidad: int
    precio_lista: Decimal
    precio_unitario_base: Decimal


@dataclass
class _VentaEnCursoInterna:
    """Estado mutable interno de una venta en curso antes de confirmarse."""

    id: UUID
    jornada_id: UUID
    usuario_id: UUID
    renglones: list[_RenglonEnCurso] = field(default_factory=list)
    pagos: list[DatosPagoVenta] = field(default_factory=list)
    tipo_comprobante: TipoComprobanteVenta = TipoComprobanteVenta.TICKET_NO_FISCAL
    porcentaje_descuento_global: Decimal | None = None
    monto_descuento_global: Decimal | None = None


class DobleImpresion:
    """Doble de prueba para la interfaz requerida ``Impresion`` (Etapa 07)."""

    def __init__(self) -> None:
        self.comprobantes_impresos: list[tuple[DatosComprobanteVenta, DatosVenta]] = []

    def imprimir_comprobante(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> None:
        """Registra en memoria el comprobante emitido para su verificacion en pruebas."""
        self.comprobantes_impresos.append((comprobante, venta))


class DobleEmisionComprobantes:
    """Doble de prueba para la interfaz requerida ``EmisionComprobantes`` (Etapa 07 sin ARCA)."""


class ServicioVentas:
    """Implementacion de la interfaz ``GestionVentas`` (CU 6.1 Realizar una venta y 6.14 Registrar pago)."""

    def __init__(
        self,
        persistencia: Persistencia,
        gestion_usuarios: GestionUsuarios,
        gestion_catalogo: GestionCatalogo,
        gestion_stock: GestionStock,
        gestion_caja: GestionCaja,
        impresion: Impresion | None = None,
        emision_comprobantes: EmisionComprobantes | None = None,
    ) -> None:
        self._persistencia = persistencia
        self._gestion_usuarios = gestion_usuarios
        self._gestion_catalogo = gestion_catalogo
        self._gestion_stock = gestion_stock
        self._gestion_caja = gestion_caja
        self._impresion: Impresion = (
            impresion if impresion is not None else DobleImpresion()
        )
        self._emision_comprobantes: EmisionComprobantes = (
            emision_comprobantes
            if emision_comprobantes is not None
            else DobleEmisionComprobantes()
        )
        self._ventas_en_curso: dict[UUID, _VentaEnCursoInterna] = {}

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

        codigo_limpio = _normalizar_codigo(codigo_producto)
        cantidad_valida = _validar_cantidad_positiva(cantidad, "cantidad")

        # Paso 2 y Extension 2a: verificar que el producto exista y este activo en el catalogo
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

        # Validar parametros de precio/descuento antes de verificar stock
        precio_calculado = _calcular_precio_unitario_item(
            producto.precio_venta,
            precio_unitario=precio_unitario,
            porcentaje_descuento=porcentaje_descuento,
            monto_descuento_unitario=monto_descuento_unitario,
        )
        tiene_ajuste_explicito = any(
            opt is not None
            for opt in (precio_unitario, porcentaje_descuento, monto_descuento_unitario)
        )

        # Paso 2 y Extension 2b: verificar disponibilidad de stock (prohibido vender con stock 0 o insuficiente)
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
                    precio_lista=producto.precio_venta.quantize(_CUANTIZACION_MONEDA),
                    precio_unitario_base=precio_calculado,
                )
            )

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
            porc = _normalizar_decimal_no_negativo(
                porcentaje_descuento, "porcentaje_descuento"
            )
            if porc > _CIEN:
                raise ErrorDatosVentaInvalidos(
                    "El porcentaje de descuento global no puede superar el 100%."
                )
            venta_interna.porcentaje_descuento_global = porc
            venta_interna.monto_descuento_global = None
        elif monto_descuento is not None:
            monto = _normalizar_decimal_no_negativo(
                monto_descuento, "monto_descuento"
            )
            subtotal_base = sum(
                (r.precio_unitario_base * r.cantidad for r in venta_interna.renglones),
                _CERO,
            ).quantize(_CUANTIZACION_MONEDA)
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
    ) -> DatosVentaEnCurso:
        """Elige el tipo de comprobante para la venta en curso (CU 6.1 paso 4 y Extension 4a)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)
        tipo_valido = self._validar_tipo_comprobante_habilitado(tipo_comprobante)
        venta_interna.tipo_comprobante = tipo_valido
        return self._construir_datos_venta_en_curso(venta_interna)

    def registrar_pago_en_venta(
        self,
        venta_id: UUID,
        medio_pago: MedioPago | str,
        importe: Decimal,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Registra un medio de pago y su importe en la venta en curso (CU 6.1 paso 5, 5a y 6.14)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)

        pago_valido = self._crear_pago_validado(medio_pago, importe)
        venta_interna.pagos.append(pago_valido)
        return self._construir_datos_venta_en_curso(venta_interna)

    def reemplazar_pagos_en_venta(
        self,
        venta_id: UUID,
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]],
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
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]] | None = None,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
    ) -> DatosVenta:
        """Verifica pagos, registra la venta, descuenta stock y emite el comprobante (CU 6.1 pasos 6, 8 y 9)."""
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

        if pagos is not None:
            if not pagos:
                raise ErrorPagoInsuficiente(
                    total_venta=self._construir_datos_venta_en_curso(venta_interna).total,
                    total_pagado=_CERO,
                )
            venta_interna.pagos = list(self._normalizar_secuencia_pagos(pagos))

        estado_calculado = self._construir_datos_venta_en_curso(venta_interna)

        # Paso 6 y Extension 6a (Subfuncion 6.14 paso 4): verificar que los pagos cubran exactamente el total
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

        # Verificar que la jornada de caja siga abierta al momento de confirmar
        jornada_abierta = self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)
        venta_interna.jornada_id = jornada_abierta.id

        # Re-verificar disponibilidad de productos antes de descontar stock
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

        # Paso 8: descontar stock a traves de la interfaz GestionStock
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

        # Persistir la venta, sus items, pagos y el comprobante ticket_no_fiscal
        try:
            datos_venta = self._persistir_venta_confirmada(
                estado_calculado=estado_calculado,
                jornada_id=jornada_abierta.id,
                actor_id=actor_id,
            )
            # Paso 9: emitir el comprobante mediante la interfaz Impresion
            self._impresion.imprimir_comprobante(datos_venta.comprobante, datos_venta)
        except Exception:
            self._revertir_descuento_stock_en_emergencia(pares_descuento)
            raise

        # Finalizar la venta en curso y liberar el bloqueo de cierre en Caja
        self._ventas_en_curso.pop(venta_id, None)
        self._gestion_caja.registrar_fin_operacion()

        logger.info(
            "Venta confirmada (venta_id=%s, jornada_id=%s, total=%s, comprobante=%s #%d) por actor_id=%s.",
            datos_venta.id,
            datos_venta.jornada_id,
            datos_venta.total,
            datos_venta.comprobante.tipo_comprobante.value,
            datos_venta.comprobante.numero_comprobante,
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
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]],
        *,
        actor_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str = TipoComprobanteVenta.TICKET_NO_FISCAL,
        porcentaje_descuento_global: Decimal | None = None,
        monto_descuento_global: Decimal | None = None,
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

    @staticmethod
    def _validar_tipo_comprobante_habilitado(
        tipo_comprobante: TipoComprobanteVenta | str,
    ) -> TipoComprobanteVenta:
        """Verifica que el tipo de comprobante sea valido y este habilitado en esta etapa."""
        tipo = TipoComprobanteVenta.desde_valor(tipo_comprobante)
        if tipo != TipoComprobanteVenta.TICKET_NO_FISCAL:
            raise ErrorComprobanteNoSoportado(
                "En esta etapa solo se encuentra habilitada la emision de 'ticket_no_fiscal' (sin ARCA)."
            )
        return tipo

    @staticmethod
    def _crear_pago_validado(
        medio_pago: MedioPago | str,
        importe: Decimal,
    ) -> DatosPagoVenta:
        """Valida y construye un DatosPagoVenta para la subfuncion 6.14 Registrar pago."""
        medio = _normalizar_medio_pago_venta(medio_pago)
        importe_valido = _normalizar_importe_pago(importe)
        return DatosPagoVenta(
            medio_pago=medio,
            importe=importe_valido,
            cuotas=1,
            recargo=_CERO,
        )

    @classmethod
    def _normalizar_secuencia_pagos(
        cls,
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]],
    ) -> list[DatosPagoVenta]:
        """Valida una secuencia de pagos en formato DatosPagoVenta o tupla (medio, importe)."""
        if not isinstance(pagos, Sequence) or isinstance(pagos, (str, bytes)):
            raise ErrorPagoInvalidoVenta(
                "Los pagos deben suministrarse como una secuencia de pagos."
            )

        resultado: list[DatosPagoVenta] = []
        for elemento in pagos:
            if isinstance(elemento, DatosPagoVenta):
                if elemento.cuotas != 1 or elemento.recargo != _CERO:
                    raise ErrorPagoInvalidoVenta(
                        "Las ventas en cuotas con recargo requieren promociones habilitadas (fuera del MVP)."
                    )
                resultado.append(
                    cls._crear_pago_validado(elemento.medio_pago, elemento.importe)
                )
            elif isinstance(elemento, tuple) and len(elemento) == 2:
                medio_raw, importe_raw = elemento
                resultado.append(cls._crear_pago_validado(medio_raw, importe_raw))
            else:
                raise ErrorPagoInvalidoVenta(
                    "Cada pago debe ser una instancia de DatosPagoVenta o una tupla (medio_pago, importe)."
                )
        return resultado

    @staticmethod
    def _construir_datos_venta_en_curso(
        venta_interna: _VentaEnCursoInterna,
    ) -> DatosVentaEnCurso:
        """Calcula los importes de cada renglon, descuentos, subtotal, total y saldo pendiente (CU 6.1 paso 3)."""
        subtotal_lista = _CERO
        subtotal_base = _CERO
        for r in venta_interna.renglones:
            subtotal_lista += (r.precio_lista * r.cantidad).quantize(
                _CUANTIZACION_MONEDA
            )
            subtotal_base += (r.precio_unitario_base * r.cantidad).quantize(
                _CUANTIZACION_MONEDA
            )

        items_calculados: list[DatosItemVenta] = []
        if venta_interna.porcentaje_descuento_global is not None:
            factor = (_CIEN - venta_interna.porcentaje_descuento_global) / _CIEN
            for r in venta_interna.renglones:
                precio_final = (r.precio_unitario_base * factor).quantize(
                    _CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
                )
                sub_renglon = (precio_final * r.cantidad).quantize(
                    _CUANTIZACION_MONEDA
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
                (i.subtotal for i in items_calculados), _CERO
            ).quantize(_CUANTIZACION_MONEDA)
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
                _CUANTIZACION_MONEDA
            )
            for r in venta_interna.renglones:
                if subtotal_base > _CERO:
                    proporcion = (r.precio_unitario_base * subtotal_final) / subtotal_base
                    precio_final = proporcion.quantize(
                        _CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
                    )
                else:
                    precio_final = _CERO
                sub_renglon = (precio_final * r.cantidad).quantize(
                    _CUANTIZACION_MONEDA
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
                (i.subtotal for i in items_calculados), _CERO
            ).quantize(_CUANTIZACION_MONEDA)
            diferencia_redondeo = (subtotal_final - suma_subtotales_items).quantize(
                _CUANTIZACION_MONEDA
            )
            if diferencia_redondeo != _CERO and items_calculados[-1].cantidad == 1:
                ultimo = items_calculados[-1]
                nuevo_precio_ultimo = (
                    ultimo.precio_unitario + diferencia_redondeo
                ).quantize(_CUANTIZACION_MONEDA)
                if nuevo_precio_ultimo >= _CERO:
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
                    _CUANTIZACION_MONEDA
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

        descuento_total = (subtotal_lista - subtotal_final).quantize(
            _CUANTIZACION_MONEDA
        )
        if descuento_total < _CERO:
            descuento_total = _CERO

        recargo_total = sum(
            (p.recargo for p in venta_interna.pagos), _CERO
        ).quantize(_CUANTIZACION_MONEDA)
        total = (subtotal_final + recargo_total).quantize(_CUANTIZACION_MONEDA)
        total_pagado = sum(
            (p.importe for p in venta_interna.pagos), _CERO
        ).quantize(_CUANTIZACION_MONEDA)
        saldo_pendiente = max(_CERO, (total - total_pagado).quantize(_CUANTIZACION_MONEDA))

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
        )

    def _persistir_venta_confirmada(
        self,
        *,
        estado_calculado: DatosVentaEnCurso,
        jornada_id: UUID,
        actor_id: UUID,
    ) -> DatosVenta:
        """Persiste en una transaccion las entidades Venta, ItemVenta, Pago y Comprobante."""
        def _operacion_guardar(sesion: Session) -> DatosVenta:
            ahora = _ahora_buenos_aires()

            consulta_max_numero = select(
                func.coalesce(func.max(Comprobante.numero_comprobante), 0)
            ).where(
                Comprobante.tipo_comprobante
                == estado_calculado.tipo_comprobante.value
            )
            ultimo_numero = int(sesion.scalar(consulta_max_numero) or 0)
            numero_comprobante = ultimo_numero + 1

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
                saldo_a_favor_aplicado=_CERO,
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
                    promocion_id=None,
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
                    )
                )

            entidad_comprobante = Comprobante(
                venta_id=entidad_venta.id,
                tipo_comprobante=estado_calculado.tipo_comprobante.value,
                punto_venta=None,
                numero_comprobante=numero_comprobante,
                cae=None,
                vencimiento_cae=None,
                importe_total=estado_calculado.total,
                comprobante_asociado_id=None,
                emitido_en=ahora,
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
                    _CUANTIZACION_MONEDA
                ),
                emitido_en=entidad_comprobante.emitido_en,
            )

            return DatosVenta(
                id=entidad_venta.id,
                jornada_id=entidad_venta.jornada_id,
                usuario_id=entidad_venta.usuario_id,
                fecha_hora=entidad_venta.fecha_hora,
                subtotal_lista=estado_calculado.subtotal_lista,
                descuento_total=estado_calculado.descuento_total,
                subtotal=entidad_venta.subtotal.quantize(_CUANTIZACION_MONEDA),
                recargo_total=entidad_venta.recargo_total.quantize(
                    _CUANTIZACION_MONEDA
                ),
                total=entidad_venta.total.quantize(_CUANTIZACION_MONEDA),
                estado=entidad_venta.estado,
                items=tuple(items_dto),
                pagos=tuple(pagos_dto),
                comprobante=comprobante_dto,
            )

        return self._persistencia.ejecutar_escritura(_operacion_guardar)

    def _revertir_descuento_stock_en_emergencia(
        self,
        pares_descuento: Sequence[tuple[str, int]],
    ) -> None:
        """Restaura el stock descontado si ocurriera un fallo inesperado al persistir o emitir la venta."""
        def _operacion_restaurar(sesion: Session) -> None:
            ahora = _ahora_buenos_aires()
            for codigo, cantidad in pares_descuento:
                stk = sesion.get(Stock, codigo)
                if stk is not None:
                    stk.cantidad += cantidad
                    stk.actualizado_en = ahora
            sesion.flush()

        try:
            self._persistencia.ejecutar_escritura(_operacion_restaurar)
        except Exception:
            logger.exception(
                "Error al intentar revertir el descuento de stock tras una falla en confirmar_venta."
            )
