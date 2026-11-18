"""Cliente SOAP directo para los servicios web de ARCA en homologacion (WSAA y WSFEv1)."""

import base64
from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime, timedelta
from decimal import Decimal
import json
import logging
from pathlib import Path
import ssl
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs7

from configuracion import (
    ENTORNO_ARCA_HOMOLOGACION,
    ENTORNO_ARCA_PRODUCCION,
    URL_WSAA_HOMOLOGACION,
    URL_WSAA_PRODUCCION,
    URL_WSFEV1_HOMOLOGACION,
    URL_WSFEV1_PRODUCCION,
    ZONA_HORARIA,
)
from integracion_arca.errores import (
    ErrorAutenticacionARCA,
    ErrorComprobanteRechazadoARCA,
    ErrorComunicacionARCA,
    ErrorConfiguracionARCA,
)
from integracion_arca.modelos import (
    CODIGO_CONCEPTO_PRODUCTOS_ARCA,
    MONEDA_PESOS_ARCA,
    ComprobanteAsociadoARCA,
    ComprobanteEmitidoARCA,
    CredencialesWSAA,
    TipoComprobanteFiscal,
)

logger = logging.getLogger("indumentaria.integracion_arca.cliente_ws")

_NS_SOAPENV = "http://schemas.xmlsoap.org/soap/envelope/"
_NS_FEV1 = "http://ar.gov.afip.dif.FEV1/"
_CUANTIZACION_MONEDA = Decimal("0.01")

TransporteSOAP = Callable[[str, str, bytes, float], bytes]


def _ahora_buenos_aires() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Buenos Aires."""
    return datetime.now(tz=ZONA_HORARIA)


def _nombre_local(etiqueta: str) -> str:
    """Elimina el namespace XML de una etiqueta ElementTree."""
    if "}" in etiqueta:
        return etiqueta.split("}", 1)[1]
    return etiqueta


def _buscar_texto_elemento(raiz: ET.Element, nombre: str) -> str | None:
    """Busca recursivamente el primer elemento cuyo nombre local coincida y devuelve su texto."""
    for elem in raiz.iter():
        if _nombre_local(elem.tag) == nombre and elem.text is not None:
            texto = elem.text.strip()
            if texto:
                return texto
    return None


def _extraer_mensajes_codigo(
    raiz: ET.Element, etiqueta_contenedor: str, etiqueta_item: str
) -> tuple[str, ...]:
    """Extrae pares '[Code] Msg' de bloques como Errors/Err u Observaciones/Obs en respuestas WSFEv1."""
    mensajes: list[str] = []
    for contenedor in raiz.iter():
        if _nombre_local(contenedor.tag) == etiqueta_contenedor:
            for item in contenedor:
                if _nombre_local(item.tag) == etiqueta_item:
                    codigo = _buscar_texto_elemento(item, "Code") or ""
                    msg = _buscar_texto_elemento(item, "Msg") or ""
                    if codigo or msg:
                        mensajes.append(f"[{codigo}] {msg}".strip())
    return tuple(mensajes)


def construir_xml_tra(
    *,
    servicio: str = "wsfe",
    momento: datetime | None = None,
    duracion_horas: int = 12,
) -> bytes:
    """Construye el XML del Ticket de Requerimiento de Acceso (TRA) para WSAA."""
    ahora = (
        momento.astimezone(ZONA_HORARIA)
        if momento is not None
        else _ahora_buenos_aires()
    )
    generacion = ahora - timedelta(minutes=2)
    expiracion = ahora + timedelta(hours=duracion_horas)
    unique_id = int(ahora.timestamp())

    raiz = ET.Element("loginTicketRequest", {"version": "1.0"})
    header = ET.SubElement(raiz, "header")
    ET.SubElement(header, "uniqueId").text = str(unique_id)
    ET.SubElement(header, "generationTime").text = generacion.isoformat(
        timespec="seconds"
    )
    ET.SubElement(header, "expirationTime").text = expiracion.isoformat(
        timespec="seconds"
    )
    ET.SubElement(raiz, "service").text = servicio.strip()

    cuerpo = ET.tostring(raiz, encoding="utf-8", xml_declaration=True)
    return bytes(cuerpo)


def firmar_tra_cms(
    xml_tra: bytes,
    *,
    ruta_certificado: Path,
    ruta_clave_privada: Path,
) -> str:
    """Firma el XML del TRA con formato CMS (PKCS#7 DER en Base64) usando cryptography."""
    if not ruta_certificado.exists() or not ruta_certificado.is_file():
        raise ErrorConfiguracionARCA(
            f"No se encontro el certificado de ARCA en la ruta '{ruta_certificado}'."
        )
    if not ruta_clave_privada.exists() or not ruta_clave_privada.is_file():
        raise ErrorConfiguracionARCA(
            f"No se encontro la clave privada de ARCA en la ruta '{ruta_clave_privada}'."
        )

    try:
        cert_bytes = ruta_certificado.read_bytes()
        certificado = x509.load_pem_x509_certificate(cert_bytes)
    except Exception as exc:
        raise ErrorAutenticacionARCA(
            f"El archivo de certificado '{ruta_certificado}' no es un certificado PEM X.509 valido."
        ) from exc

    try:
        key_bytes = ruta_clave_privada.read_bytes()
        clave_privada = serialization.load_pem_private_key(
            key_bytes, password=None
        )
    except Exception as exc:
        raise ErrorAutenticacionARCA(
            f"El archivo de clave privada '{ruta_clave_privada}' no es una clave PEM valida."
        ) from exc

    try:
        firma_der = (
            pkcs7.PKCS7SignatureBuilder()
            .set_data(xml_tra)
            .add_signer(certificado, clave_privada, hashes.SHA256())  # type: ignore[arg-type]
            .sign(
                serialization.Encoding.DER,
                [pkcs7.PKCS7Options.Binary],
            )
        )
    except Exception as exc:
        raise ErrorAutenticacionARCA(
            f"Error al firmar criptograficamente el TRA para WSAA: {exc}"
        ) from exc

    return base64.b64encode(firma_der).decode("ascii")


def _transporte_soap_http(
    url: str,
    soap_action: str,
    cuerpo_xml: bytes,
    timeout_segundos: float,
    *,
    permitir_seclevel_legacy: bool = True,
) -> bytes:
    """Envia una peticion SOAP 1.1 por HTTPS usando urllib.request de la biblioteca estandar."""
    cabeceras = {
        "Content-Type": "text/xml; charset=utf-8",
        "SOAPAction": f'"{soap_action}"' if soap_action else '""',
    }

    def _enviar(contexto_ssl: ssl.SSLContext) -> bytes:
        peticion = Request(
            url=url, data=cuerpo_xml, headers=cabeceras, method="POST"
        )
        with urlopen(
            peticion, timeout=timeout_segundos, context=contexto_ssl
        ) as respuesta:
            return bytes(respuesta.read())

    contexto_ssl = ssl.create_default_context()
    try:
        try:
            return _enviar(contexto_ssl)
        except ssl.SSLError:
            if not permitir_seclevel_legacy:
                raise
            # Compatibilidad con servidores gubernamentales que utilicen parametros DH clasicos en homologacion
            contexto_legacy = ssl.create_default_context()
            with suppress(ssl.SSLError):
                contexto_legacy.set_ciphers("DEFAULT:@SECLEVEL=1")
            return _enviar(contexto_legacy)
    except HTTPError as exc:
        # En SOAP 1.1, un Fault suele venir con HTTP 500 y cuerpo XML util para diagnosticar
        try:
            cuerpo_error = exc.read()
            if cuerpo_error:
                return cuerpo_error
        except Exception:
            pass
        raise ErrorComunicacionARCA(
            f"Error HTTP {exc.code} al comunicarse con ARCA ({url}): {exc.reason}"
        ) from exc
    except URLError as exc:
        raise ErrorComunicacionARCA(
            f"Fallo de conexion con el servicio web de ARCA ({url}): {exc.reason}"
        ) from exc
    except TimeoutError as exc:
        raise ErrorComunicacionARCA(
            f"Tiempo de espera agotado ({timeout_segundos}s) al comunicarse con ARCA ({url})."
        ) from exc
    except Exception as exc:
        raise ErrorComunicacionARCA(
            f"Error inesperado de red al comunicarse con ARCA ({url}): {exc}"
        ) from exc


class ClienteServiciosWebARCA:
    """Implementacion directa de ``ServiciosWebARCA`` contra los servicios web de ARCA (homologacion o produccion habilitada)."""

    def __init__(
        self,
        *,
        cuit: str,
        ruta_certificado: Path | str,
        ruta_clave_privada: Path | str,
        entorno: str = ENTORNO_ARCA_HOMOLOGACION,
        url_wsaa: str | None = None,
        url_wsfev1: str | None = None,
        timeout_segundos: float = 15.0,
        ruta_cache_ta: Path | str | None = None,
        transporte_soap: TransporteSOAP | None = None,
        permitir_produccion: bool = False,
    ) -> None:
        entorno_limpio = entorno.strip().lower()
        if entorno_limpio not in {ENTORNO_ARCA_HOMOLOGACION, ENTORNO_ARCA_PRODUCCION}:
            raise ErrorConfiguracionARCA(
                f"Entorno de ARCA invalido: '{entorno}'. "
                f"Valores admitidos: '{ENTORNO_ARCA_HOMOLOGACION}' o '{ENTORNO_ARCA_PRODUCCION}'."
            )
        if entorno_limpio == ENTORNO_ARCA_PRODUCCION and not permitir_produccion:
            raise ErrorConfiguracionARCA(
                f"Solo se permite operar en el entorno '{ENTORNO_ARCA_HOMOLOGACION}' "
                "sin habilitacion explicita de produccion (permitir_produccion=True)."
            )

        url_wsaa_limpia = (
            url_wsaa.strip()
            if url_wsaa is not None
            else (
                URL_WSAA_PRODUCCION
                if entorno_limpio == ENTORNO_ARCA_PRODUCCION
                else URL_WSAA_HOMOLOGACION
            )
        )
        url_wsfev1_limpia = (
            url_wsfev1.strip()
            if url_wsfev1 is not None
            else (
                URL_WSFEV1_PRODUCCION
                if entorno_limpio == ENTORNO_ARCA_PRODUCCION
                else URL_WSFEV1_HOMOLOGACION
            )
        )
        if entorno_limpio == ENTORNO_ARCA_HOMOLOGACION:
            if (
                "homo" not in url_wsaa_limpia.lower()
                or "homo" not in url_wsfev1_limpia.lower()
            ):
                raise ErrorConfiguracionARCA(
                    "Las URLs de WSAA y WSFEv1 deben corresponder exclusivamente al entorno de homologacion de ARCA."
                )
        elif (
            "homo" in url_wsaa_limpia.lower()
            or "homo" in url_wsfev1_limpia.lower()
        ):
            raise ErrorConfiguracionARCA(
                "No se pueden utilizar URLs de homologacion cuando el entorno de ARCA esta en produccion."
            )

        cuit_limpio = "".join(c for c in str(cuit) if c.isdigit())
        if len(cuit_limpio) != 11:
            raise ErrorConfiguracionARCA(
                f"El CUIT del emisor debe contener exactamente 11 digitos numericos. Se recibio: '{cuit}'."
            )

        self._cuit = cuit_limpio
        self._ruta_certificado = Path(ruta_certificado)
        self._ruta_clave_privada = Path(ruta_clave_privada)
        self._entorno = entorno_limpio
        self._url_wsaa = url_wsaa_limpia
        self._url_wsfev1 = url_wsfev1_limpia
        self._timeout_segundos = timeout_segundos
        self._ruta_cache_ta = (
            Path(ruta_cache_ta) if ruta_cache_ta is not None else None
        )
        self._transporte_soap: TransporteSOAP = (
            transporte_soap
            if transporte_soap is not None
            else lambda url, action, xml, timeout: _transporte_soap_http(
                url,
                action,
                xml,
                timeout,
                permitir_seclevel_legacy=(
                    entorno_limpio == ENTORNO_ARCA_HOMOLOGACION
                ),
            )
        )
        self._cache_credenciales: dict[str, CredencialesWSAA] = {}

    @property
    def cuit(self) -> str:
        """Devuelve el CUIT de 11 digitos configurado para el emisor."""
        return self._cuit

    @property
    def entorno(self) -> str:
        """Devuelve el entorno de ARCA activo ('homologacion')."""
        return self._entorno

    def autenticar(self, servicio: str = "wsfe") -> CredencialesWSAA:
        """Obtiene o reutiliza un Ticket de Acceso vigente para el servicio indicado (WSAA LoginCms)."""
        servicio_limpio = servicio.strip().lower() or "wsfe"

        en_memoria = self._cache_credenciales.get(servicio_limpio)
        if en_memoria is not None and en_memoria.esta_vigente():
            return en_memoria

        desde_archivo = self._cargar_ta_cache_archivo(servicio_limpio)
        if desde_archivo is not None and desde_archivo.esta_vigente():
            self._cache_credenciales[servicio_limpio] = desde_archivo
            return desde_archivo

        xml_tra = construir_xml_tra(servicio=servicio_limpio)
        cms_b64 = firmar_tra_cms(
            xml_tra,
            ruta_certificado=self._ruta_certificado,
            ruta_clave_privada=self._ruta_clave_privada,
        )

        sobre_soap = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<soapenv:Envelope xmlns:soapenv="{_NS_SOAPENV}" '
            'xmlns:wsaa="http://wsaa.view.sua.dvadac.desein.afip.gov.ar">'
            "<soapenv:Header/>"
            "<soapenv:Body>"
            "<wsaa:loginCms>"
            f"<wsaa:in0>{cms_b64}</wsaa:in0>"
            "</wsaa:loginCms>"
            "</soapenv:Body>"
            "</soapenv:Envelope>"
        ).encode()

        logger.info(
            "Solicitando Ticket de Acceso a WSAA Homologacion para servicio '%s' (CUIT %s).",
            servicio_limpio,
            self._cuit,
        )
        respuesta_bytes = self._transporte_soap(
            self._url_wsaa,
            "",
            sobre_soap,
            self._timeout_segundos,
        )
        credenciales = self._parsear_respuesta_wsaa(respuesta_bytes)
        self._cache_credenciales[servicio_limpio] = credenciales
        self._guardar_ta_cache_archivo(servicio_limpio, credenciales)

        logger.info(
            "Autenticacion WSAA exitosa para servicio '%s' (expira en %s).",
            servicio_limpio,
            credenciales.expira_en.isoformat(),
        )
        return credenciales

    def obtener_ultimo_comprobante_autorizado(
        self,
        *,
        credenciales: CredencialesWSAA,
        punto_venta: int,
        codigo_tipo_comprobante: int,
    ) -> int:
        """Consulta FECompUltimoAutorizado en WSFEv1 Homologacion y devuelve el ultimo CbteNro."""
        sobre_soap = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<soapenv:Envelope xmlns:soapenv="{_NS_SOAPENV}" xmlns:ar="{_NS_FEV1}">'
            "<soapenv:Header/>"
            "<soapenv:Body>"
            "<ar:FECompUltimoAutorizado>"
            "<ar:Auth>"
            f"<ar:Token>{credenciales.token}</ar:Token>"
            f"<ar:Sign>{credenciales.sign}</ar:Sign>"
            f"<ar:Cuit>{self._cuit}</ar:Cuit>"
            "</ar:Auth>"
            f"<ar:PtoVta>{punto_venta}</ar:PtoVta>"
            f"<ar:CbteTipo>{codigo_tipo_comprobante}</ar:CbteTipo>"
            "</ar:FECompUltimoAutorizado>"
            "</soapenv:Body>"
            "</soapenv:Envelope>"
        ).encode()

        accion_soap = f"{_NS_FEV1}FECompUltimoAutorizado"
        respuesta_bytes = self._transporte_soap(
            self._url_wsfev1,
            accion_soap,
            sobre_soap,
            self._timeout_segundos,
        )
        return self._parsear_respuesta_ultimo_comprobante(respuesta_bytes)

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
        """Invoca FECAESolicitar en WSFEv1 Homologacion y devuelve el comprobante con su CAE."""
        tipo_fiscal = TipoComprobanteFiscal.desde_codigo_arca(
            codigo_tipo_comprobante
        )
        fecha_str = fecha_comprobante.strftime("%Y%m%d")

        bloque_asociado = ""
        if comprobante_asociado is not None:
            cuit_asoc_xml = (
                f"<ar:Cuit>{comprobante_asociado.cuit_emisor}</ar:Cuit>"
                if comprobante_asociado.cuit_emisor
                else ""
            )
            fecha_asoc_xml = (
                f"<ar:CbteFch>{comprobante_asociado.fecha_comprobante.strftime('%Y%m%d')}</ar:CbteFch>"
                if comprobante_asociado.fecha_comprobante is not None
                else ""
            )
            bloque_asociado = (
                "<ar:CbtesAsoc>"
                "<ar:CbteAsoc>"
                f"<ar:Tipo>{comprobante_asociado.tipo_comprobante.codigo_arca}</ar:Tipo>"
                f"<ar:PtoVta>{comprobante_asociado.punto_venta}</ar:PtoVta>"
                f"<ar:Nro>{comprobante_asociado.numero_comprobante}</ar:Nro>"
                f"{cuit_asoc_xml}"
                f"{fecha_asoc_xml}"
                "</ar:CbteAsoc>"
                "</ar:CbtesAsoc>"
            )

        sobre_soap = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<soapenv:Envelope xmlns:soapenv="{_NS_SOAPENV}" xmlns:ar="{_NS_FEV1}">'
            "<soapenv:Header/>"
            "<soapenv:Body>"
            "<ar:FECAESolicitar>"
            "<ar:Auth>"
            f"<ar:Token>{credenciales.token}</ar:Token>"
            f"<ar:Sign>{credenciales.sign}</ar:Sign>"
            f"<ar:Cuit>{self._cuit}</ar:Cuit>"
            "</ar:Auth>"
            "<ar:FeCAEReq>"
            "<ar:FeCabReq>"
            "<ar:CantReg>1</ar:CantReg>"
            f"<ar:PtoVta>{punto_venta}</ar:PtoVta>"
            f"<ar:CbteTipo>{codigo_tipo_comprobante}</ar:CbteTipo>"
            "</ar:FeCabReq>"
            "<ar:FeDetReq>"
            "<ar:FECAEDetRequest>"
            f"<ar:Concepto>{CODIGO_CONCEPTO_PRODUCTOS_ARCA}</ar:Concepto>"
            f"<ar:DocTipo>{doc_tipo}</ar:DocTipo>"
            f"<ar:DocNro>{doc_nro}</ar:DocNro>"
            f"<ar:CbteDesde>{numero_comprobante}</ar:CbteDesde>"
            f"<ar:CbteHasta>{numero_comprobante}</ar:CbteHasta>"
            f"<ar:CbteFch>{fecha_str}</ar:CbteFch>"
            f"<ar:ImpTotal>{importe_total:.2f}</ar:ImpTotal>"
            "<ar:ImpTotConc>0.00</ar:ImpTotConc>"
            f"<ar:ImpNeto>{importe_neto:.2f}</ar:ImpNeto>"
            "<ar:ImpOpEx>0.00</ar:ImpOpEx>"
            "<ar:ImpTrib>0.00</ar:ImpTrib>"
            f"<ar:ImpIVA>{importe_iva:.2f}</ar:ImpIVA>"
            f"<ar:MonId>{MONEDA_PESOS_ARCA}</ar:MonId>"
            "<ar:MonCotiz>1</ar:MonCotiz>"
            f"<ar:CondicionIVAReceptorId>{condicion_iva_receptor_id}</ar:CondicionIVAReceptorId>"
            f"{bloque_asociado}"
            "<ar:Iva>"
            "<ar:AlicIva>"
            f"<ar:Id>{alicuota_iva_id}</ar:Id>"
            f"<ar:BaseImp>{importe_neto:.2f}</ar:BaseImp>"
            f"<ar:Importe>{importe_iva:.2f}</ar:Importe>"
            "</ar:AlicIva>"
            "</ar:Iva>"
            "</ar:FECAEDetRequest>"
            "</ar:FeDetReq>"
            "</ar:FeCAEReq>"
            "</ar:FECAESolicitar>"
            "</soapenv:Body>"
            "</soapenv:Envelope>"
        ).encode()

        accion_soap = f"{_NS_FEV1}FECAESolicitar"
        respuesta_bytes = self._transporte_soap(
            self._url_wsfev1,
            accion_soap,
            sobre_soap,
            self._timeout_segundos,
        )
        return self._parsear_respuesta_solicitar_cae(
            respuesta_bytes,
            tipo_comprobante=tipo_fiscal,
            punto_venta=punto_venta,
            numero_comprobante=numero_comprobante,
            importe_total=importe_total,
            importe_neto=importe_neto,
            importe_iva=importe_iva,
            doc_tipo=doc_tipo,
            doc_nro=doc_nro,
            comprobante_asociado=comprobante_asociado,
        )

    @staticmethod
    def _parsear_respuesta_wsaa(respuesta_bytes: bytes) -> CredencialesWSAA:
        """Extrae token, sign y tiempos de expiracion de la respuesta SOAP de LoginCms."""
        try:
            raiz_soap = ET.fromstring(respuesta_bytes)
        except ET.ParseError as exc:
            raise ErrorComunicacionARCA(
                "La respuesta de WSAA no contiene un documento XML valido."
            ) from exc

        fault_string = _buscar_texto_elemento(raiz_soap, "faultstring")
        if fault_string:
            fault_code = _buscar_texto_elemento(raiz_soap, "faultcode") or "SOAPFault"
            raise ErrorAutenticacionARCA(
                f"WSAA rechazo la autenticacion ({fault_code}): {fault_string}"
            )

        ta_xml_texto = _buscar_texto_elemento(raiz_soap, "loginCmsReturn")
        if not ta_xml_texto:
            raise ErrorAutenticacionARCA(
                "La respuesta de WSAA no contiene el elemento 'loginCmsReturn'."
            )

        try:
            raiz_ta = ET.fromstring(ta_xml_texto)
        except ET.ParseError as exc:
            raise ErrorAutenticacionARCA(
                "El Ticket de Acceso devuelto por WSAA no es un XML valido."
            ) from exc

        token = _buscar_texto_elemento(raiz_ta, "token")
        sign = _buscar_texto_elemento(raiz_ta, "sign")
        gen_str = _buscar_texto_elemento(raiz_ta, "generationTime")
        exp_str = _buscar_texto_elemento(raiz_ta, "expirationTime")

        if not token or not sign or not exp_str:
            raise ErrorAutenticacionARCA(
                "El Ticket de Acceso devuelto por WSAA no incluye token, sign o expirationTime."
            )

        try:
            expira_en = datetime.fromisoformat(exp_str).astimezone(ZONA_HORARIA)
            generado_en = (
                datetime.fromisoformat(gen_str).astimezone(ZONA_HORARIA)
                if gen_str
                else _ahora_buenos_aires()
            )
        except ValueError as exc:
            raise ErrorAutenticacionARCA(
                f"Formato de fecha invalido en el Ticket de Acceso de WSAA: '{exp_str}'."
            ) from exc

        return CredencialesWSAA(
            token=token,
            sign=sign,
            generado_en=generado_en,
            expira_en=expira_en,
        )

    @staticmethod
    def _parsear_respuesta_ultimo_comprobante(respuesta_bytes: bytes) -> int:
        """Extrae CbteNro de la respuesta SOAP de FECompUltimoAutorizado."""
        try:
            raiz = ET.fromstring(respuesta_bytes)
        except ET.ParseError as exc:
            raise ErrorComunicacionARCA(
                "La respuesta de FECompUltimoAutorizado no es un XML valido."
            ) from exc

        fault_string = _buscar_texto_elemento(raiz, "faultstring")
        if fault_string:
            raise ErrorComunicacionARCA(
                f"Falla SOAP en FECompUltimoAutorizado: {fault_string}"
            )

        errores = _extraer_mensajes_codigo(raiz, "Errors", "Err")
        if errores:
            raise ErrorComprobanteRechazadoARCA(
                "Error devuelto por ARCA en FECompUltimoAutorizado: "
                + "; ".join(errores),
                errores=errores,
            )

        cbte_nro_str = None
        for elem in raiz.iter():
            if _nombre_local(elem.tag) == "CbteNro" and elem.text is not None:
                cbte_nro_str = elem.text.strip()
                break

        if cbte_nro_str is None or not cbte_nro_str.lstrip("-").isdigit():
            raise ErrorComunicacionARCA(
                "La respuesta de FECompUltimoAutorizado no contiene un 'CbteNro' entero valido."
            )

        ultimo = int(cbte_nro_str)
        if ultimo < 0:
            raise ErrorComunicacionARCA(
                f"ARCA devolvio un numero de comprobante negativo invalido: {ultimo}."
            )
        return ultimo

    @staticmethod
    def _parsear_respuesta_solicitar_cae(
        respuesta_bytes: bytes,
        *,
        tipo_comprobante: TipoComprobanteFiscal,
        punto_venta: int,
        numero_comprobante: int,
        importe_total: Decimal,
        importe_neto: Decimal,
        importe_iva: Decimal,
        doc_tipo: int,
        doc_nro: int,
        comprobante_asociado: ComprobanteAsociadoARCA | None,
    ) -> ComprobanteEmitidoARCA:
        """Extrae y valida el CAE otorgado por ARCA en la respuesta de FECAESolicitar."""
        try:
            raiz = ET.fromstring(respuesta_bytes)
        except ET.ParseError as exc:
            raise ErrorComunicacionARCA(
                "La respuesta de FECAESolicitar no es un XML valido."
            ) from exc

        fault_string = _buscar_texto_elemento(raiz, "faultstring")
        if fault_string:
            raise ErrorComunicacionARCA(
                f"Falla SOAP en FECAESolicitar: {fault_string}"
            )

        errores = _extraer_mensajes_codigo(raiz, "Errors", "Err")
        observaciones = _extraer_mensajes_codigo(raiz, "Observaciones", "Obs")

        # Buscar el resultado del detalle FECAEDetResponse (prioritario) o de cabecera FeCabResp
        resultado_det = None
        for elem in raiz.iter():
            if _nombre_local(elem.tag) == "FECAEDetResponse":
                resultado_det = _buscar_texto_elemento(elem, "Resultado")
                break
        resultado = resultado_det or _buscar_texto_elemento(raiz, "Resultado") or "R"

        cae = _buscar_texto_elemento(raiz, "CAE") or ""
        cae_vto_str = _buscar_texto_elemento(raiz, "CAEFchVto") or ""

        if resultado != "A" or not cae or not cae_vto_str:
            partes_detalle: list[str] = []
            if errores:
                partes_detalle.append("Errores: " + "; ".join(errores))
            if observaciones:
                partes_detalle.append("Observaciones: " + "; ".join(observaciones))
            detalle_txt = (
                " (" + " | ".join(partes_detalle) + ")"
                if partes_detalle
                else ""
            )
            raise ErrorComprobanteRechazadoARCA(
                f"ARCA rechazo o no otorgo CAE para {tipo_comprobante.value} "
                f"(Resultado='{resultado}'){detalle_txt}.",
                resultado=resultado,
                errores=errores,
                observaciones=observaciones,
            )

        try:
            vencimiento_cae = datetime.strptime(cae_vto_str, "%Y%m%d").date()
        except ValueError as exc:
            raise ErrorComunicacionARCA(
                f"Fecha de vencimiento de CAE invalida devuelta por ARCA: '{cae_vto_str}'."
            ) from exc

        return ComprobanteEmitidoARCA(
            tipo_comprobante=tipo_comprobante,
            punto_venta=punto_venta,
            numero_comprobante=numero_comprobante,
            cae=cae,
            vencimiento_cae=vencimiento_cae,
            importe_total=importe_total.quantize(_CUANTIZACION_MONEDA),
            importe_neto=importe_neto.quantize(_CUANTIZACION_MONEDA),
            importe_iva=importe_iva.quantize(_CUANTIZACION_MONEDA),
            emitido_en=_ahora_buenos_aires(),
            doc_tipo=doc_tipo,
            doc_nro=doc_nro,
            comprobante_asociado=comprobante_asociado,
            observaciones=observaciones,
        )

    def _cargar_ta_cache_archivo(self, servicio: str) -> CredencialesWSAA | None:
        """Lee el Ticket de Acceso en cache local si existe y pertenece al servicio solicitado."""
        if self._ruta_cache_ta is None or not self._ruta_cache_ta.exists():
            return None
        try:
            contenido = json.loads(
                self._ruta_cache_ta.read_text(encoding="utf-8")
            )
            datos_srv = contenido.get(servicio)
            if not isinstance(datos_srv, dict):
                return None
            return CredencialesWSAA(
                token=str(datos_srv["token"]),
                sign=str(datos_srv["sign"]),
                generado_en=datetime.fromisoformat(
                    str(datos_srv["generado_en"])
                ).astimezone(ZONA_HORARIA),
                expira_en=datetime.fromisoformat(
                    str(datos_srv["expira_en"])
                ).astimezone(ZONA_HORARIA),
            )
        except Exception:
            return None

    def _guardar_ta_cache_archivo(
        self, servicio: str, credenciales: CredencialesWSAA
    ) -> None:
        """Persiste el Ticket de Acceso vigente en la ruta local fuera del repositorio si fue configurada."""
        if self._ruta_cache_ta is None:
            return
        try:
            self._ruta_cache_ta.parent.mkdir(parents=True, exist_ok=True)
            contenido: dict[str, dict[str, str]] = {}
            if self._ruta_cache_ta.exists():
                try:
                    leido = json.loads(
                        self._ruta_cache_ta.read_text(encoding="utf-8")
                    )
                    if isinstance(leido, dict):
                        contenido = leido
                except Exception:
                    contenido = {}
            contenido[servicio] = {
                "token": credenciales.token,
                "sign": credenciales.sign,
                "generado_en": credenciales.generado_en.isoformat(),
                "expira_en": credenciales.expira_en.isoformat(),
            }
            self._ruta_cache_ta.write_text(
                json.dumps(contenido, indent=2), encoding="utf-8"
            )
        except Exception:
            logger.warning(
                "No se pudo escribir el archivo de cache del Ticket de Acceso en '%s'.",
                self._ruta_cache_ta,
            )
