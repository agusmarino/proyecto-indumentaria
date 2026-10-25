"""Protocolos del componente de Integracion con ARCA (Tabla 2.3 y Subfuncion 6.14)."""

from datetime import date
from decimal import Decimal
from typing import Protocol, runtime_checkable

from integracion_arca.modelos import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    ComprobanteAsociadoARCA,
    ComprobanteEmitidoARCA,
    CredencialesWSAA,
    SolicitudComprobanteARCA,
)


@runtime_checkable
class EmisionComprobantes(Protocol):
    """Interfaz provista por Integracion con ARCA y requerida por Ventas."""

    def emitir_comprobante(
        self,
        solicitud: SolicitudComprobanteARCA,
    ) -> ComprobanteEmitidoARCA:
        """Arma el comprobante fiscal (Factura B o Nota de Credito B), lo envia a ARCA y devuelve el CAE."""
        ...

    def emitir_factura_b(
        self,
        *,
        importe_total: Decimal,
        punto_venta: int | None = None,
        fecha_comprobante: date | None = None,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> ComprobanteEmitidoARCA:
        """Solicita a ARCA la autorizacion de una Factura B a consumidor final y devuelve el comprobante con su CAE."""
        ...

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
        """Solicita a ARCA la autorizacion de una Nota de Credito B asociada a una Factura B y devuelve el comprobante con su CAE."""
        ...


@runtime_checkable
class ServiciosWebARCA(Protocol):
    """Interfaz provista por el sistema externo ARCA y requerida por Integracion con ARCA."""

    def autenticar(self, servicio: str = "wsfe") -> CredencialesWSAA:
        """Obtiene o renueva el Ticket de Acceso (token y sign) ante el servicio WSAA de ARCA."""
        ...

    def obtener_ultimo_comprobante_autorizado(
        self,
        *,
        credenciales: CredencialesWSAA,
        punto_venta: int,
        codigo_tipo_comprobante: int,
    ) -> int:
        """Consulta el ultimo numero de comprobante autorizado en WSFEv1 (FECompUltimoAutorizado)."""
        ...

    def solicitar_cae(
        self,
        *,
        credenciales: CredencialesWSAA,
        punto_venta: int,
        codigo_tipo_comprobante: int,
        numero_comprobante: int,
        fecha_comprobante: date,
        importe_total: Decimal,
        importe_neto: Decimal,
        importe_iva: Decimal,
        alicuota_iva_id: int,
        doc_tipo: int,
        doc_nro: int,
        condicion_iva_receptor_id: int,
        comprobante_asociado: ComprobanteAsociadoARCA | None = None,
    ) -> ComprobanteEmitidoARCA:
        """Envia la solicitud de autorizacion (FECAESolicitar) a WSFEv1 y devuelve el comprobante con CAE."""
        ...
