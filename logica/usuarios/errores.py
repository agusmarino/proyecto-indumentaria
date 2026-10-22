"""Excepciones de dominio para la parte Usuarios de la Logica de negocio (CU 6.13)."""


class ErrorUsuarios(Exception):
    """Excepcion base para los errores de la parte Usuarios."""


class ErrorAutenticacion(ErrorUsuarios):
    """Se lanza cuando las credenciales son invalidas o el usuario no esta autenticado/activo."""


class ErrorPermisoDenegado(ErrorUsuarios):
    """Se lanza cuando un usuario autenticado no posee el rol o permiso requerido."""


class ErrorDatosUsuarioInvalidos(ErrorUsuarios):
    """Se lanza cuando los datos provistos para crear o modificar un usuario son invalidos."""


class ErrorUsuarioNoEncontrado(ErrorUsuarios):
    """Se lanza cuando el usuario buscado por ID no existe en la base de datos."""


class ErrorIdentificadorDuplicado(ErrorUsuarios):
    """Se lanza cuando se intenta registrar un identificador de acceso que ya existe (Extension 3a)."""


class ErrorUltimoAdministrador(ErrorUsuarios):
    """Se lanza al intentar desactivar o quitar el rol al ultimo Administrador activo (Extension 3b)."""
