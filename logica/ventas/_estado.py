"""Estructuras internas de estado y constantes compartidas del subdominio Ventas."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from configuracion import ZONA_HORARIA
from integracion_arca import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    ComprobanteAsociadoARCA,
    ComprobanteEmitidoARCA,
    ErrorComprobanteRechazadoARCA,
    ServicioEmisionComprobantes,
    SimuladorServiciosWebARCA,
    SolicitudComprobanteARCA,
)
from logica.ventas.modelos import (
    DatosComprobanteVenta,
    DatosPagoVenta,
    DatosPrendaDevuelta,
    TipoComprobanteVenta,
)

CUANTIZACION_MONEDA = Decimal("0.01")
CERO = Decimal("0.00")
CIEN = Decimal("100.00")


def ahora_buenos_aires() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Buenos Aires."""
    return datetime.now(tz=ZONA_HORARIA)


def hoy_buenos_aires() -> date:
    """Devuelve la fecha actual en la zona horaria de Buenos Aires."""
    return ahora_buenos_aires().date()


@dataclass
class _RenglonEnCurso:
    """Estado mutable interno de un renglon dentro de una venta o cambio en curso."""

    codigo_producto: str
    nombre: str
    talle: str
    cantidad: int
    precio_lista: Decimal
    precio_unitario_base: Decimal


@dataclass
class _VentaEnCursoInterna:
    """Estado mutable interno de una venta en curso antes de confirmarse."""

    id: UUID
    jornada_id: UUID
    usuario_id: UUID
    renglones: list[_RenglonEnCurso] = field(default_factory=list)
    pagos: list[DatosPagoVenta] = field(default_factory=list)
    tipo_comprobante: TipoComprobanteVenta = TipoComprobanteVenta.TICKET_NO_FISCAL
    porcentaje_descuento_global: Decimal | None = None
    monto_descuento_global: Decimal | None = None
    doc_tipo_comprador: int = DOC_TIPO_CONSUMIDOR_FINAL
    doc_nro_comprador: int = 0


@dataclass
class _CambioEnCursoInterno:
    """Estado mutable interno de un cambio en curso antes de confirmarse (CU 6.2)."""

    id: UUID
    jornada_id: UUID
    usuario_id: UUID
    venta_origen_id: UUID | None = None
    prenda_devuelta: DatosPrendaDevuelta | None = None
    es_anterior_al_sistema: bool = False
    factura_origen: DatosComprobanteVenta | None = None
    nota_credito_arca: ComprobanteEmitidoARCA | None = None
    renglones_nuevos: list[_RenglonEnCurso] = field(default_factory=list)
    pagos: list[DatosPagoVenta] = field(default_factory=list)
    tipo_comprobante: TipoComprobanteVenta = TipoComprobanteVenta.TICKET_NO_FISCAL
    doc_tipo_comprador: int = DOC_TIPO_CONSUMIDOR_FINAL
    doc_nro_comprador: int = 0


class DobleEmisionComprobantes:
    """Doble de prueba para la interfaz requerida ``EmisionComprobantes`` (Subfuncion 6.14)."""

    def __init__(
        self,
        *,
        punto_venta_defecto: int = 1,
        monto_tope_sin_identificar: Decimal | None = None,
    ) -> None:
        self.simulador = SimuladorServiciosWebARCA()
        self._servicio = ServicioEmisionComprobantes(
            servicios_web=self.simulador,
            punto_venta_defecto=punto_venta_defecto,
            monto_tope_sin_identificar=monto_tope_sin_identificar,
        )
        self.comprobantes_emitidos: list[ComprobanteEmitidoARCA] = []
        self.fallar_emision: bool = False
        self.mensaje_falla: str = (
            "ARCA no responde o rechazo la solicitud en homologacion"
        )

    def emitir_comprobante(
        self,
        solicitud: SolicitudComprobanteARCA,
    ) -> ComprobanteEmitidoARCA:
        """Emite el comprobante usando el simulador interno o lanza error si fallar_emision es True."""
        if self.fallar_emision:
            raise ErrorComprobanteRechazadoARCA(
                self.mensaje_falla,
                resultado="R",
            )
        emitido = self._servicio.emitir_comprobante(solicitud)
        self.comprobantes_emitidos.append(emitido)
        return emitido

    def emitir_factura_b(
        self,
        *,
        importe_total: Decimal,
        punto_venta: int | None = None,
        fecha_comprobante: date | None = None,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> ComprobanteEmitidoARCA:
        """Emite una Factura B simulada con CAE en homologacion."""
        if self.fallar_emision:
            raise ErrorComprobanteRechazadoARCA(
                self.mensaje_falla,
                resultado="R",
            )
        emitido = self._servicio.emitir_factura_b(
            importe_total=importe_total,
            punto_venta=punto_venta,
            fecha_comprobante=fecha_comprobante,
            doc_tipo=doc_tipo,
            doc_nro=doc_nro,
        )
        self.comprobantes_emitidos.append(emitido)
        return emitido

    def emitir_nota_credito_b(
        self,
        *,
        importe_total: Decimal,
        comprobante_asociado: ComprobanteAsociadoARCA,
        punto_venta: int | None = None,
        fecha_comprobante: date | None = None,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> ComprobanteEmitidoARCA:
        """Emite una Nota de Credito B simulada con CAE en homologacion."""
        if self.fallar_emision:
            raise ErrorComprobanteRechazadoARCA(
                self.mensaje_falla,
                resultado="R",
            )
        emitido = self._servicio.emitir_nota_credito_b(
            importe_total=importe_total,
            comprobante_asociado=comprobante_asociado,
            punto_venta=punto_venta,
            fecha_comprobante=fecha_comprobante,
            doc_tipo=doc_tipo,
            doc_nro=doc_nro,
        )
        self.comprobantes_emitidos.append(emitido)
        return emitido
