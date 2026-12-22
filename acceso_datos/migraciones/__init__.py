"""Utilidades para ejecutar las migraciones de Alembic programaticamente."""

import logging
from pathlib import Path
import re
import sys
import time

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

logger = logging.getLogger("indumentaria.acceso_datos.migraciones")

_PATRON_NOMBRE_BD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def obtener_ruta_migraciones() -> Path:
    """Devuelve el directorio de migraciones (en codigo fuente o dentro del bundle PyInstaller)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        ruta_bundle = Path(sys._MEIPASS) / "acceso_datos" / "migraciones"
        if ruta_bundle.exists():
            return ruta_bundle
    return Path(__file__).resolve().parent


RUTA_MIGRACIONES = obtener_ruta_migraciones()


def construir_config_alembic(url_bd: str) -> Config:
    """Construye un objeto Config de Alembic apuntando a la URL de base de datos indicada."""
    if not url_bd or not url_bd.strip():
        raise ValueError("La URL de base de datos para migraciones no puede estar vacia.")

    cfg = Config()
    cfg.set_main_option("script_location", str(obtener_ruta_migraciones()))
    # Escapar '%' como '%%' para evitar fallos de interpolacion en el ConfigParser interno de Alembic
    cfg.set_main_option("sqlalchemy.url", url_bd.replace("%", "%%"))
    return cfg


def asegurar_base_datos_existe(
    url_bd: str,
    *,
    base_administrativa: str = "postgres",
    reintentos_conexion: int = 0,
    espera_segundos: float = 2.0,
) -> bool:
    """Verifica si la base de datos de destino existe en PostgreSQL y la crea si no existe.

    Devuelve True si la base fue creada en esta llamada, o False si ya existia.
    Si ``reintentos_conexion > 0``, reintenta ante errores transitorios de conexion
    (util inmediatamente despues de instalar o iniciar el servicio PostgreSQL en Windows).
    """
    if not url_bd or not url_bd.strip():
        raise ValueError("La URL de base de datos no puede estar vacia.")

    url_obj = make_url(url_bd.strip())
    nombre_bd = url_obj.database
    if not nombre_bd or not _PATRON_NOMBRE_BD.match(nombre_bd):
        raise ValueError(
            f"Nombre de base de datos invalido para aprovisionamiento: '{nombre_bd}'."
        )

    url_admin = url_obj.set(database=base_administrativa)
    intentos_totales = max(1, reintentos_conexion + 1)

    for intento in range(1, intentos_totales + 1):
        motor_admin = create_engine(
            url_admin,
            isolation_level="AUTOCOMMIT",
            pool_pre_ping=True,
            future=True,
        )
        try:
            with motor_admin.connect() as conexion:
                existe = conexion.scalar(
                    text("SELECT 1 FROM pg_database WHERE datname = :nombre"),
                    {"nombre": nombre_bd},
                )
                if existe:
                    logger.info("La base de datos '%s' ya existe.", nombre_bd)
                    return False

                conexion.execute(text(f'CREATE DATABASE "{nombre_bd}"'))
                logger.info("Base de datos '%s' creada exitosamente.", nombre_bd)
                return True
        except OperationalError as exc:
            if intento >= intentos_totales:
                raise
            logger.warning(
                "PostgreSQL aun no acepta conexiones (intento %d/%d): %s. Reintentando en %.1fs...",
                intento,
                intentos_totales,
                exc,
                espera_segundos,
            )
            time.sleep(espera_segundos)
        finally:
            motor_admin.dispose()

    return False


def ejecutar_migraciones(url_bd: str, revision: str = "head") -> None:
    """Aplica las migraciones de Alembic hasta la revision indicada."""
    cfg = construir_config_alembic(url_bd)
    command.upgrade(cfg, revision)


def inicializar_base_datos(
    url_bd: str,
    revision: str = "head",
    *,
    reintentos_conexion: int = 0,
    espera_segundos: float = 2.0,
) -> bool:
    """Crea la base de datos si no existe y aplica todas las migraciones hasta la revision indicada."""
    creada = asegurar_base_datos_existe(
        url_bd,
        reintentos_conexion=reintentos_conexion,
        espera_segundos=espera_segundos,
    )
    ejecutar_migraciones(url_bd, revision=revision)
    return creada


def revertir_migraciones(url_bd: str, revision: str = "base") -> None:
    """Revierte las migraciones de Alembic hasta la revision indicada."""
    cfg = construir_config_alembic(url_bd)
    command.downgrade(cfg, revision)
