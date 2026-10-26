"""Modelos de dominio, tipos de periodo, tipos de movimiento y DTOs de Informes (CU 6.12)."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from logica.informes.errores import ErrorDatosInformeInvalidos


class TipoPeriodoInforme(StrEnum):
    """Tipos de periodo disponibles al consultar un informe de ventas (CU 6.12 paso 1)."""

    JORNADA = "jornada"
    SEMANAL = "semanal"
    MENSUAL = "mensual"

    @classmethod
    def desde_valor(
        cls, valor: "TipoPeriodoInforme | str"
    ) -> "TipoPeriodoInforme":
        """Convierte una cadena o TipoPeriodoInforme en una instancia valida."""
        if isinstance(valor, cls):
            return valor
        if isinstance(valor, str):
            limpio = valor.strip().lower()
            for miembro in cls:
                if miembro.value == limpio:
                    return miembro
        raise ErrorDatosInformeInvalidos(
            f"Tipo de periodo de informe invalido: '{valor}'. Valores permitidos: "
            + ", ".join(f"'{m.value}'" for m in cls)
            + "."
        )


class TipoMovimientoInforme(StrEnum):
    """Tipos de movimiento mostrados en el informe de ventas (CU 6.12 garantias de exito)."""

    VENTA = "venta"
    CAMBIO = "cambio"
    NOTA_CREDITO = "nota_credito"
    ANULACION = "anulacion"

    @classmethod
    def desde_valor(
        cls, valor: "TipoMovimientoInforme | str"
    ) -> "TipoMovimientoInforme":
        """Convierte una cadena o TipoMovimientoInforme en una instancia valida."""
        if isinstance(valor, cls):
            return valor
        if isinstance(valor, str):
            limpio = valor.strip().lower()
            for miembro in cls:
                if miembro.value == limpio:
                    return miembro
        raise ErrorDatosInformeInvalidos(
            f"Tipo de movimiento de informe invalido: '{valor}'. Valores permitidos: "
            + ", ".join(f"'{m.value}'" for m in cls)
            + "."
        )


class MedioPagoInforme(StrEnum):
    """Medios de pago admitidos en los movimientos y totales del informe de ventas (CU 6.12)."""

    EFECTIVO = "efectivo"
    DEBITO = "debito"
    CREDITO_1_PAGO = "credito_1_pago"
    CREDITO_CUOTAS = "credito_cuotas"
    QR = "qr"
    TRANSFERENCIA = "transferencia"

    @classmethod
    def desde_valor(
        cls, valor: "MedioPagoInforme | str"
    ) -> "MedioPagoInforme":
        """Convierte una cadena o StrEnum de medio de pago en una instancia valida."""
        if isinstance(valor, cls):
            return valor
        if isinstance(valor, str):
            limpio = valor.strip().lower()
            for miembro in cls:
                if miembro.value == limpio:
                    return miembro
        raise ErrorDatosInformeInvalidos(
            f"Medio de pago invalido para informe: '{valor}'. Valores permitidos: "
            + ", ".join(f"'{m.value}'" for m in cls)
            + "."
        )


@dataclass(frozen=True)
class DatosPagoMovimiento:
    """Detalle de un medio de pago e importe registrado en un movimiento del informe (CU 6.12)."""

    medio_pago: MedioPagoInforme
    importe: Decimal
    cuotas: int = 1
    recargo: Decimal = Decimal("0.00")


@dataclass(frozen=True)
class MovimientoInforme:
    """Movimiento individual del informe de ventas: venta, cambio, nota de credito o anulacion (CU 6.12)."""

    tipo: TipoMovimientoInforme
    fecha_hora: datetime
    total: Decimal
    medios_pago: tuple[DatosPagoMovimiento, ...]
    venta_id: UUID
    jornada_id: UUID
    comprobante_id: UUID | None = None
    tipo_comprobante: str | None = None
    numero_comprobante: int | None = None
    punto_venta: int | None = None
    cae: str | None = None
    saldo_a_favor_aplicado: Decimal = Decimal("0.00")
    diferencia_abonada: Decimal = Decimal("0.00")
    codigo_prenda_devuelta: str | None = None
    venta_origen_id: UUID | None = None


@dataclass(frozen=True)
class TotalMedioPagoInforme:
    """Total acumulado para un medio de pago especifico en el periodo consultado (CU 6.12 paso 3)."""

    medio_pago: MedioPagoInforme
    total: Decimal


@dataclass(frozen=True)
class InformeVentas:
    """Resultado inmutable de la consulta de un informe de ventas por jornada, semana o mes (CU 6.12)."""

    tipo_periodo: TipoPeriodoInforme
    movimientos: tuple[MovimientoInforme, ...]
    totales_por_medio_pago: tuple[TotalMedioPagoInforme, ...]
    total_general: Decimal
    total_saldo_a_favor_aplicado: Decimal
    total_notas_credito: Decimal
    sin_movimientos: bool
    es_parcial: bool
    jornada_id: UUID | None = None
    jornada_abierta: bool | None = None
    fecha_desde: date | None = None
    fecha_hasta: date | None = None
    anio: int | None = None
    mes: int | None = None
    filtro_medio_pago: MedioPagoInforme | None = None
    filtro_tipo_movimiento: TipoMovimientoInforme | None = None

    @property
    def totales_por_medio_dict(self) -> dict[MedioPagoInforme, Decimal]:
        """Devuelve un diccionario con los totales acumulados por medio de pago."""
        return {
            item.medio_pago: item.total for item in self.totales_por_medio_pago
        }
