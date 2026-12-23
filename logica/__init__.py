"""Componente de Logica de negocio y sus seis partes."""

from pathlib import Path

from acceso_datos import crear_respaldo_base_datos as _crear_respaldo_bd
from logica.datos_negocio import (
    DatosNegocioConfiguracion,
    aplicar_datos_negocio_en_configuracion,
    cargar_o_inicializar_datos_negocio,
    datos_negocio_desde_configuracion,
    guardar_datos_negocio,
    obtener_datos_negocio,
)
from logica.interfaces import (
    ConsultaInformes,
    GestionCaja,
    GestionCatalogo,
    GestionStock,
    GestionUsuarios,
    GestionVentas,
    Impresion,
)


def crear_respaldo_base_datos(
    url_bd: str,
    *,
    directorio_destino: Path | None = None,
    retener_ultimos: int = 14,
) -> Path:
    """Fachada de Logica de negocio para generar respaldos de PostgreSQL local."""
    return _crear_respaldo_bd(
        url_bd,
        directorio_destino=directorio_destino,
        retener_ultimos=retener_ultimos,
    )


__all__ = [
    "ConsultaInformes",
    "DatosNegocioConfiguracion",
    "GestionCaja",
    "GestionCatalogo",
    "GestionStock",
    "GestionUsuarios",
    "GestionVentas",
    "Impresion",
    "aplicar_datos_negocio_en_configuracion",
    "cargar_o_inicializar_datos_negocio",
    "crear_respaldo_base_datos",
    "datos_negocio_desde_configuracion",
    "guardar_datos_negocio",
    "obtener_datos_negocio",
]
