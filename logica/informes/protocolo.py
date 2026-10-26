"""Protocolos de la parte Informes de la Logica de negocio (Tabla 2.3 y CU 6.12)."""

from datetime import date
from typing import Protocol, runtime_checkable
from uuid import UUID

from logica.informes.modelos import (
    InformeVentas,
    MedioPagoInforme,
    TipoMovimientoInforme,
    TipoPeriodoInforme,
)


@runtime_checkable
class ConsultaInformes(Protocol):
    """Interfaz provista por Informes y requerida por Interfaz de usuario (CU 6.12)."""

    def consultar_informe_jornada(
        self,
        jornada_id: UUID,
        *,
        actor_id: UUID,
        medio_pago: MedioPagoInforme | str | None = None,
        tipo_movimiento: TipoMovimientoInforme | str | None = None,
    ) -> InformeVentas:
        """Genera el informe de ventas para una jornada de caja especifica (CU 6.12)."""
        ...

    def consultar_informe_semanal(
        self,
        fecha_referencia: date,
        *,
        actor_id: UUID,
        medio_pago: MedioPagoInforme | str | None = None,
        tipo_movimiento: TipoMovimientoInforme | str | None = None,
    ) -> InformeVentas:
        """Genera el informe de ventas para la semana (lunes a domingo) que contiene la fecha indicada (CU 6.12)."""
        ...

    def consultar_informe_mensual(
        self,
        anio: int,
        mes: int,
        *,
        actor_id: UUID,
        medio_pago: MedioPagoInforme | str | None = None,
        tipo_movimiento: TipoMovimientoInforme | str | None = None,
    ) -> InformeVentas:
        """Genera el informe de ventas para el mes calendario indicado (CU 6.12)."""
        ...

    def consultar_informe(
        self,
        tipo_periodo: TipoPeriodoInforme | str,
        *,
        actor_id: UUID,
        jornada_id: UUID | None = None,
        fecha_referencia: date | None = None,
        anio: int | None = None,
        mes: int | None = None,
        medio_pago: MedioPagoInforme | str | None = None,
        tipo_movimiento: TipoMovimientoInforme | str | None = None,
    ) -> InformeVentas:
        """Punto de entrada unificado para consultar informes por jornada, semana o mes (CU 6.12 pasos 1 a 3)."""
        ...
