"""Protocolos de la parte Informes de la Logica de negocio (Tabla 2.3)."""

from typing import Protocol, runtime_checkable


@runtime_checkable
class ConsultaInformes(Protocol):
    """Interfaz provista por Informes y requerida por Interfaz de usuario."""
