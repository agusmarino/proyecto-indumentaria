"""Configuracion del sistema de logging con zona horaria de Buenos Aires."""

from datetime import datetime
import logging

from configuracion.ajustes import ZONA_HORARIA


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
) -> logging.Logger:
    """Inicializa y devuelve el logger principal de la aplicacion."""
    logger = logging.getLogger(nombre_logger)
    nivel_numerico = getattr(logging, nivel.upper(), logging.INFO)
    logger.setLevel(nivel_numerico)

    if not logger.handlers:
        manejador = logging.StreamHandler()
        manejador.setLevel(nivel_numerico)
        formato = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
        manejador.setFormatter(FormateadorBuenosAires(formato))
        logger.addHandler(manejador)

    return logger
