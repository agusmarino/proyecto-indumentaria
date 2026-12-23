"""Parte Catalogo de la Logica de negocio (CU 6.5, 6.6 y 6.7)."""

from logica.catalogo.errores import (
    ErrorCatalogo,
    ErrorCodigoProductoDuplicado,
    ErrorDatosProductoInvalidos,
    ErrorProductoNoEncontrado,
)
from logica.catalogo.modelos import (
    DatosProductoCatalogo,
    PaginaProductosCatalogo,
    ResumenImportacion,
)
from logica.catalogo.protocolo import GestionCatalogo
from logica.catalogo.servicio import ServicioCatalogo

__all__ = [
    "DatosProductoCatalogo",
    "ErrorCatalogo",
    "ErrorCodigoProductoDuplicado",
    "ErrorDatosProductoInvalidos",
    "ErrorProductoNoEncontrado",
    "GestionCatalogo",
    "PaginaProductosCatalogo",
    "ResumenImportacion",
    "ServicioCatalogo",
]

