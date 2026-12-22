"""Configuracion del sistema de logging con zona horaria de Buenos Aires."""

from datetime import datetime
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys

from configuracion.ajustes import ZONA_HORARIA

FORMATO_REGISTRO = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


class FormateadorBuenosAires(logging.Formatter):
    """Formateador de logs que emite marcas de tiempo en hora de Buenos Aires."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        instante = datetime.fromtimestamp(record.created, tz=ZONA_HORARIA)
        if datefmt:
            return instante.strftime(datefmt)
        return instante.isoformat(timespec="seconds")


def configurar_registro(
    nivel: str = "INFO",
    nombre_logger: str = "indumentaria",
    ruta_archivo_log: Path | str | None = None,
) -> logging.Logger:
    """Inicializa y devuelve el logger principal de la aplicacion."""
    logger = logging.getLogger(nombre_logger)
    nivel_numerico = getattr(logging, nivel.upper(), logging.INFO)
    logger.setLevel(nivel_numerico)

    tiene_consola = any(
        isinstance(h, logging.StreamHandler)
        and not isinstance(h, logging.FileHandler)
        for h in logger.handlers
    )
    if not tiene_consola and sys.stderr is not None:
        manejador = logging.StreamHandler()
        manejador.setLevel(nivel_numerico)
        manejador.setFormatter(FormateadorBuenosAires(FORMATO_REGISTRO))
        logger.addHandler(manejador)

    if ruta_archivo_log is not None:
        ruta_log = Path(ruta_archivo_log).resolve()
        ruta_log.parent.mkdir(parents=True, exist_ok=True)
        ya_registrado = any(
            isinstance(h, logging.FileHandler)
            and Path(h.baseFilename).resolve() == ruta_log
            for h in logger.handlers
        )
        if not ya_registrado:
            manejador_archivo = RotatingFileHandler(
                filename=str(ruta_log),
                maxBytes=5 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            )
            manejador_archivo.setLevel(nivel_numerico)
            manejador_archivo.setFormatter(FormateadorBuenosAires(FORMATO_REGISTRO))
            logger.addHandler(manejador_archivo)

    return logger
