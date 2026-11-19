"""Funciones puras de validacion, normalizacion y calculo del subdominio Ventas."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from acceso_datos import Promocion
from logica.caja import ErrorDatosCajaInvalidos, MedioPago
from logica.ventas._estado import (
    CERO,
    CIEN,
    CUANTIZACION_MONEDA,
    hoy_buenos_aires,
)
from logica.ventas.errores import (
    ErrorDatosVentaInvalidos,
    ErrorPagoInvalidoVenta,
    ErrorPromocionInvalida,
)
from logica.ventas.modelos import (
    CUOTAS_PROMOCION_VALIDAS,
    MEDIOS_PAGO_VENTA_MVP,
    DatosPromocion,
)


def normalizar_nombre_promocion(nombre: str) -> str:
    """Valida que el nombre de la promocion sea una cadena no vacia de hasta 120 caracteres (CU 6.11)."""
    if not isinstance(nombre, str):
        raise ErrorPromocionInvalida(
            "El campo 'nombre' de la promocion debe ser una cadena de texto."
        )
    limpio = " ".join(nombre.strip().split())
    if not limpio:
        raise ErrorPromocionInvalida(
            "El campo 'nombre' de la promocion es obligatorio y no puede estar vacio."
        )
    if len(limpio) > 120:
        raise ErrorPromocionInvalida(
            "El campo 'nombre' de la promocion no puede superar los 120 caracteres."
        )
    return limpio


def validar_medio_pago_promocion(medio_pago: MedioPago | str) -> MedioPago:
    """Valida que el medio de pago de la promocion sea credito en cuotas (CU 6.11)."""
    try:
        medio = MedioPago.desde_valor(medio_pago)
    except ErrorDatosCajaInvalidos as exc:
        raise ErrorPromocionInvalida(str(exc)) from exc

    if medio != MedioPago.CREDITO_CUOTAS:
        raise ErrorPromocionInvalida(
            f"Las promociones en cuotas solo se admiten para el medio de pago '{MedioPago.CREDITO_CUOTAS.value}'."
        )
    return medio


def validar_cuotas_promocion(cuotas: int) -> int:
    """Valida que la cantidad de cuotas sea 2, 3, 4 o 6 (CU 6.11 paso 3 y Extension 3a)."""
    if isinstance(cuotas, bool) or not isinstance(cuotas, int):
        raise ErrorPromocionInvalida(
            "El campo 'cuotas' debe ser un numero entero (2, 3, 4 o 6)."
        )
    if cuotas not in CUOTAS_PROMOCION_VALIDAS:
        raise ErrorPromocionInvalida(
            f"Cantidad de cuotas invalida ({cuotas}). Valores permitidos: 2, 3, 4 o 6."
        )
    return cuotas


def validar_porcentaje_recargo_promocion(valor: Decimal) -> Decimal:
    """Valida que el porcentaje de recargo sea un Decimal >= 0.00 y <= 9999.99 (CU 6.11)."""
    if isinstance(valor, float) or not isinstance(valor, Decimal):
        raise ErrorPromocionInvalida(
            "El campo 'porcentaje_recargo' debe expresarse como Decimal (no se admite float)."
        )
    if valor.is_nan() or valor.is_infinite():
        raise ErrorPromocionInvalida(
            "El campo 'porcentaje_recargo' no contiene un valor Decimal valido."
        )
    try:
        cuantizado = valor.quantize(CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ErrorPromocionInvalida(
            "El campo 'porcentaje_recargo' excede la precision permitida."
        ) from exc

    if cuantizado < CERO:
        raise ErrorPromocionInvalida(
            "El porcentaje de recargo de la promocion no puede ser negativo."
        )
    if cuantizado > Decimal("9999.99"):
        raise ErrorPromocionInvalida(
            "El porcentaje de recargo de la promocion excede el maximo permitido."
        )
    return cuantizado


def validar_fecha_limite_promocion(
    fecha_limite: date | None,
    *,
    hoy: date | None = None,
) -> date | None:
    """Valida que fecha_limite sea None o una fecha que no haya pasado (CU 6.11 Extension 3a)."""
    if fecha_limite is None:
        return None
    if isinstance(fecha_limite, datetime) or not isinstance(fecha_limite, date):
        raise ErrorPromocionInvalida(
            "El campo 'fecha_limite' debe ser una instancia de datetime.date o None."
        )
    fecha_hoy = hoy if hoy is not None else hoy_buenos_aires()
    if fecha_limite < fecha_hoy:
        raise ErrorPromocionInvalida(
            f"La fecha limite ({fecha_limite.isoformat()}) ya paso respecto de la fecha actual ({fecha_hoy.isoformat()})."
        )
    return fecha_limite


def es_promocion_vigente(entidad: Promocion, *, hoy: date | None = None) -> bool:
    """Determina si una promocion esta activa y su fecha limite opcional no ha vencido (CU 6.11)."""
    if not entidad.activa:
        return False
    if entidad.fecha_limite is None:
        return True
    fecha_hoy = hoy if hoy is not None else hoy_buenos_aires()
    return entidad.fecha_limite >= fecha_hoy


def a_datos_promocion(
    entidad: Promocion,
    *,
    hoy: date | None = None,
) -> DatosPromocion:
    """Convierte una entidad ORM Promocion en su DTO inmutable DatosPromocion."""
    fecha_hoy = hoy if hoy is not None else hoy_buenos_aires()
    return DatosPromocion(
        id=entidad.id,
        nombre=entidad.nombre,
        medio_pago=MedioPago.desde_valor(entidad.medio_pago),
        cuotas=entidad.cuotas,
        porcentaje_recargo=entidad.porcentaje_recargo.quantize(CUANTIZACION_MONEDA),
        fecha_limite=entidad.fecha_limite,
        activa=bool(entidad.activa),
        vigente=es_promocion_vigente(entidad, hoy=fecha_hoy),
        creado_en=entidad.creado_en,
    )


def normalizar_codigo(codigo: str) -> str:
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


def validar_cantidad_positiva(cantidad: int, nombre_campo: str = "cantidad") -> int:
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


def normalizar_decimal_no_negativo(valor: Decimal, nombre_campo: str) -> Decimal:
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
        cuantizado = valor.quantize(CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' excede la precision permitida."
        ) from exc

    if cuantizado < CERO:
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' no puede ser negativo."
        )
    return cuantizado


def normalizar_importe_pago(valor: Decimal) -> Decimal:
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
        cuantizado = valor.quantize(CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ErrorPagoInvalidoVenta(
            "El importe del pago excede la precision monetaria permitida."
        ) from exc

    if cuantizado <= CERO:
        raise ErrorPagoInvalidoVenta(
            "El importe de cada pago debe ser mayor a cero."
        )
    return cuantizado


def normalizar_medio_pago_venta(medio_pago: MedioPago | str) -> MedioPago:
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


def calcular_precio_unitario_item(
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
        return normalizar_decimal_no_negativo(precio_unitario, "precio_unitario")

    if porcentaje_descuento is not None:
        porcentaje = normalizar_decimal_no_negativo(
            porcentaje_descuento, "porcentaje_descuento"
        )
        if porcentaje > CIEN:
            raise ErrorDatosVentaInvalidos(
                "El porcentaje de descuento no puede superar el 100%."
            )
        descuento = (precio_lista * porcentaje / CIEN).quantize(
            CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
        )
        return (precio_lista - descuento).quantize(CUANTIZACION_MONEDA)

    if monto_descuento_unitario is not None:
        descuento_monto = normalizar_decimal_no_negativo(
            monto_descuento_unitario, "monto_descuento_unitario"
        )
        if descuento_monto > precio_lista:
            raise ErrorDatosVentaInvalidos(
                f"El descuento unitario ({descuento_monto}) no puede superar el precio de lista ({precio_lista})."
            )
        return (precio_lista - descuento_monto).quantize(CUANTIZACION_MONEDA)

    return precio_lista.quantize(CUANTIZACION_MONEDA)
