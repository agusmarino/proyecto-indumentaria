"""Protocolos del componente de Integracion con ARCA (Tabla 2.3)."""

from typing import Protocol, runtime_checkable


@runtime_checkable
class EmisionComprobantes(Protocol):
    """Interfaz provista por Integracion con ARCA y requerida por Ventas."""


@runtime_checkable
class ServiciosWebARCA(Protocol):
    """Interfaz provista por el sistema externo ARCA y requerida por Integracion con ARCA."""
