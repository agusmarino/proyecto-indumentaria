"""Protocolos de la parte Caja de la Logica de negocio (Tabla 2.3 y CU 6.3, 6.4)."""

from collections.abc import Mapping
from decimal import Decimal
from typing import Protocol, runtime_checkable
from uuid import UUID

from logica.caja.modelos import DatosJornadaCaja, MedioPago, ResumenArqueoCaja


@runtime_checkable
class GestionCaja(Protocol):
    """Interfaz provista por Caja y requerida por Interfaz de usuario y Ventas."""

    @property
    def hay_operacion_en_curso(self) -> bool:
        """Indica si existe una venta o cambio en curso que bloquea el cierre de caja (CU 6.4 Extension 1a)."""
        ...

    def registrar_inicio_operacion(self) -> None:
        """Registra que se ha iniciado una venta o cambio en curso (CU 6.4 Extension 1a)."""
        ...

    def registrar_fin_operacion(self) -> None:
        """Registra que finalizo o se cancelo una venta o cambio en curso (CU 6.4 Extension 1a)."""
        ...

    def abrir_caja(
        self,
        *,
        actor_id: UUID,
        monto_inicial_efectivo: Decimal | None = None,
    ) -> DatosJornadaCaja:
        """Abre una nueva jornada de caja si no existe ninguna abierta (CU 6.3)."""
        ...

    def obtener_jornada_abierta(
        self,
        *,
        actor_id: UUID | None = None,
    ) -> DatosJornadaCaja | None:
        """Devuelve la jornada de caja abierta actualmente, o None si la caja esta cerrada."""
        ...

    def exigir_caja_abierta(
        self,
        *,
        actor_id: UUID | None = None,
    ) -> DatosJornadaCaja:
        """Devuelve la jornada de caja abierta o lanza ErrorCajaCerrada si no hay caja abierta."""
        ...

    def calcular_esperado_arqueo(
        self,
        *,
        actor_id: UUID,
    ) -> dict[MedioPago, Decimal]:
        """Calcula el total esperado de la jornada abierta por medio de pago (CU 6.4 paso 2)."""
        ...

    def previsualizar_arqueo(
        self,
        montos_contados: Mapping[MedioPago, Decimal] | Mapping[str, Decimal] | Mapping[MedioPago | str, Decimal],
        *,
        actor_id: UUID,
        operacion_en_curso: bool = False,
    ) -> ResumenArqueoCaja:
        """Calcula las diferencias entre lo esperado y lo contado sin cerrar la caja (CU 6.4 pasos 2 a 4)."""
        ...

    def cerrar_caja(
        self,
        montos_contados: Mapping[MedioPago, Decimal] | Mapping[str, Decimal] | Mapping[MedioPago | str, Decimal],
        *,
        actor_id: UUID,
        operacion_en_curso: bool = False,
    ) -> DatosJornadaCaja:
        """Confirma el cierre de la jornada actual y persiste el arqueo por medio de pago (CU 6.4 pasos 5 y 6)."""
        ...
