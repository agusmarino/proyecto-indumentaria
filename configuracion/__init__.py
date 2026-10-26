"""Paquete de configuracion general y registro de eventos."""

from configuracion.ajustes import (
    ENTORNO_ARCA_HOMOLOGACION,
    NOMBRE_CARPETA_DATOS,
    URL_WSAA_HOMOLOGACION,
    URL_WSFEV1_HOMOLOGACION,
    ZONA_HORARIA,
    Configuracion,
    ModoBaseDatos,
    cargar_configuracion,
    obtener_directorio_datos_aplicacion,
    resolver_ruta_env_por_defecto,
)
from configuracion.registro import configurar_registro

__all__ = [
    "ENTORNO_ARCA_HOMOLOGACION",
    "NOMBRE_CARPETA_DATOS",
    "URL_WSAA_HOMOLOGACION",
    "URL_WSFEV1_HOMOLOGACION",
    "ZONA_HORARIA",
    "Configuracion",
    "ModoBaseDatos",
    "cargar_configuracion",
    "configurar_registro",
    "obtener_directorio_datos_aplicacion",
    "resolver_ruta_env_por_defecto",
]
