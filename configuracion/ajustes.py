"""Configuracion de modo de base de datos y parametros generales."""

from dataclasses import dataclass
from enum import StrEnum
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ZONA_HORARIA = ZoneInfo("America/Argentina/Buenos_Aires")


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

    return Configuracion(
        modo_bd=modo_bd,
        url_bd_local=url_bd_local,
        url_bd_nube=url_bd_nube,
        nivel_log=nivel_log,
    )
