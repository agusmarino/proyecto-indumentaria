"""Modelos de dominio, tipos de comprobante, promociones y DTOs de la parte Ventas (CU 6.1, 6.2, 6.10, 6.11 y 6.14)."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from integracion_arca.modelos import DOC_TIPO_CONSUMIDOR_FINAL
from logica.caja.modelos import MedioPago
from logica.ventas.errores import ErrorDatosVentaInvalidos


class TipoComprobanteVenta(StrEnum):
    """Tipos de comprobante elegibles al realizar una venta o cambio (CU 6.1 paso 4, CU 6.2 paso 8)."""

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

MEDIOS_PAGO_VENTA: tuple[MedioPago, ...] = (
    MedioPago.EFECTIVO,
    MedioPago.DEBITO,
    MedioPago.CREDITO_1_PAGO,
    MedioPago.CREDITO_CUOTAS,
    MedioPago.QR,
    MedioPago.TRANSFERENCIA,
)

CUOTAS_PROMOCION_VALIDAS: tuple[int, ...] = (2, 3, 4, 6)


@dataclass(frozen=True)
class DatosPromocion:
    """Representacion inmutable de una promocion de pago en cuotas con recargo (CU 6.11)."""

    id: UUID
    nombre: str
    medio_pago: MedioPago
    cuotas: int
    porcentaje_recargo: Decimal
    fecha_limite: date | None
    activa: bool
    vigente: bool
    creado_en: datetime



@dataclass(frozen=True)
class ItemVentaEntrada:
    """Datos de entrada para agregar un producto a una venta o cambio (CU 6.1 paso 2, CU 6.2 paso 6)."""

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
    devuelto: bool = False


@dataclass(frozen=True)
class DatosPagoVenta:
    """Medio de pago e importe aplicado a una venta (Subfuncion 6.14 Registrar pago)."""

    medio_pago: MedioPago
    importe: Decimal
    cuotas: int = 1
    recargo: Decimal = Decimal("0.00")
    id: UUID | None = None
    promocion_id: UUID | None = None

    @property
    def monto_base(self) -> Decimal:
        """Devuelve el monto base cubierto por este pago antes del recargo por cuotas."""
        return (self.importe - self.recargo).quantize(Decimal("0.01"))



@dataclass(frozen=True)
class DatosComprobanteVenta:
    """Comprobante emitido para una venta, cambio o anulacion (CU 6.1, 6.2, 6.10 y 6.14)."""

    id: UUID
    venta_id: UUID
    tipo_comprobante: TipoComprobanteVenta | str
    punto_venta: int | None
    numero_comprobante: int
    cae: str | None
    vencimiento_cae: date | None
    importe_total: Decimal
    emitido_en: datetime
    comprobante_asociado_id: UUID | None = None
    doc_tipo_receptor: int | None = None
    doc_nro_receptor: int | None = None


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
    doc_tipo_comprador: int = DOC_TIPO_CONSUMIDOR_FINAL
    doc_nro_comprador: int = 0


@dataclass(frozen=True)
class DatosVenta:
    """Representacion inmutable de una venta confirmada y persistida (CU 6.1, 6.2 y 6.10)."""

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
    es_cambio: bool = False
    venta_origen_id: UUID | None = None
    codigo_prenda_devuelta: str | None = None
    saldo_a_favor_aplicado: Decimal = Decimal("0.00")
    anulada_en: datetime | None = None
    anulada_por_id: UUID | None = None
    jornada_anulacion_id: UUID | None = None
    nota_credito: DatosComprobanteVenta | None = None
    advertencia_impresion: str | None = None


@dataclass(frozen=True)
class DatosPrendaDevuelta:
    """Datos de la prenda devuelta por el cliente en un cambio de mercaderia (CU 6.2 pasos 4, 5 y Ext 2c)."""

    codigo_producto: str
    nombre: str
    talle: str
    saldo_a_favor: Decimal
    valor_venta_original: Decimal | None = None
    es_anterior_al_sistema: bool = False
    item_venta_origen_id: UUID | None = None


@dataclass(frozen=True)
class DatosCambioEnCurso:
    """Estado inmutable de un cambio en curso antes de confirmarse (CU 6.2 pasos 1 a 9)."""

    id: UUID
    jornada_id: UUID
    usuario_id: UUID
    venta_origen_id: UUID | None
    prenda_devuelta: DatosPrendaDevuelta | None
    es_anterior_al_sistema: bool
    requiere_nota_credito: bool
    nota_credito_emitida: bool
    items_nuevos: tuple[DatosItemVenta, ...]
    pagos: tuple[DatosPagoVenta, ...]
    tipo_comprobante: TipoComprobanteVenta
    subtotal_lista: Decimal
    descuento_total: Decimal
    subtotal: Decimal
    recargo_total: Decimal
    total: Decimal
    saldo_a_favor: Decimal
    diferencia_a_pagar: Decimal
    total_pagado: Decimal
    saldo_pendiente: Decimal
    doc_tipo_comprador: int = DOC_TIPO_CONSUMIDOR_FINAL
    doc_nro_comprador: int = 0


@dataclass(frozen=True)
class DatosCambio:
    """Resultado inmutable de un cambio de mercaderia confirmado y persistido (CU 6.2 pasos 10 a 13)."""

    venta_nueva: DatosVenta
    venta_origen_id: UUID | None
    prenda_devuelta: DatosPrendaDevuelta
    saldo_a_favor_aplicado: Decimal
    diferencia_abonada: Decimal
    nota_credito: DatosComprobanteVenta | None = None
    advertencia_impresion: str | None = None


@dataclass(frozen=True)
class DatosAnulacionVenta:
    """Resultado inmutable de la anulacion de una venta (CU 6.10 pasos 4 a 6)."""

    venta: DatosVenta
    jornada_anulacion_id: UUID
    nota_credito: DatosComprobanteVenta | None
    items_stock_repuesto: tuple[tuple[str, int], ...]
    advertencia_impresion: str | None = None
