"""Utilidades para ejecutar las migraciones de Alembic programaticamente."""

from pathlib import Path

from alembic import command
from alembic.config import Config

RUTA_MIGRACIONES = Path(__file__).resolve().parent


def construir_config_alembic(url_bd: str) -> Config:
    """Construye un objeto Config de Alembic apuntando a la URL de base de datos indicada."""
    if not url_bd or not url_bd.strip():
        raise ValueError("La URL de base de datos para migraciones no puede estar vacia.")

    cfg = Config()
    cfg.set_main_option("script_location", str(RUTA_MIGRACIONES))
    cfg.set_main_option("sqlalchemy.url", url_bd)
    return cfg


def ejecutar_migraciones(url_bd: str, revision: str = "head") -> None:
    """Aplica las migraciones de Alembic hasta la revision indicada."""
    cfg = construir_config_alembic(url_bd)
    command.upgrade(cfg, revision)


def revertir_migraciones(url_bd: str, revision: str = "base") -> None:
    """Revierte las migraciones de Alembic hasta la revision indicada."""
    cfg = construir_config_alembic(url_bd)
    command.downgrade(cfg, revision)
