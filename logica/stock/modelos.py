"""Modelos de dominio y DTOs de la parte Stock (CU 6.8 y 6.9)."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID


@dataclass(frozen=True)
class DatosAltaProductoRecepcion:
    """Datos adicionales requeridos para dar de alta en el momento un codigo inexistente en la boleta (CU 6.8 Extension 4a)."""

    nombre: str
    categoria: str
    talle: str
    precio_venta: Decimal
    precio_compra: Decimal = Decimal("0.00")


@dataclass(frozen=True)
class ItemRecepcionEntrada:
    """Renglon de entrada para registrar la recepcion de mercaderia (CU 6.8 paso 3)."""

    codigo_producto: str
    cantidad: int
    datos_alta: DatosAltaProductoRecepcion | None = None


@dataclass(frozen=True)
class ItemRecepcionRegistrado:
    """Renglon persistido dentro de una recepcion de mercaderia (CU 6.8 paso 6)."""

    id: UUID
    codigo_producto: str
    cantidad: int
    stock_resultante: int
    producto_creado: bool
    producto_reactivado: bool


@dataclass(frozen=True)
class DatosRecepcion:
    """Representacion inmutable de una recepcion de mercaderia registrada (CU 6.8)."""

    id: UUID
    proveedor: str
    numero_boleta: str
    fecha_boleta: date
    usuario_id: UUID
    creado_en: datetime
    items: tuple[ItemRecepcionRegistrado, ...]


@dataclass(frozen=True)
class EstadoProductoRecepcion:
    """Resultado de identificar un codigo de producto durante la carga de una recepcion (CU 6.8 paso 4 y Extension 4a)."""

    codigo: str
    existe: bool
    activo: bool
    nombre: str | None = None
    categoria: str | None = None
    talle: str | None = None
    precio_venta: Decimal | None = None
    stock_actual: int | None = None


@dataclass(frozen=True)
class ItemCargaInicial:
    """Entrada individual para la variante de carga inicial de stock (CU 6.9 Extension 3a)."""

    codigo_producto: str
    cantidad: int
    motivo: str = "Carga inicial"


@dataclass(frozen=True)
class DatosAjusteStock:
    """Representacion inmutable de un ajuste de stock registrado (CU 6.9)."""

    id: UUID
    codigo_producto: str
    cantidad_anterior: int
    cantidad_nueva: int
    motivo: str
    es_carga_inicial: bool
    usuario_id: UUID
    creado_en: datetime
    producto_reactivado: bool
