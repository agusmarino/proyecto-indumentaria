"""Excepciones de dominio de la parte Informes (CU 6.12 Consultar informes de ventas)."""


class ErrorInformes(Exception):
    """Excepcion base para los errores de negocio de la parte Informes."""


class ErrorDatosInformeInvalidos(ErrorInformes):
    """Se lanza cuando los parametros del periodo o filtros del informe son invalidos."""


class ErrorJornadaInformeNoEncontrada(ErrorInformes):
    """Se lanza cuando se solicita el informe de una jornada de caja inexistente."""
