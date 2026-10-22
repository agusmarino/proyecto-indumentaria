"""Paquete de configuracion general y registro de eventos."""

from configuracion.ajustes import (
    ZONA_HORARIA,
    Configuracion,
    ModoBaseDatos,
    cargar_configuracion,
)
from configuracion.registro import configurar_registro

__all__ = [
    "ZONA_HORARIA",
    "Configuracion",
    "ModoBaseDatos",
    "cargar_configuracion",
    "configurar_registro",
]
