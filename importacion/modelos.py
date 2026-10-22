"""Modelos de datos devueltos por el componente Importacion de archivos (CU 6.6)."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class RegistroProductoImportado:
    """Registro individual de producto extraido de un archivo de coleccion."""

    numero_fila: int
    codigo: str
    nombre: str
    categoria: str
    talle: str
    precio_compra: Decimal
    precio_venta: Decimal
    codigo_base: str | None = None
    variante: str | None = None


@dataclass(frozen=True)
class ErrorFilaImportacion:
    """Detalle de una fila invalida detectada durante el analisis de un archivo (Extension 3a)."""

    numero_fila: int
    codigo_crudo: str
    motivo: str


@dataclass(frozen=True)
class ResultadoAnalisisArchivo:
    """Resultado consolidado del analisis de un archivo de coleccion."""

    registros: tuple[RegistroProductoImportado, ...]
    errores: tuple[ErrorFilaImportacion, ...]
