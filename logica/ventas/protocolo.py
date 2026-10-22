"""Protocolos de la parte Ventas de la Logica de negocio (Tabla 2.3 y CU 6.1, 6.14)."""

from collections.abc import Sequence
from decimal import Decimal
from typing import Protocol, runtime_checkable
from uuid import UUID

from logica.caja.modelos import MedioPago
from logica.stock.modelos import DatosAjusteStock
from logica.ventas.modelos import (
    DatosComprobanteVenta,
    DatosPagoVenta,
    DatosVenta,
    DatosVentaEnCurso,
    ItemVentaEntrada,
    TipoComprobanteVenta,
)


@runtime_checkable
class Impresion(Protocol):
    """Interfaz requerida por Ventas para el sistema de impresion y la impresora termica."""

    def imprimir_comprobante(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> None:
        """Emite o imprime el comprobante de la venta para entregarlo al cliente (CU 6.1 paso 9)."""
        ...


@runtime_checkable
class GestionVentas(Protocol):
    """Interfaz provista por Ventas y requerida por Interfaz de usuario (CU 6.1 y 6.14)."""

    def iniciar_venta(
        self,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Inicia una nueva venta verificando caja abierta y permisos del actor (CU 6.1 paso 1)."""
        ...

    def obtener_venta_en_curso(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Devuelve el estado actual de una venta en curso."""
        ...

    def agregar_producto_a_venta(
        self,
        venta_id: UUID,
        codigo_producto: str,
        cantidad: int = 1,
        *,
        actor_id: UUID,
        precio_unitario: Decimal | None = None,
        porcentaje_descuento: Decimal | None = None,
        monto_descuento_unitario: Decimal | None = None,
    ) -> DatosVentaEnCurso:
        """Agrega un producto por codigo, verifica stock y recalcula el total (CU 6.1 pasos 2 y 3)."""
        ...

    def aplicar_descuento_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        porcentaje_descuento: Decimal | None = None,
        monto_descuento: Decimal | None = None,
    ) -> DatosVentaEnCurso:
        """Aplica o actualiza un descuento global sobre la venta en curso sin alterar el catalogo."""
        ...

    def seleccionar_comprobante_venta(
        self,
        venta_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Elige el tipo de comprobante para la venta en curso (CU 6.1 paso 4 y Extension 4a)."""
        ...

    def registrar_pago_en_venta(
        self,
        venta_id: UUID,
        medio_pago: MedioPago | str,
        importe: Decimal,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Registra un medio de pago y su importe en la venta en curso (CU 6.1 paso 5 y Subfuncion 6.14)."""
        ...

    def reemplazar_pagos_en_venta(
        self,
        venta_id: UUID,
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]],
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Reemplaza los pagos de la venta en curso (permite ajustar pagos tras la Extension 6a)."""
        ...

    def confirmar_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]] | None = None,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
    ) -> DatosVenta:
        """Verifica pagos, registra la venta, descuenta stock y emite el comprobante (CU 6.1 pasos 6 a 9)."""
        ...

    def cancelar_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
    ) -> None:
        """Cancela una venta en curso sin registrar nada ni descontar stock (CU 6.1 Extension 2c)."""
        ...

    def ajustar_stock_desde_venta(
        self,
        codigo_producto: str,
        cantidad_nueva: int,
        motivo: str = "Ajuste desde venta por stock 0",
        *,
        actor_id: UUID,
    ) -> DatosAjusteStock:
        """Permite al Administrador ajustar el stock de un producto bloqueado en la venta (CU 6.1 Extension 2b)."""
        ...

    def realizar_venta(
        self,
        items: Sequence[ItemVentaEntrada | tuple[str, int]],
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]],
        *,
        actor_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str = TipoComprobanteVenta.TICKET_NO_FISCAL,
        porcentaje_descuento_global: Decimal | None = None,
        monto_descuento_global: Decimal | None = None,
    ) -> DatosVenta:
        """Ejecuta el flujo completo de una venta en una sola operacion (CU 6.1)."""
        ...
