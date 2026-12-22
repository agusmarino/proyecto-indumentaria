"""Paquete de configuracion general y registro de eventos."""

from configuracion.ajustes import (
    ENTORNO_ARCA_HOMOLOGACION,
    ENTORNO_ARCA_PRODUCCION,
    NOMBRE_CARPETA_DATOS,
    URL_WSAA_HOMOLOGACION,
    URL_WSAA_PRODUCCION,
    URL_WSFEV1_HOMOLOGACION,
    URL_WSFEV1_PRODUCCION,
    VERSION_APLICACION,
    ZONA_HORARIA,
    Configuracion,
    ModoBaseDatos,
    ModoImpresion,
    cargar_configuracion,
    copiar_certificado_a_directorio_datos,
    guardar_valores_env,
    obtener_directorio_datos_aplicacion,
    resolver_ruta_env_por_defecto,
)
from configuracion.registro import configurar_registro

__all__ = [
    "ENTORNO_ARCA_HOMOLOGACION",
    "ENTORNO_ARCA_PRODUCCION",
    "NOMBRE_CARPETA_DATOS",
    "URL_WSAA_HOMOLOGACION",
    "URL_WSAA_PRODUCCION",
    "URL_WSFEV1_HOMOLOGACION",
    "URL_WSFEV1_PRODUCCION",
    "VERSION_APLICACION",
    "ZONA_HORARIA",
    "Configuracion",
    "ModoBaseDatos",
    "ModoImpresion",
    "cargar_configuracion",
    "configurar_registro",
    "copiar_certificado_a_directorio_datos",
    "guardar_valores_env",
    "obtener_directorio_datos_aplicacion",
    "resolver_ruta_env_por_defecto",
]
