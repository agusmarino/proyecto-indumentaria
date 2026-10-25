"""Excepciones del componente de Integracion con ARCA (Subfuncion 6.14)."""

from decimal import Decimal


class ErrorIntegracionARCA(Exception):
    """Excepcion base del componente de Integracion con ARCA."""


class ErrorConfiguracionARCA(ErrorIntegracionARCA):
    """Se lanza cuando faltan parametros de ARCA, certificados o se intenta usar un entorno distinto a homologacion."""


class ErrorDatosComprobanteARCA(ErrorIntegracionARCA):
    """Se lanza cuando los datos de entrada para armar el comprobante fiscal son invalidos."""


class ErrorIdentificacionCompradorRequeridaARCA(ErrorDatosComprobanteARCA):
    """Se lanza cuando el importe supera el monto tope para Consumidor Final sin identificar y no se informo documento."""

    def __init__(self, importe_total: Decimal, monto_tope: Decimal) -> None:
        self.importe_total = importe_total
        self.monto_tope = monto_tope
        super().__init__(
            f"El importe total ({importe_total}) supera el monto tope ({monto_tope}) "
            "para Consumidor Final sin identificar (DocTipo 99). Debe informar DNI o CUIT del comprador."
        )


class ErrorAutenticacionARCA(ErrorIntegracionARCA):
    """Se lanza cuando falla la firma del TRA o el servicio WSAA de ARCA rechaza la autenticacion."""


class ErrorComunicacionARCA(ErrorIntegracionARCA):
    """Se lanza cuando ARCA no responde, hay un timeout o falla la comunicacion con sus servicios web."""


class ErrorComprobanteRechazadoARCA(ErrorIntegracionARCA):
    """Se lanza cuando ARCA rechaza el comprobante o responde sin otorgar un CAE valido."""

    def __init__(
        self,
        mensaje: str,
        *,
        resultado: str = "R",
        errores: tuple[str, ...] = (),
        observaciones: tuple[str, ...] = (),
    ) -> None:
        self.resultado = resultado
        self.errores = errores
        self.observaciones = observaciones
        super().__init__(mensaje)
