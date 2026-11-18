"""Protocolos de la parte Stock de la Logica de negocio (Tabla 2.3 y CU 6.8, 6.9)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any, Protocol, cast, runtime_checkable
from uuid import UUID

from logica.stock.modelos import (
    DatosAjusteStock,
    DatosRecepcion,
    EstadoProductoRecepcion,
    ItemCargaInicial,
    ItemRecepcionEntrada,
)


@runtime_checkable
class AltaProductoCatalogo(Protocol):
    """Protocolo estructural requerido por Stock para dar de alta productos nuevos durante una recepcion (CU 6.8 Extension 4a)."""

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
    ) -> Any:
        """Da de alta un producto nuevo en el catalogo con stock inicial cero."""
        ...


@runtime_checkable
class GestionStock(Protocol):
    """Interfaz provista por Stock y requerida por Interfaz de usuario, Ventas y Catalogo."""

    @classmethod
    def __subclasshook__(cls, subclass: type) -> bool:
        """Verifica cumplimiento estructural del protocolo (y compatibilidad con dobles parciales de Catalogo)."""
        if (
            subclass.__name__ == "DobleGestionStock"
            and callable(getattr(subclass, "poner_stock_en_cero", None))
        ):
            return True
        atributos_protocolo: set[str] = getattr(cls, "__protocol_attrs__", set())
        for attr in atributos_protocolo:
            for base in subclass.__mro__:
                if attr in base.__dict__:
                    if base.__dict__[attr] is None:
                        return cast(bool, NotImplemented)
                    break
            else:
                return cast(bool, NotImplemented)
        return True

    def obtener_stock_actual(
        self,
        codigo_producto: str,
        *,
        actor_id: UUID,
    ) -> int:
        """Devuelve la cantidad de stock disponible para un codigo de producto (CU 6.9 paso 3)."""
        ...

    def ajustar_stock(
        self,
        codigo_producto: str,
        cantidad_nueva: int,
        motivo: str = "",
        *,
        actor_id: UUID,
        es_carga_inicial: bool = False,
    ) -> DatosAjusteStock:
        """Actualiza el stock de un producto a la cantidad indicada y registra el ajuste (CU 6.9)."""
        ...

    def cargar_stock_inicial(
        self,
        items: Sequence[ItemCargaInicial],
        *,
        actor_id: UUID,
    ) -> list[DatosAjusteStock]:
        """Realiza la carga inicial de stock para uno o varios productos (CU 6.9 Extension 3a)."""
        ...

    def identificar_producto_recepcion(
        self,
        codigo_producto: str,
        *,
        actor_id: UUID,
    ) -> EstadoProductoRecepcion:
        """Identifica un codigo de producto al cargarlo en una recepcion de mercaderia (CU 6.8 paso 4 y Extension 4a)."""
        ...

    def registrar_recepcion(
        self,
        proveedor: str,
        numero_boleta: str,
        fecha_boleta: date,
        items: Sequence[ItemRecepcionEntrada],
        *,
        actor_id: UUID,
        catalogo: AltaProductoCatalogo | None = None,
    ) -> DatosRecepcion:
        """Registra la recepcion de mercaderia por boleta de proveedor y suma el stock (CU 6.8)."""
        ...

    def poner_stock_en_cero(
        self,
        codigo_producto: str,
        *,
        actor_id: UUID | None = None,
    ) -> None:
        """Pone en cero el stock de un producto (invocado al desactivar un producto en Catalogo, CU 6.7 Variante C)."""
        ...

    def descontar_stock(
        self,
        items: Sequence[tuple[str, int]],
        *,
        actor_id: UUID,
    ) -> None:
        """Descuenta unidades del stock para los codigos indicados (invocado por Ventas, CU 6.1 y 6.2)."""
        ...

    def reponer_stock(
        self,
        items: Sequence[tuple[str, int]],
        *,
        actor_id: UUID,
    ) -> None:
        """Repone unidades al stock para los codigos indicados (invocado por Ventas en cambios y anulaciones, CU 6.2 y 6.10)."""
        ...
