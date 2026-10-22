"""Modelos de dominio, tipos de comprobante y DTOs de la parte Ventas (CU 6.1 y 6.14)."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from logica.caja.modelos import MedioPago
from logica.ventas.errores import ErrorDatosVentaInvalidos


class TipoComprobanteVenta(StrEnum):
    """Tipos de comprobante elegibles al realizar una venta (CU 6.1 paso 4)."""

    TICKET_NO_FISCAL = "ticket_no_fiscal"
    FACTURA_B = "factura_b"

    @classmethod
    def desde_valor(
        cls, valor: "TipoComprobanteVenta | str"
    ) -> "TipoComprobanteVenta":
        """Convierte una cadena o TipoComprobanteVenta en una instancia valida."""
        if isinstance(valor, cls):
            return valor
        if isinstance(valor, str):
            limpio = valor.strip().lower()
            for miembro in cls:
                if miembro.value == limpio:
                    return miembro
        raise ErrorDatosVentaInvalidos(
            f"Tipo de comprobante invalido: '{valor}'. Valores permitidos: "
            + ", ".join(f"'{m.value}'" for m in cls)
            + "."
        )


MEDIOS_PAGO_VENTA_MVP: tuple[MedioPago, ...] = (
    MedioPago.EFECTIVO,
    MedioPago.DEBITO,
    MedioPago.CREDITO_1_PAGO,
    MedioPago.QR,
    MedioPago.TRANSFERENCIA,
)


@dataclass(frozen=True)
class ItemVentaEntrada:
    """Datos de entrada para agregar un producto a una venta (CU 6.1 paso 2)."""

    codigo_producto: str
    cantidad: int = 1
    precio_unitario: Decimal | None = None
    porcentaje_descuento: Decimal | None = None
    monto_descuento_unitario: Decimal | None = None


@dataclass(frozen=True)
class DatosItemVenta:
    """Renglon calculado o registrado dentro de una venta (CU 6.1 pasos 2, 3 y 8)."""

    codigo_producto: str
    nombre: str
    talle: str
    cantidad: int
    precio_lista: Decimal
    precio_unitario: Decimal
    subtotal: Decimal
    id: UUID | None = None


@dataclass(frozen=True)
class DatosPagoVenta:
    """Medio de pago e importe aplicado a una venta (Subfuncion 6.14 Registrar pago)."""

    medio_pago: MedioPago
    importe: Decimal
    cuotas: int = 1
    recargo: Decimal = Decimal("0.00")
    id: UUID | None = None


@dataclass(frozen=True)
class DatosComprobanteVenta:
    """Comprobante emitido para una venta (CU 6.1 paso 9)."""

    id: UUID
    venta_id: UUID
    tipo_comprobante: TipoComprobanteVenta
    punto_venta: int | None
    numero_comprobante: int
    cae: str | None
    vencimiento_cae: date | None
    importe_total: Decimal
    emitido_en: datetime


@dataclass(frozen=True)
class DatosVentaEnCurso:
    """Estado inmutable de una venta en curso antes de confirmarse (CU 6.1 pasos 1 a 6)."""

    id: UUID
    jornada_id: UUID
    usuario_id: UUID
    items: tuple[DatosItemVenta, ...]
    pagos: tuple[DatosPagoVenta, ...]
    tipo_comprobante: TipoComprobanteVenta
    subtotal_lista: Decimal
    descuento_total: Decimal
    subtotal: Decimal
    recargo_total: Decimal
    total: Decimal
    total_pagado: Decimal
    saldo_pendiente: Decimal


@dataclass(frozen=True)
class DatosVenta:
    """Representacion inmutable de una venta confirmada y persistida (CU 6.1 pasos 8 y 9)."""

    id: UUID
    jornada_id: UUID
    usuario_id: UUID
    fecha_hora: datetime
    subtotal_lista: Decimal
    descuento_total: Decimal
    subtotal: Decimal
    recargo_total: Decimal
    total: Decimal
    estado: str
    items: tuple[DatosItemVenta, ...]
    pagos: tuple[DatosPagoVenta, ...]
    comprobante: DatosComprobanteVenta
