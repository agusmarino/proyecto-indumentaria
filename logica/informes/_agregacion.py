"""Helpers de validacion, construccion de movimientos y agregacion para Informes (CU 6.12)."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from acceso_datos import Comprobante, Venta
from configuracion import ZONA_HORARIA
from logica.informes.errores import ErrorDatosInformeInvalidos
from logica.informes.modelos import (
    DatosPagoMovimiento,
    InformeVentas,
    MedioPagoInforme,
    MovimientoInforme,
    TipoMovimientoInforme,
    TipoPeriodoInforme,
    TotalMedioPagoInforme,
)

CUANTIZACION_MONEDA = Decimal("0.01")
CERO = Decimal("0.00")

MEDIOS_PAGO_BASE: tuple[MedioPagoInforme, ...] = (
    MedioPagoInforme.EFECTIVO,
    MedioPagoInforme.DEBITO,
    MedioPagoInforme.CREDITO_1_PAGO,
    MedioPagoInforme.QR,
    MedioPagoInforme.TRANSFERENCIA,
)

ORDEN_MEDIOS_PAGO: dict[MedioPagoInforme, int] = {
    medio: indice for indice, medio in enumerate(MedioPagoInforme)
}

ORDEN_TIPO_MOVIMIENTO: dict[TipoMovimientoInforme, int] = {
    TipoMovimientoInforme.VENTA: 1,
    TipoMovimientoInforme.NOTA_CREDITO: 2,
    TipoMovimientoInforme.CAMBIO: 3,
    TipoMovimientoInforme.ANULACION: 4,
}


def asegurar_zona_buenos_aires(instante: datetime) -> datetime:
    """Normaliza un datetime a la zona horaria de Buenos Aires."""
    if instante.tzinfo is None:
        return instante.replace(tzinfo=ZONA_HORARIA)
    return instante.astimezone(ZONA_HORARIA)


def validar_uuid(valor: UUID, nombre_campo: str) -> UUID:
    """Valida que el identificador sea una instancia de UUID."""
    if not isinstance(valor, UUID):
        raise ErrorDatosInformeInvalidos(
            f"El campo '{nombre_campo}' debe ser un UUID valido."
        )
    return valor


def validar_fecha(valor: date, nombre_campo: str) -> date:
    """Valida que el valor sea una instancia de ``datetime.date`` (y no ``datetime``)."""
    if isinstance(valor, datetime) or not isinstance(valor, date):
        raise ErrorDatosInformeInvalidos(
            f"El campo '{nombre_campo}' debe ser una fecha valida (datetime.date)."
        )
    return valor


def validar_anio_y_mes(anio: int, mes: int) -> tuple[int, int]:
    """Valida que el anio y el mes calendario sean enteros validos."""
    if isinstance(anio, bool) or not isinstance(anio, int):
        raise ErrorDatosInformeInvalidos(
            "El campo 'anio' debe ser un numero entero."
        )
    if anio < 1900 or anio > 9999:
        raise ErrorDatosInformeInvalidos(
            "El campo 'anio' debe estar comprendido entre 1900 y 9999."
        )
    if isinstance(mes, bool) or not isinstance(mes, int):
        raise ErrorDatosInformeInvalidos(
            "El campo 'mes' debe ser un numero entero."
        )
    if mes < 1 or mes > 12:
        raise ErrorDatosInformeInvalidos(
            "El campo 'mes' debe estar comprendido entre 1 y 12."
        )
    return anio, mes


def normalizar_filtros_opcionales(
    medio_pago: MedioPagoInforme | str | None,
    tipo_movimiento: TipoMovimientoInforme | str | None,
) -> tuple[MedioPagoInforme | None, TipoMovimientoInforme | None]:
    """Valida y normaliza los filtros opcionales de medio de pago y tipo de movimiento."""
    medio_norm = (
        MedioPagoInforme.desde_valor(medio_pago)
        if medio_pago is not None
        else None
    )
    tipo_norm = (
        TipoMovimientoInforme.desde_valor(tipo_movimiento)
        if tipo_movimiento is not None
        else None
    )
    return medio_norm, tipo_norm


def obtener_comprobante_principal(venta: Venta) -> Comprobante | None:
    """Devuelve el comprobante principal (factura_b o ticket_no_fiscal) de una venta."""
    comprobantes_ordenados = sorted(
        venta.comprobantes,
        key=lambda c: asegurar_zona_buenos_aires(c.emitido_en),
    )
    return next(
        (
            c
            for c in comprobantes_ordenados
            if c.tipo_comprobante in ("factura_b", "ticket_no_fiscal")
        ),
        comprobantes_ordenados[0] if comprobantes_ordenados else None,
    )


def construir_movimiento_venta_o_cambio(venta: Venta) -> MovimientoInforme:
    """Construye un MovimientoInforme de tipo VENTA o CAMBIO a partir de la entidad Venta."""
    pagos_dto = tuple(
        DatosPagoMovimiento(
            medio_pago=MedioPagoInforme.desde_valor(p.medio_pago),
            importe=p.importe.quantize(CUANTIZACION_MONEDA),
            cuotas=p.cuotas,
            recargo=p.recargo.quantize(CUANTIZACION_MONEDA),
        )
        for p in venta.pagos
    )
    comp_principal = obtener_comprobante_principal(venta)
    total_venta = venta.total.quantize(CUANTIZACION_MONEDA)

    if venta.es_cambio:
        saldo_aplicado = venta.saldo_a_favor_aplicado.quantize(
            CUANTIZACION_MONEDA
        )
        diferencia = sum((p.importe for p in pagos_dto), CERO).quantize(
            CUANTIZACION_MONEDA
        )
        return MovimientoInforme(
            tipo=TipoMovimientoInforme.CAMBIO,
            fecha_hora=asegurar_zona_buenos_aires(venta.fecha_hora),
            total=total_venta,
            medios_pago=pagos_dto,
            venta_id=venta.id,
            jornada_id=venta.jornada_id,
            comprobante_id=(
                comp_principal.id if comp_principal is not None else None
            ),
            tipo_comprobante=(
                comp_principal.tipo_comprobante
                if comp_principal is not None
                else None
            ),
            numero_comprobante=(
                comp_principal.numero_comprobante
                if comp_principal is not None
                else None
            ),
            punto_venta=(
                comp_principal.punto_venta
                if comp_principal is not None
                else None
            ),
            cae=comp_principal.cae if comp_principal is not None else None,
            saldo_a_favor_aplicado=saldo_aplicado,
            diferencia_abonada=diferencia,
            codigo_prenda_devuelta=venta.codigo_prenda_devuelta,
            venta_origen_id=venta.venta_origen_id,
        )

    return MovimientoInforme(
        tipo=TipoMovimientoInforme.VENTA,
        fecha_hora=asegurar_zona_buenos_aires(venta.fecha_hora),
        total=total_venta,
        medios_pago=pagos_dto,
        venta_id=venta.id,
        jornada_id=venta.jornada_id,
        comprobante_id=(
            comp_principal.id if comp_principal is not None else None
        ),
        tipo_comprobante=(
            comp_principal.tipo_comprobante
            if comp_principal is not None
            else None
        ),
        numero_comprobante=(
            comp_principal.numero_comprobante
            if comp_principal is not None
            else None
        ),
        punto_venta=(
            comp_principal.punto_venta
            if comp_principal is not None
            else None
        ),
        cae=comp_principal.cae if comp_principal is not None else None,
    )


def construir_movimiento_anulacion(venta: Venta) -> MovimientoInforme:
    """Construye un MovimientoInforme de tipo ANULACION con importes negativos en la jornada de anulacion."""
    pagos_negativos = tuple(
        DatosPagoMovimiento(
            medio_pago=MedioPagoInforme.desde_valor(p.medio_pago),
            importe=(-p.importe).quantize(CUANTIZACION_MONEDA),
            cuotas=p.cuotas,
            recargo=(-p.recargo).quantize(CUANTIZACION_MONEDA),
        )
        for p in venta.pagos
    )
    comp_principal = obtener_comprobante_principal(venta)
    total_negativo = (-venta.total).quantize(CUANTIZACION_MONEDA)
    fecha_anulacion = asegurar_zona_buenos_aires(
        venta.anulada_en
        if venta.anulada_en is not None
        else venta.fecha_hora
    )
    jornada_anulacion = (
        venta.jornada_anulacion_id
        if venta.jornada_anulacion_id is not None
        else venta.jornada_id
    )

    return MovimientoInforme(
        tipo=TipoMovimientoInforme.ANULACION,
        fecha_hora=fecha_anulacion,
        total=total_negativo,
        medios_pago=pagos_negativos,
        venta_id=venta.id,
        jornada_id=jornada_anulacion,
        comprobante_id=(
            comp_principal.id if comp_principal is not None else None
        ),
        tipo_comprobante=(
            comp_principal.tipo_comprobante
            if comp_principal is not None
            else None
        ),
        numero_comprobante=(
            comp_principal.numero_comprobante
            if comp_principal is not None
            else None
        ),
        punto_venta=(
            comp_principal.punto_venta
            if comp_principal is not None
            else None
        ),
        cae=comp_principal.cae if comp_principal is not None else None,
    )


def construir_movimiento_nota_credito(
    *,
    venta: Venta,
    comprobante_nc: Comprobante,
    jornada_id: UUID,
    fecha_hora: datetime,
) -> MovimientoInforme:
    """Construye un MovimientoInforme de tipo NOTA_CREDITO para una Nota de Credito B emitida."""
    pagos_origen = tuple(
        DatosPagoMovimiento(
            medio_pago=MedioPagoInforme.desde_valor(p.medio_pago),
            importe=p.importe.quantize(CUANTIZACION_MONEDA),
            cuotas=p.cuotas,
            recargo=p.recargo.quantize(CUANTIZACION_MONEDA),
        )
        for p in venta.pagos
    )
    return MovimientoInforme(
        tipo=TipoMovimientoInforme.NOTA_CREDITO,
        fecha_hora=fecha_hora,
        total=comprobante_nc.importe_total.quantize(CUANTIZACION_MONEDA),
        medios_pago=pagos_origen,
        venta_id=venta.id,
        jornada_id=jornada_id,
        comprobante_id=comprobante_nc.id,
        tipo_comprobante=comprobante_nc.tipo_comprobante,
        numero_comprobante=comprobante_nc.numero_comprobante,
        punto_venta=comprobante_nc.punto_venta,
        cae=comprobante_nc.cae,
    )


def ordenar_movimientos(
    movimientos: list[MovimientoInforme],
) -> list[MovimientoInforme]:
    """Ordena los movimientos cronologicamente por fecha y hora."""
    return sorted(
        movimientos,
        key=lambda m: (
            m.fecha_hora,
            ORDEN_TIPO_MOVIMIENTO.get(m.tipo, 99),
            str(m.venta_id),
        ),
    )


def construir_informe(
    *,
    tipo_periodo: TipoPeriodoInforme,
    movimientos_base: list[MovimientoInforme],
    es_parcial: bool,
    jornada_id: UUID | None = None,
    jornada_abierta: bool | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    anio: int | None = None,
    mes: int | None = None,
    filtro_medio_pago: MedioPagoInforme | None = None,
    filtro_tipo_movimiento: TipoMovimientoInforme | None = None,
) -> InformeVentas:
    """Aplica filtros opcionales y calcula los totales por medio de pago, saldo a favor y notas de credito."""
    movimientos_filtrados = list(movimientos_base)

    if filtro_tipo_movimiento is not None:
        movimientos_filtrados = [
            m
            for m in movimientos_filtrados
            if m.tipo == filtro_tipo_movimiento
        ]

    if filtro_medio_pago is not None:
        movimientos_filtrados = [
            m
            for m in movimientos_filtrados
            if any(p.medio_pago == filtro_medio_pago for p in m.medios_pago)
        ]

    acumulado_por_medio: dict[MedioPagoInforme, Decimal] = {
        medio: CERO for medio in MEDIOS_PAGO_BASE
    }
    if filtro_medio_pago is not None:
        acumulado_por_medio.setdefault(filtro_medio_pago, CERO)

    total_saldo_a_favor = CERO
    total_notas_credito = CERO

    for mov in movimientos_filtrados:
        if mov.tipo == TipoMovimientoInforme.CAMBIO:
            total_saldo_a_favor = (
                total_saldo_a_favor + mov.saldo_a_favor_aplicado
            ).quantize(CUANTIZACION_MONEDA)

        if mov.tipo == TipoMovimientoInforme.NOTA_CREDITO:
            total_notas_credito = (
                total_notas_credito + mov.total
            ).quantize(CUANTIZACION_MONEDA)
            continue

        for pago in mov.medios_pago:
            if (
                filtro_medio_pago is not None
                and pago.medio_pago != filtro_medio_pago
            ):
                continue
            acumulado_por_medio[pago.medio_pago] = (
                acumulado_por_medio.get(pago.medio_pago, CERO) + pago.importe
            ).quantize(CUANTIZACION_MONEDA)

    medios_ordenados = sorted(
        acumulado_por_medio.keys(),
        key=lambda m: ORDEN_MEDIOS_PAGO.get(m, 999),
    )
    totales_tupla = tuple(
        TotalMedioPagoInforme(
            medio_pago=medio,
            total=acumulado_por_medio[medio].quantize(CUANTIZACION_MONEDA),
        )
        for medio in medios_ordenados
    )

    total_general = sum((t.total for t in totales_tupla), CERO).quantize(
        CUANTIZACION_MONEDA
    )

    return InformeVentas(
        tipo_periodo=tipo_periodo,
        movimientos=tuple(movimientos_filtrados),
        totales_por_medio_pago=totales_tupla,
        total_general=total_general,
        total_saldo_a_favor_aplicado=total_saldo_a_favor,
        total_notas_credito=total_notas_credito,
        sin_movimientos=(len(movimientos_filtrados) == 0),
        es_parcial=es_parcial,
        jornada_id=jornada_id,
        jornada_abierta=jornada_abierta,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        anio=anio,
        mes=mes,
        filtro_medio_pago=filtro_medio_pago,
        filtro_tipo_movimiento=filtro_tipo_movimiento,
    )
