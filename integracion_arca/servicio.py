"""Servicio de emision de comprobantes fiscales ante ARCA y simulador de homologacion (Subfuncion 6.14)."""

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import logging

from configuracion import ZONA_HORARIA
from integracion_arca.errores import (
    ErrorAutenticacionARCA,
    ErrorComprobanteRechazadoARCA,
    ErrorComunicacionARCA,
    ErrorConfiguracionARCA,
    ErrorDatosComprobanteARCA,
    ErrorIdentificacionCompradorRequeridaARCA,
    ErrorIntegracionARCA,
)
from integracion_arca.modelos import (
    CODIGO_ALICUOTA_IVA_21_ARCA,
    CONDICION_IVA_CONSUMIDOR_FINAL_ID,
    DIVISOR_IVA_21,
    DOC_TIPO_CONSUMIDOR_FINAL,
    TIPOS_DOCUMENTO_PERMITIDOS_ARCA,
    ComprobanteAsociadoARCA,
    ComprobanteEmitidoARCA,
    CredencialesWSAA,
    SolicitudComprobanteARCA,
    TipoComprobanteFiscal,
)
from integracion_arca.protocolo import ServiciosWebARCA

logger = logging.getLogger("indumentaria.integracion_arca.servicio")

_CUANTIZACION_MONEDA = Decimal("0.01")
_CERO = Decimal("0.00")


def _ahora_buenos_aires() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Buenos Aires."""
    return datetime.now(tz=ZONA_HORARIA)


def _validar_entero_positivo(valor: int, nombre_campo: str) -> int:
    """Valida que un campo sea un entero estrictamente positivo."""
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ErrorDatosComprobanteARCA(
            f"El campo '{nombre_campo}' debe ser un numero entero."
        )
    if valor <= 0:
        raise ErrorDatosComprobanteARCA(
            f"El campo '{nombre_campo}' debe ser mayor a cero."
        )
    return valor


def _validar_punto_venta(punto_venta: int) -> int:
    """Valida que el punto de venta de ARCA este entre 1 y 99999."""
    pto = _validar_entero_positivo(punto_venta, "punto_venta")
    if pto > 99999:
        raise ErrorDatosComprobanteARCA(
            "El campo 'punto_venta' no puede superar el valor 99999 exigido por ARCA."
        )
    return pto


def calcular_importes_comprobante_b(
    importe_total: Decimal,
) -> tuple[Decimal, Decimal, Decimal]:
    """Calcula (importe_total, importe_neto, importe_iva) al 21% con Decimal para un comprobante B."""
    if isinstance(importe_total, float) or not isinstance(importe_total, Decimal):
        raise ErrorDatosComprobanteARCA(
            "El campo 'importe_total' debe expresarse como Decimal (no se admite float)."
        )
    if importe_total.is_nan() or importe_total.is_infinite():
        raise ErrorDatosComprobanteARCA(
            "El campo 'importe_total' no contiene un valor Decimal valido."
        )
    try:
        total_cuantizado = importe_total.quantize(
            _CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
        )
    except InvalidOperation as exc:
        raise ErrorDatosComprobanteARCA(
            "El campo 'importe_total' excede la precision monetaria permitida."
        ) from exc

    if total_cuantizado <= _CERO:
        raise ErrorDatosComprobanteARCA(
            "El importe total del comprobante fiscal debe ser mayor a cero."
        )

    importe_neto = (total_cuantizado / DIVISOR_IVA_21).quantize(
        _CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
    )
    importe_iva = (total_cuantizado - importe_neto).quantize(_CUANTIZACION_MONEDA)
    return total_cuantizado, importe_neto, importe_iva


class SimuladorServiciosWebARCA:
    """Simulador en memoria de ``ServiciosWebARCA`` para pruebas de homologacion y escenarios de falla."""

    def __init__(
        self,
        *,
        cuit: str = "20304050609",
    ) -> None:
        self.cuit = cuit
        self.fallar_autenticacion: bool = False
        self.fallar_comunicacion: bool = False
        self.rechazar_comprobante: bool = False
        self.devolver_cae_vacio: bool = False
        self.mensaje_error_simulado: str = "Error simulado en servicio web de ARCA"
        self.ultimos_autorizados: dict[tuple[int, int], int] = {}
        self.comprobantes_autorizados: list[ComprobanteEmitidoARCA] = []
        self.cantidad_autenticaciones: int = 0
        self.cantidad_solicitudes_cae: int = 0
        self._secuencia_cae: int = 74000000000000
        self._credenciales_vigentes: CredencialesWSAA | None = None

    def autenticar(self, servicio: str = "wsfe") -> CredencialesWSAA:
        """Simula WSAA LoginCms devolviendo o reutilizando un Ticket de Acceso de homologacion."""
        if self.fallar_comunicacion:
            raise ErrorComunicacionARCA(self.mensaje_error_simulado)
        if self.fallar_autenticacion:
            raise ErrorAutenticacionARCA(self.mensaje_error_simulado)

        if (
            self._credenciales_vigentes is not None
            and self._credenciales_vigentes.esta_vigente()
        ):
            return self._credenciales_vigentes

        self.cantidad_autenticaciones += 1
        ahora = _ahora_buenos_aires()
        self._credenciales_vigentes = CredencialesWSAA(
            token=f"TOKEN_HOMO_{servicio.upper()}_{self.cantidad_autenticaciones}",
            sign=f"SIGN_HOMO_{servicio.upper()}_{self.cantidad_autenticaciones}",
            generado_en=ahora,
            expira_en=ahora + timedelta(hours=12),
        )
        return self._credenciales_vigentes

    def obtener_ultimo_comprobante_autorizado(
        self,
        *,
        credenciales: CredencialesWSAA,
        punto_venta: int,
        codigo_tipo_comprobante: int,
    ) -> int:
        """Simula FECompUltimoAutorizado devolviendo el ultimo numero correlativo por (PtoVta, CbteTipo)."""
        if self.fallar_comunicacion:
            raise ErrorComunicacionARCA(self.mensaje_error_simulado)
        if not credenciales.esta_vigente():
            raise ErrorAutenticacionARCA(
                "El Ticket de Acceso suministrado a WSFEv1 no es valido o ha expirado."
            )
        return self.ultimos_autorizados.get(
            (punto_venta, codigo_tipo_comprobante), 0
        )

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
        """Simula FECAESolicitar validando correlatividad y otorgando un CAE de 14 digitos."""
        self.cantidad_solicitudes_cae += 1

        if self.fallar_comunicacion:
            raise ErrorComunicacionARCA(self.mensaje_error_simulado)
        if not credenciales.esta_vigente():
            raise ErrorAutenticacionARCA(
                "El Ticket de Acceso suministrado a WSFEv1 no es valido o ha expirado."
            )
        if self.rechazar_comprobante:
            raise ErrorComprobanteRechazadoARCA(
                self.mensaje_error_simulado,
                resultado="R",
                observaciones=("[10016] El comprobante fue rechazado por ARCA.",),
            )

        tipo_fiscal = TipoComprobanteFiscal.desde_codigo_arca(
            codigo_tipo_comprobante
        )
        ultimo = self.ultimos_autorizados.get(
            (punto_venta, codigo_tipo_comprobante), 0
        )
        if numero_comprobante != ultimo + 1:
            raise ErrorComprobanteRechazadoARCA(
                f"Numero de comprobante fuera de secuencia: esperado={ultimo + 1}, recibido={numero_comprobante}.",
                resultado="R",
                observaciones=(
                    f"[10016] El numero de comprobante ({numero_comprobante}) no coincide con el proximo a autorizar ({ultimo + 1}).",
                ),
            )

        if self.devolver_cae_vacio:
            return ComprobanteEmitidoARCA(
                tipo_comprobante=tipo_fiscal,
                punto_venta=punto_venta,
                numero_comprobante=numero_comprobante,
                cae="",
                vencimiento_cae=fecha_comprobante + timedelta(days=10),
                importe_total=importe_total,
                importe_neto=importe_neto,
                importe_iva=importe_iva,
                emitido_en=_ahora_buenos_aires(),
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
                comprobante_asociado=comprobante_asociado,
            )

        self._secuencia_cae += 1
        cae_otorgado = str(self._secuencia_cae)
        self.ultimos_autorizados[(punto_venta, codigo_tipo_comprobante)] = (
            numero_comprobante
        )

        emitido = ComprobanteEmitidoARCA(
            tipo_comprobante=tipo_fiscal,
            punto_venta=punto_venta,
            numero_comprobante=numero_comprobante,
            cae=cae_otorgado,
            vencimiento_cae=fecha_comprobante + timedelta(days=10),
            importe_total=importe_total,
            importe_neto=importe_neto,
            importe_iva=importe_iva,
            emitido_en=_ahora_buenos_aires(),
            doc_tipo=doc_tipo,
            doc_nro=doc_nro,
            comprobante_asociado=comprobante_asociado,
        )
        self.comprobantes_autorizados.append(emitido)
        return emitido


class ServicioEmisionComprobantes:
    """Implementacion de ``EmisionComprobantes`` (Subfuncion 6.14 Emitir comprobante fiscal ante ARCA)."""

    def __init__(
        self,
        servicios_web: ServiciosWebARCA | None = None,
        *,
        punto_venta_defecto: int = 1,
        monto_tope_sin_identificar: Decimal | None = None,
    ) -> None:
        self._servicios_web: ServiciosWebARCA = (
            servicios_web
            if servicios_web is not None
            else SimuladorServiciosWebARCA()
        )
        self._punto_venta_defecto = _validar_punto_venta(punto_venta_defecto)
        self._monto_tope_sin_identificar: Decimal | None = None
        if monto_tope_sin_identificar is not None:
            if isinstance(monto_tope_sin_identificar, float) or not isinstance(
                monto_tope_sin_identificar, Decimal
            ):
                raise ErrorConfiguracionARCA(
                    "El campo 'monto_tope_sin_identificar' debe expresarse como Decimal."
                )
            if monto_tope_sin_identificar <= _CERO:
                raise ErrorConfiguracionARCA(
                    "El campo 'monto_tope_sin_identificar' debe ser mayor a cero."
                )
            self._monto_tope_sin_identificar = (
                monto_tope_sin_identificar.quantize(_CUANTIZACION_MONEDA)
            )

    @property
    def punto_venta_defecto(self) -> int:
        """Devuelve el punto de venta configurado por defecto."""
        return self._punto_venta_defecto

    @property
    def monto_tope_sin_identificar(self) -> Decimal | None:
        """Devuelve el monto tope para Consumidor Final sin identificar (DocTipo 99), si fue configurado."""
        return self._monto_tope_sin_identificar

    def emitir_comprobante(
        self,
        solicitud: SolicitudComprobanteARCA,
    ) -> ComprobanteEmitidoARCA:
        """Arma el comprobante (Factura B o Nota de Credito B), lo envia a ARCA y garantiza que posea CAE (Subfuncion 6.14)."""
        if not isinstance(solicitud, SolicitudComprobanteARCA):
            raise ErrorDatosComprobanteARCA(
                "La solicitud debe ser una instancia de SolicitudComprobanteARCA."
            )

        tipo_comprobante = TipoComprobanteFiscal.desde_valor(
            solicitud.tipo_comprobante
        )
        importe_total, importe_neto, importe_iva = (
            calcular_importes_comprobante_b(solicitud.importe_total)
        )

        punto_venta = (
            _validar_punto_venta(solicitud.punto_venta)
            if solicitud.punto_venta is not None
            else self._punto_venta_defecto
        )
        fecha_comprobante = (
            solicitud.fecha_comprobante
            if solicitud.fecha_comprobante is not None
            else _ahora_buenos_aires().date()
        )

        doc_tipo, doc_nro = self._validar_documento_comprador(
            doc_tipo=solicitud.doc_tipo,
            doc_nro=solicitud.doc_nro,
            importe_total=importe_total,
        )

        comprobante_asociado = self._validar_comprobante_asociado(
            tipo_comprobante=tipo_comprobante,
            comprobante_asociado=solicitud.comprobante_asociado,
        )

        try:
            # Paso 2 de Subfuncion 6.14: Autenticar y enviar a ARCA
            credenciales = self._servicios_web.autenticar("wsfe")
            ultimo_numero = (
                self._servicios_web.obtener_ultimo_comprobante_autorizado(
                    credenciales=credenciales,
                    punto_venta=punto_venta,
                    codigo_tipo_comprobante=tipo_comprobante.codigo_arca,
                )
            )
            proximo_numero = ultimo_numero + 1

            # Paso 3 de Subfuncion 6.14: ARCA autoriza y devuelve el CAE
            emitido = self._servicios_web.solicitar_cae(
                credenciales=credenciales,
                punto_venta=punto_venta,
                codigo_tipo_comprobante=tipo_comprobante.codigo_arca,
                numero_comprobante=proximo_numero,
                fecha_comprobante=fecha_comprobante,
                importe_total=importe_total,
                importe_neto=importe_neto,
                importe_iva=importe_iva,
                alicuota_iva_id=CODIGO_ALICUOTA_IVA_21_ARCA,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
                condicion_iva_receptor_id=solicitud.condicion_iva_receptor_id,
                comprobante_asociado=comprobante_asociado,
            )

            # Paso 4 y Garantia de Subfuncion 6.14: nunca se registra como emitido sin su CAE
            cae_limpio = emitido.cae.strip() if isinstance(emitido.cae, str) else ""
            if not cae_limpio:
                raise ErrorComprobanteRechazadoARCA(
                    f"ARCA no devolvio un CAE valido para {tipo_comprobante.value} "
                    f"(PtoVta {punto_venta}, Nro {proximo_numero}). "
                    "Garantia: nunca se registra un comprobante como emitido sin su CAE.",
                    resultado="R",
                )

            logger.info(
                "Comprobante fiscal autorizado por ARCA: tipo=%s, pto_vta=%d, nro=%d, total=%s, CAE=%s (vto=%s).",
                emitido.tipo_comprobante.value,
                emitido.punto_venta,
                emitido.numero_comprobante,
                emitido.importe_total,
                emitido.cae,
                emitido.vencimiento_cae.isoformat(),
            )
            return emitido
        except ErrorIntegracionARCA as exc:
            logger.error(
                "Intento fallido de emision ante ARCA (tipo=%s, pto_vta=%d, total=%s): %s",
                tipo_comprobante.value,
                punto_venta,
                importe_total,
                exc,
            )
            raise

    def emitir_factura_b(
        self,
        *,
        importe_total: Decimal,
        punto_venta: int | None = None,
        fecha_comprobante: date | None = None,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> ComprobanteEmitidoARCA:
        """Arma y emite una Factura B a consumidor final ante ARCA devolviendo su CAE (Subfuncion 6.14)."""
        solicitud = SolicitudComprobanteARCA(
            tipo_comprobante=TipoComprobanteFiscal.FACTURA_B,
            importe_total=importe_total,
            punto_venta=punto_venta,
            fecha_comprobante=fecha_comprobante,
            doc_tipo=doc_tipo,
            doc_nro=doc_nro,
            condicion_iva_receptor_id=CONDICION_IVA_CONSUMIDOR_FINAL_ID,
            comprobante_asociado=None,
        )
        return self.emitir_comprobante(solicitud)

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
        """Arma y emite una Nota de Credito B vinculada a una Factura B ante ARCA devolviendo su CAE (Subfuncion 6.14)."""
        solicitud = SolicitudComprobanteARCA(
            tipo_comprobante=TipoComprobanteFiscal.NOTA_CREDITO_B,
            importe_total=importe_total,
            punto_venta=punto_venta,
            fecha_comprobante=fecha_comprobante,
            doc_tipo=doc_tipo,
            doc_nro=doc_nro,
            condicion_iva_receptor_id=CONDICION_IVA_CONSUMIDOR_FINAL_ID,
            comprobante_asociado=comprobante_asociado,
        )
        return self.emitir_comprobante(solicitud)

    def _validar_documento_comprador(
        self,
        *,
        doc_tipo: int,
        doc_nro: int,
        importe_total: Decimal,
    ) -> tuple[int, int]:
        """Valida tipo y numero de documento del comprador y verifica el monto tope para Consumidor Final."""
        if isinstance(doc_tipo, bool) or not isinstance(doc_tipo, int):
            raise ErrorDatosComprobanteARCA(
                "El campo 'doc_tipo' debe ser un codigo entero de ARCA."
            )
        if doc_tipo not in TIPOS_DOCUMENTO_PERMITIDOS_ARCA:
            raise ErrorDatosComprobanteARCA(
                f"Tipo de documento no soportado: {doc_tipo}. "
                f"Valores permitidos: {TIPOS_DOCUMENTO_PERMITIDOS_ARCA}."
            )
        if isinstance(doc_nro, bool) or not isinstance(doc_nro, int) or doc_nro < 0:
            raise ErrorDatosComprobanteARCA(
                "El campo 'doc_nro' debe ser un numero entero no negativo."
            )

        if doc_tipo == DOC_TIPO_CONSUMIDOR_FINAL:
            if doc_nro != 0:
                raise ErrorDatosComprobanteARCA(
                    "Para Consumidor Final sin identificar (DocTipo 99), 'doc_nro' debe ser 0."
                )
            if (
                self._monto_tope_sin_identificar is not None
                and importe_total > self._monto_tope_sin_identificar
            ):
                raise ErrorIdentificacionCompradorRequeridaARCA(
                    importe_total=importe_total,
                    monto_tope=self._monto_tope_sin_identificar,
                )
        else:
            if doc_nro <= 0:
                raise ErrorDatosComprobanteARCA(
                    f"Para el tipo de documento {doc_tipo}, debe informar un 'doc_nro' mayor a 0."
                )

        return doc_tipo, doc_nro

    @staticmethod
    def _validar_comprobante_asociado(
        *,
        tipo_comprobante: TipoComprobanteFiscal,
        comprobante_asociado: ComprobanteAsociadoARCA | None,
    ) -> ComprobanteAsociadoARCA | None:
        """Valida que una Nota de Credito B tenga siempre una Factura B asociada valida."""
        if tipo_comprobante == TipoComprobanteFiscal.NOTA_CREDITO_B:
            if comprobante_asociado is None or not isinstance(
                comprobante_asociado, ComprobanteAsociadoARCA
            ):
                raise ErrorDatosComprobanteARCA(
                    "Para emitir una Nota de Credito B es obligatorio informar el comprobante asociado (Factura B original)."
                )
            _validar_punto_venta(comprobante_asociado.punto_venta)
            _validar_entero_positivo(
                comprobante_asociado.numero_comprobante,
                "comprobante_asociado.numero_comprobante",
            )
            tipo_asoc = TipoComprobanteFiscal.desde_valor(
                comprobante_asociado.tipo_comprobante
            )
            if tipo_asoc != TipoComprobanteFiscal.FACTURA_B:
                raise ErrorDatosComprobanteARCA(
                    "Una Nota de Credito B debe estar vinculada a una Factura B original."
                )
            return comprobante_asociado

        if comprobante_asociado is not None:
            raise ErrorDatosComprobanteARCA(
                "Una Factura B no debe incluir comprobante asociado."
            )
        return None
