"""Paquete de configuracion general y registro de eventos."""

from configuracion.ajustes import (
    ENTORNO_ARCA_HOMOLOGACION,
    URL_WSAA_HOMOLOGACION,
    URL_WSFEV1_HOMOLOGACION,
    ZONA_HORARIA,
    Configuracion,
    ModoBaseDatos,
    cargar_configuracion,
)
from configuracion.registro import configurar_registro

__all__ = [
    "ENTORNO_ARCA_HOMOLOGACION",
    "URL_WSAA_HOMOLOGACION",
    "URL_WSFEV1_HOMOLOGACION",
    "ZONA_HORARIA",
    "Configuracion",
    "ModoBaseDatos",
    "cargar_configuracion",
    "configurar_registro",
]
