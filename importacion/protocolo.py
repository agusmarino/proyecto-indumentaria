"""Protocolos del componente de Importacion de archivos (Tabla 2.3 y CU 6.6)."""

from pathlib import Path
from typing import Protocol, runtime_checkable

from importacion.modelos import ResultadoAnalisisArchivo


@runtime_checkable
class AnalisisArchivos(Protocol):
    """Interfaz provista por Importacion de archivos y requerida por Catalogo."""

    def analizar_archivo(
        self,
        ruta_archivo: Path | str,
        *,
        categoria_por_defecto: str | None = None,
    ) -> ResultadoAnalisisArchivo:
        """Lee y analiza un archivo de coleccion (ancho fijo o CSV) y devuelve sus registros."""
        ...

