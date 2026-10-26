"""Configuracion de modo de base de datos, ARCA y parametros generales."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ZONA_HORARIA = ZoneInfo("America/Argentina/Buenos_Aires")
NOMBRE_CARPETA_DATOS = "SistemaIndumentaria"

ENTORNO_ARCA_HOMOLOGACION = "homologacion"
URL_WSAA_HOMOLOGACION = "https://wsaahomo.afip.gov.ar/ws/services/LoginCms"
URL_WSFEV1_HOMOLOGACION = "https://wswhomo.afip.gov.ar/wsfev1/service.asmx"


class ModoBaseDatos(StrEnum):
    """Modos posibles de operacion para el acceso a datos."""

    LOCAL = "local"
    NUBE = "nube"


@dataclass(frozen=True)
class Configuracion:
    """Parametros de configuracion del sistema."""

    modo_bd: ModoBaseDatos
    url_bd_local: str
    url_bd_nube: str | None = None
    nivel_log: str = "INFO"
    arca_cuit: str | None = None
    arca_punto_venta: int | None = None
    arca_ruta_certificado: Path | None = None
    arca_ruta_clave_privada: Path | None = None
    arca_entorno: str = ENTORNO_ARCA_HOMOLOGACION
    arca_url_wsaa: str = URL_WSAA_HOMOLOGACION
    arca_url_wsfev1: str = URL_WSFEV1_HOMOLOGACION
    arca_monto_tope_sin_identificar: Decimal | None = None
    comercio_nombre: str = "TIENDA DE INDUMENTARIA"
    comercio_razon_social: str = "Tienda de Indumentaria S.R.L."
    comercio_cuit: str = "30-00000000-0"
    comercio_domicilio: str = "Local Comercial"
    comercio_condicion_iva: str = "IVA Responsable Inscripto"
    comercio_leyenda_pie: str = (
        "Gracias por su compra - Cambios con etiqueta y comprobante"
    )
    impresora_usb_id_vendor: int | None = None
    impresora_usb_id_product: int | None = None
    impresora_usb_in_ep: int = 0x82
    impresora_usb_out_ep: int = 0x01
    impresora_ancho_columnas: int = 48


def _parsear_entero_usb(valor_raw: str, nombre_variable: str) -> int:
    """Convierte un identificador o endpoint USB en formato decimal o hexadecimal (0x...)."""
    limpio = valor_raw.strip()
    try:
        return int(limpio, 0)
    except ValueError as exc:
        raise ValueError(
            f"El valor de {nombre_variable} no es un entero o hexadecimal valido: '{valor_raw}'."
        ) from exc


def obtener_directorio_datos_aplicacion() -> Path:
    """Devuelve el directorio de datos de la aplicacion (%ProgramData%\\SistemaIndumentaria en Windows)."""
    dir_explicito = os.getenv("INDUMENTARIA_DATOS_DIR", "").strip()
    if dir_explicito:
        return Path(dir_explicito)

    program_data = os.getenv("PROGRAMDATA", "").strip()
    if program_data and (
        os.name == "nt" or sys.platform == "win32" or getattr(sys, "frozen", False)
    ):
        return Path(program_data) / NOMBRE_CARPETA_DATOS

    if os.name == "nt" or sys.platform == "win32":
        return Path(r"C:\ProgramData") / NOMBRE_CARPETA_DATOS

    return Path.cwd()


def resolver_ruta_env_por_defecto() -> Path | None:
    """Resuelve la ruta del archivo .env buscando en variable explicita, cwd, directorio de datos o junto al .exe."""
    ruta_explicita = os.getenv("INDUMENTARIA_RUTA_ENV", "").strip()
    if ruta_explicita:
        return Path(ruta_explicita)

    candidatos: list[Path] = [
        Path.cwd() / ".env",
        obtener_directorio_datos_aplicacion() / ".env",
    ]
    if getattr(sys, "frozen", False):
        candidatos.append(Path(sys.executable).resolve().parent / ".env")

    for candidato in candidatos:
        if candidato.is_file():
            return candidato
    return None


def _resolver_ruta_archivo_config(valor_raw: str) -> Path | None:
    """Resuelve una ruta configurada en .env (relativa al directorio de datos si existe alli)."""
    limpio = valor_raw.strip()
    if not limpio:
        return None
    ruta = Path(limpio)
    if not ruta.is_absolute() and not ruta.exists():
        en_datos = obtener_directorio_datos_aplicacion() / ruta
        if en_datos.exists():
            return en_datos
    return ruta


def cargar_configuracion(ruta_env: Path | str | None = None) -> Configuracion:
    """Carga la configuracion desde variables de entorno o archivo .env."""
    if ruta_env is not None:
        load_dotenv(dotenv_path=ruta_env, override=False)
    else:
        ruta_detectada = resolver_ruta_env_por_defecto()
        if ruta_detectada is not None:
            load_dotenv(dotenv_path=ruta_detectada, override=False)
        else:
            load_dotenv(override=False)

    valor_modo = os.getenv("MODO_BD", ModoBaseDatos.LOCAL.value).strip().lower()
    try:
        modo_bd = ModoBaseDatos(valor_modo)
    except ValueError as exc:
        raise ValueError(
            f"Modo de base de datos invalido: '{valor_modo}'. "
            f"Valores permitidos: {[m.value for m in ModoBaseDatos]}"
        ) from exc

    url_bd_local = os.getenv("URL_BD_LOCAL", "").strip()
    url_bd_nube_raw = os.getenv("URL_BD_NUBE", "").strip()
    url_bd_nube = url_bd_nube_raw if url_bd_nube_raw else None
    nivel_log = os.getenv("NIVEL_LOG", "INFO").strip().upper()

    arca_cuit_raw = os.getenv("ARCA_CUIT", "").strip()
    arca_cuit = arca_cuit_raw if arca_cuit_raw else None

    arca_pto_vta_raw = os.getenv("ARCA_PUNTO_VENTA", "").strip()
    arca_punto_venta: int | None = None
    if arca_pto_vta_raw:
        try:
            arca_punto_venta = int(arca_pto_vta_raw)
        except ValueError as exc:
            raise ValueError(
                f"El valor de ARCA_PUNTO_VENTA no es un entero valido: '{arca_pto_vta_raw}'."
            ) from exc

    arca_cert_raw = os.getenv("ARCA_RUTA_CERTIFICADO", "").strip()
    arca_ruta_certificado = _resolver_ruta_archivo_config(arca_cert_raw)

    arca_key_raw = os.getenv("ARCA_RUTA_CLAVE_PRIVADA", "").strip()
    arca_ruta_clave_privada = _resolver_ruta_archivo_config(arca_key_raw)

    arca_entorno = (
        os.getenv("ARCA_ENTORNO", ENTORNO_ARCA_HOMOLOGACION).strip().lower()
        or ENTORNO_ARCA_HOMOLOGACION
    )
    if arca_entorno != ENTORNO_ARCA_HOMOLOGACION:
        raise ValueError(
            f"Entorno de ARCA no permitido: '{arca_entorno}'. "
            f"Solo se admite '{ENTORNO_ARCA_HOMOLOGACION}'."
        )

    arca_url_wsaa = (
        os.getenv("ARCA_URL_WSAA", URL_WSAA_HOMOLOGACION).strip()
        or URL_WSAA_HOMOLOGACION
    )
    arca_url_wsfev1 = (
        os.getenv("ARCA_URL_WSFEV1", URL_WSFEV1_HOMOLOGACION).strip()
        or URL_WSFEV1_HOMOLOGACION
    )

    arca_tope_raw = os.getenv("ARCA_MONTO_TOPE_SIN_IDENTIFICAR", "").strip()
    arca_monto_tope_sin_identificar: Decimal | None = None
    if arca_tope_raw:
        try:
            arca_monto_tope_sin_identificar = Decimal(arca_tope_raw)
        except InvalidOperation as exc:
            raise ValueError(
                "El valor de ARCA_MONTO_TOPE_SIN_IDENTIFICAR no es un Decimal valido: "
                f"'{arca_tope_raw}'."
            ) from exc

    comercio_nombre = (
        os.getenv("COMERCIO_NOMBRE", "").strip() or "TIENDA DE INDUMENTARIA"
    )
    comercio_razon_social = (
        os.getenv("COMERCIO_RAZON_SOCIAL", "").strip()
        or "Tienda de Indumentaria S.R.L."
    )
    comercio_cuit = (
        os.getenv("COMERCIO_CUIT", "").strip()
        or arca_cuit
        or "30-00000000-0"
    )
    comercio_domicilio = (
        os.getenv("COMERCIO_DOMICILIO", "").strip() or "Local Comercial"
    )
    comercio_condicion_iva = (
        os.getenv("COMERCIO_CONDICION_IVA", "").strip()
        or "IVA Responsable Inscripto"
    )
    comercio_leyenda_pie = (
        os.getenv("COMERCIO_LEYENDA_PIE", "").strip()
        or "Gracias por su compra - Cambios con etiqueta y comprobante"
    )

    vendor_raw = os.getenv("IMPRESORA_USB_ID_VENDOR", "").strip()
    impresora_usb_id_vendor = (
        _parsear_entero_usb(vendor_raw, "IMPRESORA_USB_ID_VENDOR")
        if vendor_raw
        else None
    )

    product_raw = os.getenv("IMPRESORA_USB_ID_PRODUCT", "").strip()
    impresora_usb_id_product = (
        _parsear_entero_usb(product_raw, "IMPRESORA_USB_ID_PRODUCT")
        if product_raw
        else None
    )

    in_ep_raw = os.getenv("IMPRESORA_USB_IN_EP", "").strip()
    impresora_usb_in_ep = (
        _parsear_entero_usb(in_ep_raw, "IMPRESORA_USB_IN_EP")
        if in_ep_raw
        else 0x82
    )

    out_ep_raw = os.getenv("IMPRESORA_USB_OUT_EP", "").strip()
    impresora_usb_out_ep = (
        _parsear_entero_usb(out_ep_raw, "IMPRESORA_USB_OUT_EP")
        if out_ep_raw
        else 0x01
    )

    ancho_raw = os.getenv("IMPRESORA_ANCHO_COLUMNAS", "").strip()
    impresora_ancho_columnas = 48
    if ancho_raw:
        try:
            impresora_ancho_columnas = int(ancho_raw)
        except ValueError as exc:
            raise ValueError(
                f"El valor de IMPRESORA_ANCHO_COLUMNAS no es un entero valido: '{ancho_raw}'."
            ) from exc
        if impresora_ancho_columnas < 24:
            raise ValueError(
                "El valor de IMPRESORA_ANCHO_COLUMNAS debe ser al menos 24."
            )

    return Configuracion(
        modo_bd=modo_bd,
        url_bd_local=url_bd_local,
        url_bd_nube=url_bd_nube,
        nivel_log=nivel_log,
        arca_cuit=arca_cuit,
        arca_punto_venta=arca_punto_venta,
        arca_ruta_certificado=arca_ruta_certificado,
        arca_ruta_clave_privada=arca_ruta_clave_privada,
        arca_entorno=arca_entorno,
        arca_url_wsaa=arca_url_wsaa,
        arca_url_wsfev1=arca_url_wsfev1,
        arca_monto_tope_sin_identificar=arca_monto_tope_sin_identificar,
        comercio_nombre=comercio_nombre,
        comercio_razon_social=comercio_razon_social,
        comercio_cuit=comercio_cuit,
        comercio_domicilio=comercio_domicilio,
        comercio_condicion_iva=comercio_condicion_iva,
        comercio_leyenda_pie=comercio_leyenda_pie,
        impresora_usb_id_vendor=impresora_usb_id_vendor,
        impresora_usb_id_product=impresora_usb_id_product,
        impresora_usb_in_ep=impresora_usb_in_ep,
        impresora_usb_out_ep=impresora_usb_out_ep,
        impresora_ancho_columnas=impresora_ancho_columnas,
    )
