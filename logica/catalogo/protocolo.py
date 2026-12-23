"""Protocolos de la parte Catalogo de la Logica de negocio (Tabla 2.3 y CU 6.5, 6.6, 6.7)."""

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Protocol, runtime_checkable
from uuid import UUID

from logica.catalogo.modelos import (
    DatosProductoCatalogo,
    PaginaProductosCatalogo,
    ResumenImportacion,
)


@runtime_checkable
class GestionCatalogo(Protocol):
    """Interfaz provista por Catalogo y requerida por Interfaz de usuario y Ventas."""

    def consultar_productos(
        self,
        criterio: str = "",
        *,
        actor_id: UUID,
        incluir_desactivados: bool = False,
    ) -> list[DatosProductoCatalogo]:
        """Consulta productos por codigo, nombre o categoria (CU 6.5)."""
        ...

    def consultar_productos_paginado(
        self,
        criterio: str = "",
        *,
        actor_id: UUID,
        incluir_desactivados: bool = False,
        pagina: int = 1,
        tamano_pagina: int = 20,
    ) -> PaginaProductosCatalogo:
        """Consulta una pagina de productos en SQL (COUNT + LIMIT/OFFSET) (CU 6.5)."""
        ...

    def obtener_producto(
        self,
        codigo: str,
        *,
        actor_id: UUID,
    ) -> DatosProductoCatalogo:
        """Obtiene el detalle de un producto por su codigo (CU 6.5)."""
        ...

    def crear_producto(
        self,
        codigo: str,
        nombre: str,
        categoria: str,
        talle: str,
        precio_compra: Decimal,
        precio_venta: Decimal,
        *,
        actor_id: UUID,
    ) -> DatosProductoCatalogo:
        """Da de alta manualmente un producto con stock inicial cero (CU 6.7 Variante A)."""
        ...

    def modificar_producto(
        self,
        codigo: str,
        *,
        actor_id: UUID,
        nombre: str | None = None,
        categoria: str | None = None,
        talle: str | None = None,
        precio_compra: Decimal | None = None,
        precio_venta: Decimal | None = None,
    ) -> DatosProductoCatalogo:
        """Modifica los datos y/o precios de un producto existente (CU 6.7 Variante B)."""
        ...

    def desactivar_producto(
        self,
        codigo: str,
        *,
        actor_id: UUID,
    ) -> DatosProductoCatalogo:
        """Desactiva un producto, pone su stock en cero y conserva su historial (CU 6.7 Variante C)."""
        ...

    def reactivar_producto(
        self,
        codigo: str,
        *,
        actor_id: UUID,
    ) -> DatosProductoCatalogo:
        """Reactiva manualmente un producto desactivado manteniendo su stock en cero."""
        ...

    def importar_coleccion(
        self,
        ruta_archivo: Path | str,
        *,
        actor_id: UUID,
        categoria_por_defecto: str | None = None,
        callback_progreso: Callable[[int, int], None] | None = None,
    ) -> ResumenImportacion:
        """Orquesta la importacion de una coleccion de proveedor (CU 6.6)."""
        ...

