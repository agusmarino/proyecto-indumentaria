"""Modelos de dominio y DTOs de la parte Catalogo (CU 6.5, 6.6 y 6.7)."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from importacion import ErrorFilaImportacion


@dataclass(frozen=True)
class DatosProductoCatalogo:
    """Representacion inmutable de un producto del catalogo junto con su stock actual.

    Cuando la consulta es realizada por un Vendedor, ``precio_compra`` es ``None``.
    """

    codigo: str
    nombre: str
    categoria: str
    talle: str
    precio_compra: Decimal | None
    precio_venta: Decimal
    stock: int
    activo: bool
    actualizado_en: datetime


@dataclass(frozen=True)
class PaginaProductosCatalogo:
    """Resultado paginado de una consulta del catalogo ejecutada en SQL (LIMIT/OFFSET)."""

    items: tuple[DatosProductoCatalogo, ...]
    total: int
    pagina: int
    tamano_pagina: int


@dataclass(frozen=True)
class ResumenImportacion:
    """Resumen devuelto al Administrador tras importar una coleccion (CU 6.6 paso 4)."""

    creados: int
    actualizados: int
    con_error: int
    errores: tuple[ErrorFilaImportacion, ...]
