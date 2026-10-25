"""Modelos de dominio y DTOs del componente de Integracion con ARCA (Subfuncion 6.14)."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from configuracion import ZONA_HORARIA
from integracion_arca.errores import ErrorDatosComprobanteARCA

CODIGO_FACTURA_B_ARCA = 6
CODIGO_NOTA_CREDITO_B_ARCA = 8
CODIGO_CONCEPTO_PRODUCTOS_ARCA = 1
CODIGO_ALICUOTA_IVA_21_ARCA = 5
TASA_IVA_21 = Decimal("0.21")
DIVISOR_IVA_21 = Decimal("1.21")

DOC_TIPO_CONSUMIDOR_FINAL = 99
DOC_TIPO_DNI = 96
DOC_TIPO_CUIL = 86
DOC_TIPO_CUIT = 80
TIPOS_DOCUMENTO_PERMITIDOS_ARCA: tuple[int, ...] = (
    DOC_TIPO_CONSUMIDOR_FINAL,
    DOC_TIPO_DNI,
    DOC_TIPO_CUIL,
    DOC_TIPO_CUIT,
)

CONDICION_IVA_CONSUMIDOR_FINAL_ID = 5
MONEDA_PESOS_ARCA = "PES"
COTIZACION_PESOS_ARCA = Decimal("1.00")


class TipoComprobanteFiscal(StrEnum):
    """Tipos de comprobantes fiscales tipo B emitidos ante ARCA (Subfuncion 6.14)."""

    FACTURA_B = "factura_b"
    NOTA_CREDITO_B = "nota_credito_b"

    @property
    def codigo_arca(self) -> int:
        """Devuelve el codigo numerico de tipo de comprobante exigido por WSFEv1 de ARCA."""
        if self == TipoComprobanteFiscal.FACTURA_B:
            return CODIGO_FACTURA_B_ARCA
        return CODIGO_NOTA_CREDITO_B_ARCA

    @classmethod
    def desde_valor(
        cls, valor: "TipoComprobanteFiscal | str"
    ) -> "TipoComprobanteFiscal":
        """Convierte una cadena o instancia en un TipoComprobanteFiscal valido."""
        if isinstance(valor, cls):
            return valor
        if isinstance(valor, str):
            limpio = valor.strip().lower()
            for miembro in cls:
                if miembro.value == limpio:
                    return miembro
        raise ErrorDatosComprobanteARCA(
            f"Tipo de comprobante fiscal invalido: '{valor}'. Valores permitidos: "
            + ", ".join(f"'{m.value}'" for m in cls)
            + "."
        )

    @classmethod
    def desde_codigo_arca(cls, codigo: int) -> "TipoComprobanteFiscal":
        """Convierte el codigo numerico de ARCA (6 u 8) en TipoComprobanteFiscal."""
        if codigo == CODIGO_FACTURA_B_ARCA:
            return cls.FACTURA_B
        if codigo == CODIGO_NOTA_CREDITO_B_ARCA:
            return cls.NOTA_CREDITO_B
        raise ErrorDatosComprobanteARCA(
            f"Codigo de tipo de comprobante de ARCA no soportado: {codigo}."
        )


@dataclass(frozen=True)
class CredencialesWSAA:
    """Ticket de Acceso (TA) obtenido del servicio de autenticacion WSAA de ARCA."""

    token: str
    sign: str
    generado_en: datetime
    expira_en: datetime

    def esta_vigente(
        self,
        momento: datetime | None = None,
        margen_segundos: int = 120,
    ) -> bool:
        """Verifica si el Ticket de Acceso sigue vigente considerando un margen de seguridad."""
        referencia = (
            momento if momento is not None else datetime.now(tz=ZONA_HORARIA)
        )
        limite = self.expira_en - timedelta(seconds=margen_segundos)
        return bool(self.token.strip() and self.sign.strip() and referencia < limite)


@dataclass(frozen=True)
class ComprobanteAsociadoARCA:
    """Referencia al comprobante fiscal original requerido al emitir una Nota de Credito B."""

    punto_venta: int
    numero_comprobante: int
    tipo_comprobante: TipoComprobanteFiscal = TipoComprobanteFiscal.FACTURA_B
    cuit_emisor: str | None = None
    fecha_comprobante: date | None = None


@dataclass(frozen=True)
class SolicitudComprobanteARCA:
    """Datos de entrada para emitir una Factura B o Nota de Credito B ante ARCA (Subfuncion 6.14)."""

    tipo_comprobante: TipoComprobanteFiscal
    importe_total: Decimal
    punto_venta: int | None = None
    fecha_comprobante: date | None = None
    doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL
    doc_nro: int = 0
    condicion_iva_receptor_id: int = CONDICION_IVA_CONSUMIDOR_FINAL_ID
    comprobante_asociado: ComprobanteAsociadoARCA | None = None


@dataclass(frozen=True)
class ComprobanteEmitidoARCA:
    """Comprobante fiscal autorizado por ARCA con su CAE y numero asignados (Subfuncion 6.14)."""

    tipo_comprobante: TipoComprobanteFiscal
    punto_venta: int
    numero_comprobante: int
    cae: str
    vencimiento_cae: date
    importe_total: Decimal
    importe_neto: Decimal
    importe_iva: Decimal
    emitido_en: datetime
    doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL
    doc_nro: int = 0
    comprobante_asociado: ComprobanteAsociadoARCA | None = None
    observaciones: tuple[str, ...] = ()
