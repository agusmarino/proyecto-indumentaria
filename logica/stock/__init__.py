"""Parte Stock de la Logica de negocio (CU 6.8 y 6.9)."""

from logica.stock.errores import (
    ErrorBoletaDuplicada,
    ErrorDatosStockInvalidos,
    ErrorProductoInexistenteEnRecepcion,
    ErrorProductoStockNoEncontrado,
    ErrorStock,
    ErrorStockInsuficiente,
)
from logica.stock.modelos import (
    DatosAjusteStock,
    DatosAltaProductoRecepcion,
    DatosRecepcion,
    EstadoProductoRecepcion,
    ItemCargaInicial,
    ItemRecepcionEntrada,
    ItemRecepcionRegistrado,
)
from logica.stock.protocolo import AltaProductoCatalogo, GestionStock
from logica.stock.servicio import ServicioStock

__all__ = [
    "AltaProductoCatalogo",
    "DatosAjusteStock",
    "DatosAltaProductoRecepcion",
    "DatosRecepcion",
    "ErrorBoletaDuplicada",
    "ErrorDatosStockInvalidos",
    "ErrorProductoInexistenteEnRecepcion",
    "ErrorProductoStockNoEncontrado",
    "ErrorStock",
    "ErrorStockInsuficiente",
    "EstadoProductoRecepcion",
    "GestionStock",
    "ItemCargaInicial",
    "ItemRecepcionEntrada",
    "ItemRecepcionRegistrado",
    "ServicioStock",
]
