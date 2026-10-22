"""Excepciones de dominio de la parte Caja de la Logica de negocio (CU 6.3 y 6.4)."""


class ErrorCaja(Exception):
    """Excepcion base de la parte Caja."""


class ErrorCajaYaAbierta(ErrorCaja):
    """Se lanza cuando se intenta abrir la caja existiendo ya una jornada abierta (CU 6.3 Extension 2a)."""


class ErrorCajaCerrada(ErrorCaja):
    """Se lanza cuando una operacion requiere una caja abierta y no existe ninguna (CU 6.4 Precondicion)."""


class ErrorOperacionEnCurso(ErrorCaja):
    """Se lanza cuando se intenta cerrar la caja con una venta o cambio en curso (CU 6.4 Extension 1a)."""


class ErrorDatosCajaInvalidos(ErrorCaja):
    """Se lanza cuando el monto inicial, los montos contados o el medio de pago son invalidos."""
