"""Excepciones de dominio de la parte Catalogo de la Logica de negocio (CU 6.5, 6.6 y 6.7)."""


class ErrorCatalogo(Exception):
    """Excepcion base de la parte Catalogo."""


class ErrorCodigoProductoDuplicado(ErrorCatalogo):
    """Se lanza al intentar dar de alta un producto cuyo codigo ya existe (Extension A2a)."""


class ErrorProductoNoEncontrado(ErrorCatalogo):
    """Se lanza cuando el codigo de producto buscado no existe o no esta disponible."""


class ErrorDatosProductoInvalidos(ErrorCatalogo):
    """Se lanza cuando faltan datos obligatorios o los precios son invalidos (Extensiones A2b y B2a)."""
