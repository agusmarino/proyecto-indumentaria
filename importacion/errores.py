"""Excepciones del componente Importacion de archivos (CU 6.6)."""


class ErrorImportacion(Exception):
    """Excepcion base del componente Importacion de archivos."""


class ErrorFormatoArchivoInvalido(ErrorImportacion):
    """Se lanza cuando el archivo no existe, esta vacio o tiene un formato invalido (Extension 2a)."""
