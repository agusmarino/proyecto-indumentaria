"""Configuracion de modo de base de datos, ARCA y parametros generales."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
import os
from pathlib import Path
import shutil
import sys
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ZONA_HORARIA = ZoneInfo("America/Argentina/Buenos_Aires")
NOMBRE_CARPETA_DATOS = "SistemaIndumentaria"
VERSION_APLICACION = "0.1.2"

ENTORNO_ARCA_HOMOLOGACION = "homologacion"
ENTORNO_ARCA_PRODUCCION = "produccion"
URL_WSAA_HOMOLOGACION = "https://wsaahomo.afip.gov.ar/ws/services/LoginCms"
URL_WSFEV1_HOMOLOGACION = "https://wswhomo.afip.gov.ar/wsfev1/service.asmx"
URL_WSAA_PRODUCCION = "https://wsaa.afip.gov.ar/ws/services/LoginCms"
URL_WSFEV1_PRODUCCION = "https://servicios1.afip.gov.ar/wsfev1/service.asmx"


class ModoBaseDatos(StrEnum):
    """Modos posibles de operacion para el acceso a datos."""

    LOCAL = "local"
    NUBE = "nube"


class ModoImpresion(StrEnum):
    """Modos posibles de transporte para la impresora termica."""

    SIMULACION = "simulacion"
    WINDOWS = "windows"
    USB = "usb"
    RED = "red"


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
    arca_habilitar_produccion: bool = False
    arca_url_wsaa: str = URL_WSAA_HOMOLOGACION
    arca_url_wsfev1: str = URL_WSFEV1_HOMOLOGACION
    arca_monto_tope_sin_identificar: Decimal | None = None
    comercio_nombre: str = "TIENDA DE INDUMENTARIA"
    comercio_razon_social: str = "Tienda de Indumentaria S.R.L."
    comercio_cuit: str = "30-00000000-0"
    comercio_domicilio: str = "Local Comercial"
    comercio_condicion_iva: str = "IVA Responsable Inscripto"
    comercio_ingresos_brutos: str = ""
    comercio_inicio_actividades: str = ""
    comercio_leyenda_pie: str = (
        "Gracias por su compra - Cambios con etiqueta y comprobante"
    )
    impresora_modo: ModoImpresion = ModoImpresion.SIMULACION
    impresora_windows_nombre: str | None = None
    impresora_usb_id_vendor: int | None = None
    impresora_usb_id_product: int | None = None
    impresora_usb_in_ep: int = 0x82
    impresora_usb_out_ep: int = 0x01
    impresora_red_host: str | None = None
    impresora_red_puerto: int = 9100
    impresora_red_timeout: float = 5.0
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


def copiar_certificado_a_directorio_datos(
    ruta_origen: Path | str,
    nombre_destino: str | None = None,
) -> Path:
    """Copia un certificado (.crt) o clave privada (.key) al directorio de certificados del sistema.

    Devuelve la ruta absoluta final del archivo copiado dentro de
    %ProgramData%\\SistemaIndumentaria\\certificados\\.
    """
    origen = Path(ruta_origen).resolve()
    if not origen.is_file():
        raise FileNotFoundError(
            f"No se encontro el archivo de certificado o clave en '{ruta_origen}'."
        )

    dir_certificados = obtener_directorio_datos_aplicacion() / "certificados"
    dir_certificados.mkdir(parents=True, exist_ok=True)

    nombre = nombre_destino.strip() if nombre_destino else origen.name
    destino = dir_certificados / nombre

    if origen != destino.resolve():
        shutil.copyfile(origen, destino)

    return destino


def guardar_valores_env(
    nuevos_valores: dict[str, str],
    ruta_env: Path | str | None = None,
) -> Path:
    """Actualiza o agrega variables en el archivo .env conservando comentarios y formato previo.

    Tambien actualiza os.environ para que las funciones del proceso reflejen los cambios inmediatamente.
    """
    if ruta_env is not None:
        destino = Path(ruta_env)
    else:
        destino = (
            resolver_ruta_env_por_defecto()
            or obtener_directorio_datos_aplicacion() / ".env"
        )

    destino.parent.mkdir(parents=True, exist_ok=True)

    lineas_existentes: list[str] = []
    if destino.is_file():
        lineas_existentes = destino.read_text(encoding="utf-8-sig").splitlines()

    claves_pendientes = set(nuevos_valores.keys())
    nuevas_lineas: list[str] = []

    for linea in lineas_existentes:
        linea_strip = linea.strip()
        if linea_strip and not linea_strip.startswith("#") and "=" in linea:
            clave = linea.split("=", 1)[0].strip()
            if clave in nuevos_valores:
                valor_nuevo = nuevos_valores[clave]
                nuevas_lineas.append(f"{clave}={valor_nuevo}")
                claves_pendientes.discard(clave)
                continue
        nuevas_lineas.append(linea)

    if claves_pendientes:
        if nuevas_lineas and nuevas_lineas[-1].strip() != "":
            nuevas_lineas.append("")
        for clave in sorted(claves_pendientes):
            nuevas_lineas.append(f"{clave}={nuevos_valores[clave]}")

    contenido_final = "\n".join(nuevas_lineas) + "\n"
    destino.write_text(contenido_final, encoding="utf-8")

    # Reflejar inmediatamente en el entorno del proceso actual
    for clave, valor in nuevos_valores.items():
        os.environ[clave] = valor

    return destino


def cargar_configuracion(
    ruta_env: Path | str | None = None,
    override: bool = False,
) -> Configuracion:
    """Carga la configuracion desde variables de entorno o archivo .env."""
    if ruta_env is not None:
        load_dotenv(dotenv_path=ruta_env, override=override)
    else:
        ruta_detectada = resolver_ruta_env_por_defecto()
        if ruta_detectada is not None:
            load_dotenv(dotenv_path=ruta_detectada, override=override)
        else:
            load_dotenv(override=override)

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

    arca_habilitar_produccion = os.getenv(
        "ARCA_HABILITAR_PRODUCCION", ""
    ).strip().lower() in {"1", "true", "si", "yes"}
    arca_entorno = (
        os.getenv("ARCA_ENTORNO", ENTORNO_ARCA_HOMOLOGACION).strip().lower()
        or ENTORNO_ARCA_HOMOLOGACION
    )
    if arca_entorno not in {ENTORNO_ARCA_HOMOLOGACION, ENTORNO_ARCA_PRODUCCION}:
        raise ValueError(
            f"Entorno de ARCA no permitido: '{arca_entorno}'. "
            f"Solo se admite '{ENTORNO_ARCA_HOMOLOGACION}' o '{ENTORNO_ARCA_PRODUCCION}'."
        )
    if arca_entorno == ENTORNO_ARCA_PRODUCCION and not arca_habilitar_produccion:
        raise ValueError(
            f"Entorno de ARCA no permitido: '{arca_entorno}'. "
            f"Solo se admite '{ENTORNO_ARCA_HOMOLOGACION}' salvo habilitacion explicita (ARCA_HABILITAR_PRODUCCION=true)."
        )

    url_wsaa_defecto = (
        URL_WSAA_PRODUCCION
        if arca_entorno == ENTORNO_ARCA_PRODUCCION
        else URL_WSAA_HOMOLOGACION
    )
    url_wsfev1_defecto = (
        URL_WSFEV1_PRODUCCION
        if arca_entorno == ENTORNO_ARCA_PRODUCCION
        else URL_WSFEV1_HOMOLOGACION
    )
    arca_url_wsaa = (
        os.getenv("ARCA_URL_WSAA", url_wsaa_defecto).strip()
        or url_wsaa_defecto
    )
    arca_url_wsfev1 = (
        os.getenv("ARCA_URL_WSFEV1", url_wsfev1_defecto).strip()
        or url_wsfev1_defecto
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
    comercio_ingresos_brutos = os.getenv("COMERCIO_INGRESOS_BRUTOS", "").strip()
    comercio_inicio_actividades = os.getenv(
        "COMERCIO_INICIO_ACTIVIDADES", ""
    ).strip()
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

    windows_nombre_raw = os.getenv("IMPRESORA_WINDOWS_NOMBRE", "").strip()
    impresora_windows_nombre = windows_nombre_raw if windows_nombre_raw else None

    red_host_raw = os.getenv("IMPRESORA_RED_HOST", "").strip()
    impresora_red_host = red_host_raw if red_host_raw else None

    red_puerto_raw = os.getenv("IMPRESORA_RED_PUERTO", "").strip()
    impresora_red_puerto = 9100
    if red_puerto_raw:
        try:
            impresora_red_puerto = int(red_puerto_raw)
        except ValueError as exc:
            raise ValueError(
                f"El valor de IMPRESORA_RED_PUERTO no es un entero valido: '{red_puerto_raw}'."
            ) from exc
        if not 1 <= impresora_red_puerto <= 65535:
            raise ValueError(
                "El valor de IMPRESORA_RED_PUERTO debe estar entre 1 y 65535."
            )

    red_timeout_raw = os.getenv("IMPRESORA_RED_TIMEOUT", "").strip()
    impresora_red_timeout = 5.0
    if red_timeout_raw:
        try:
            impresora_red_timeout = float(red_timeout_raw)
        except ValueError as exc:
            raise ValueError(
                f"El valor de IMPRESORA_RED_TIMEOUT no es un numero valido: '{red_timeout_raw}'."
            ) from exc
        if impresora_red_timeout <= 0:
            raise ValueError(
                "El valor de IMPRESORA_RED_TIMEOUT debe ser mayor a 0."
            )

    modo_impresion_raw = os.getenv("IMPRESORA_MODO", "").strip().lower()
    if modo_impresion_raw:
        try:
            impresora_modo = ModoImpresion(modo_impresion_raw)
        except ValueError as exc:
            raise ValueError(
                f"Modo de impresion invalido: '{modo_impresion_raw}'. "
                f"Valores permitidos: {[m.value for m in ModoImpresion]}"
            ) from exc
    elif impresora_windows_nombre is not None:
        impresora_modo = ModoImpresion.WINDOWS
    elif impresora_red_host is not None:
        impresora_modo = ModoImpresion.RED
    elif (
        impresora_usb_id_vendor is not None
        and impresora_usb_id_product is not None
    ):
        impresora_modo = ModoImpresion.USB
    else:
        impresora_modo = ModoImpresion.SIMULACION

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
        arca_habilitar_produccion=arca_habilitar_produccion,
        arca_url_wsaa=arca_url_wsaa,
        arca_url_wsfev1=arca_url_wsfev1,
        arca_monto_tope_sin_identificar=arca_monto_tope_sin_identificar,
        comercio_nombre=comercio_nombre,
        comercio_razon_social=comercio_razon_social,
        comercio_cuit=comercio_cuit,
        comercio_domicilio=comercio_domicilio,
        comercio_condicion_iva=comercio_condicion_iva,
        comercio_ingresos_brutos=comercio_ingresos_brutos,
        comercio_inicio_actividades=comercio_inicio_actividades,
        comercio_leyenda_pie=comercio_leyenda_pie,
        impresora_modo=impresora_modo,
        impresora_windows_nombre=impresora_windows_nombre,
        impresora_usb_id_vendor=impresora_usb_id_vendor,
        impresora_usb_id_product=impresora_usb_id_product,
        impresora_usb_in_ep=impresora_usb_in_ep,
        impresora_usb_out_ep=impresora_usb_out_ep,
        impresora_red_host=impresora_red_host,
        impresora_red_puerto=impresora_red_puerto,
        impresora_red_timeout=impresora_red_timeout,
        impresora_ancho_columnas=impresora_ancho_columnas,
    )
