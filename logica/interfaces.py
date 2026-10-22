"""Interfaces expuestas por la Logica de negocio hacia la Interfaz de usuario."""

from logica.caja.protocolo import GestionCaja
from logica.catalogo.protocolo import GestionCatalogo
from logica.informes.protocolo import ConsultaInformes
from logica.stock.protocolo import GestionStock
from logica.usuarios.protocolo import GestionUsuarios
from logica.ventas.protocolo import GestionVentas, Impresion

__all__ = [
    "ConsultaInformes",
    "GestionCaja",
    "GestionCatalogo",
    "GestionStock",
    "GestionUsuarios",
    "GestionVentas",
    "Impresion",
]
