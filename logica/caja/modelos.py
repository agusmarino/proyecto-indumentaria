"""Modelos de dominio, medios de pago y DTOs de la parte Caja (CU 6.3 y 6.4)."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from logica.caja.errores import ErrorDatosCajaInvalidos


class MedioPago(StrEnum):
    """Medios de pago admitidos por el comercio en caja y arqueo (Secciones 3 y 6.14)."""

    EFECTIVO = "efectivo"
    DEBITO = "debito"
    CREDITO_1_PAGO = "credito_1_pago"
    CREDITO_CUOTAS = "credito_cuotas"
    QR = "qr"
    TRANSFERENCIA = "transferencia"

    @classmethod
    def desde_valor(cls, valor: "MedioPago | str") -> "MedioPago":
        """Convierte una cadena o MedioPago en una instancia valida de MedioPago."""
        if isinstance(valor, cls):
            return valor
        if isinstance(valor, str):
            limpio = valor.strip().lower()
            for miembro in cls:
                if miembro.value == limpio:
                    return miembro
        raise ErrorDatosCajaInvalidos(
            f"Medio de pago invalido: '{valor}'. Valores permitidos: "
            + ", ".join(f"'{m.value}'" for m in cls)
            + "."
        )


MEDIOS_PAGO_ARQUEO_BASE: tuple[MedioPago, ...] = (
    MedioPago.EFECTIVO,
    MedioPago.DEBITO,
    MedioPago.CREDITO_1_PAGO,
    MedioPago.QR,
    MedioPago.TRANSFERENCIA,
)


@dataclass(frozen=True)
class DatosArqueoMedioPago:
    """Resultado del arqueo para un medio de pago especifico al cerrar la caja (CU 6.4)."""

    id: UUID | None
    medio_pago: MedioPago
    monto_esperado: Decimal
    monto_contado: Decimal
    diferencia: Decimal


@dataclass(frozen=True)
class ResumenArqueoCaja:
    """Resumen previo o definitivo del arqueo de una jornada de caja por medio de pago (CU 6.4 pasos 2 a 4)."""

    jornada_id: UUID
    arqueos: tuple[DatosArqueoMedioPago, ...]
    tiene_diferencias: bool
    total_esperado: Decimal
    total_contado: Decimal
    diferencia_total: Decimal


@dataclass(frozen=True)
class DatosJornadaCaja:
    """Representacion inmutable de una jornada de caja entre apertura y cierre (CU 6.3 y 6.4)."""

    id: UUID
    fecha_apertura: datetime
    fecha_cierre: datetime | None
    monto_inicial_efectivo: Decimal
    usuario_apertura_id: UUID
    usuario_cierre_id: UUID | None
    abierta: bool
    arqueos: tuple[DatosArqueoMedioPago, ...] = ()

    @property
    def tiene_diferencias(self) -> bool:
        """Indica si alguno de los medios de pago arqueados registra diferencia distinta de cero."""
        return any(a.diferencia != Decimal("0.00") for a in self.arqueos)
