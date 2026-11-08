"""Contexto de servicios y utilidades de presentacion para la Interfaz de usuario (PySide6)."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID

from configuracion import Configuracion, ZONA_HORARIA
from logica.caja import GestionCaja, MedioPago
from logica.catalogo import GestionCatalogo
from logica.informes import ConsultaInformes, MedioPagoInforme, TipoMovimientoInforme
from logica.stock import GestionStock
from logica.usuarios import GestionUsuarios
from logica.ventas import GestionVentas, TipoComprobanteVenta

DOC_TIPO_CONSUMIDOR_FINAL: int = 99
DOC_TIPO_DNI: int = 96
DOC_TIPO_CUIT: int = 80

ETIQUETAS_MEDIO_PAGO: dict[str, str] = {
    MedioPago.EFECTIVO.value: "Efectivo",
    MedioPago.DEBITO.value: "Debito",
    MedioPago.CREDITO_1_PAGO.value: "Credito (1 pago)",
    MedioPago.CREDITO_CUOTAS.value: "Credito en cuotas",
    MedioPago.QR.value: "QR",
    MedioPago.TRANSFERENCIA.value: "Transferencia bancaria",
}

ETIQUETAS_TIPO_COMPROBANTE: dict[str, str] = {
    TipoComprobanteVenta.TICKET_NO_FISCAL.value: "Ticket no fiscal",
    TipoComprobanteVenta.FACTURA_B.value: "Factura B (ARCA)",
    "nota_credito_b": "Nota de Credito B (ARCA)",
}

ETIQUETAS_TIPO_MOVIMIENTO: dict[str, str] = {
    TipoMovimientoInforme.VENTA.value: "Venta",
    TipoMovimientoInforme.CAMBIO.value: "Cambio",
    TipoMovimientoInforme.NOTA_CREDITO.value: "Nota de Credito B",
    TipoMovimientoInforme.ANULACION.value: "Anulacion",
}


@dataclass
class ContextoServiciosUI:
    """Agrupa las seis interfaces de la Logica de negocio y la configuracion para la Interfaz de usuario."""

    gestion_usuarios: GestionUsuarios
    gestion_catalogo: GestionCatalogo
    gestion_stock: GestionStock
    gestion_caja: GestionCaja
    gestion_ventas: GestionVentas
    consulta_informes: ConsultaInformes
    configuracion: Configuracion | None = None
    ruta_env: Path | None = None


def formatear_moneda(importe: Decimal | None) -> str:
    """Formatea un importe Decimal como cadena monetaria con dos decimales."""
    if importe is None:
        return "-"
    cuantizado = importe.quantize(Decimal("0.01"))
    return f"$ {cuantizado:.2f}"


def parsear_decimal(texto: str, nombre_campo: str = "importe") -> Decimal:
    """Convierte una cadena de entrada de usuario en un Decimal cuantizado a 2 decimales."""
    limpio = texto.strip().replace("$", "").replace(" ", "").replace(",", ".")
    if not limpio:
        raise ValueError(f"El campo '{nombre_campo}' es obligatorio.")
    try:
        valor = Decimal(limpio)
    except InvalidOperation as exc:
        raise ValueError(
            f"El campo '{nombre_campo}' debe ser un importe numerico valido."
        ) from exc
    if valor.is_nan() or valor.is_infinite():
        raise ValueError(
            f"El campo '{nombre_campo}' no contiene un importe valido."
        )
    try:
        return valor.quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError(
            f"El campo '{nombre_campo}' excede la precision monetaria permitida."
        ) from exc


def parsear_entero(texto: str, nombre_campo: str = "cantidad") -> int:
    """Convierte una cadena de entrada de usuario en un numero entero."""
    limpio = texto.strip()
    if not limpio:
        raise ValueError(f"El campo '{nombre_campo}' es obligatorio.")
    try:
        return int(limpio)
    except ValueError as exc:
        raise ValueError(
            f"El campo '{nombre_campo}' debe ser un numero entero."
        ) from exc


def parsear_uuid(texto: str, nombre_campo: str = "identificador") -> UUID:
    """Convierte una cadena en un UUID valido."""
    limpio = texto.strip()
    if not limpio:
        raise ValueError(f"El campo '{nombre_campo}' es obligatorio.")
    try:
        return UUID(limpio)
    except ValueError as exc:
        raise ValueError(
            f"El campo '{nombre_campo}' debe ser un UUID valido."
        ) from exc


def formatear_fecha_hora(instante: datetime | date | None) -> str:
    """Formatea un datetime o date en la zona horaria de Buenos Aires."""
    if instante is None:
        return "-"
    if isinstance(instante, datetime):
        if instante.tzinfo is None:
            en_ba = instante.replace(tzinfo=ZONA_HORARIA)
        else:
            en_ba = instante.astimezone(ZONA_HORARIA)
        return en_ba.strftime("%Y-%m-%d %H:%M:%S")
    return instante.strftime("%Y-%m-%d")


def etiqueta_medio_pago(medio: MedioPago | MedioPagoInforme | str) -> str:
    """Devuelve la etiqueta legible en espanol para un medio de pago."""
    clave = medio.value if hasattr(medio, "value") else str(medio)
    return ETIQUETAS_MEDIO_PAGO.get(clave, clave)


def normalizar_codigo_lector(texto: str) -> str:
    """Limpia caracteres de control ASCII (prefijos/sufijos de lector HID) y espacios de un codigo escaneado."""
    sin_control = "".join(
        c for c in texto if ord(c) >= 32 and ord(c) != 127
    )
    return sin_control.strip()
