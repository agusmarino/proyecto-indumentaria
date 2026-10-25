"""Configuracion de modo de base de datos, ARCA y parametros generales."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ZONA_HORARIA = ZoneInfo("America/Argentina/Buenos_Aires")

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


def cargar_configuracion(ruta_env: Path | str | None = None) -> Configuracion:
    """Carga la configuracion desde variables de entorno o archivo .env."""
    if ruta_env is not None:
        load_dotenv(dotenv_path=ruta_env, override=False)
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
    arca_ruta_certificado = Path(arca_cert_raw) if arca_cert_raw else None

    arca_key_raw = os.getenv("ARCA_RUTA_CLAVE_PRIVADA", "").strip()
    arca_ruta_clave_privada = Path(arca_key_raw) if arca_key_raw else None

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
    )
