"""Parte Usuarios de la Logica de negocio (CU 6.13)."""

from logica.usuarios.errores import (
    ErrorAutenticacion,
    ErrorDatosUsuarioInvalidos,
    ErrorIdentificadorDuplicado,
    ErrorPermisoDenegado,
    ErrorUltimoAdministrador,
    ErrorUsuarioNoEncontrado,
    ErrorUsuarios,
)
from logica.usuarios.modelos import (
    PERMISOS_ADMINISTRADOR,
    PERMISOS_POR_ROL,
    PERMISOS_VENDEDOR,
    DatosUsuario,
    Permiso,
    RolUsuario,
)
from logica.usuarios.protocolo import GestionUsuarios
from logica.usuarios.seguridad import generar_hash_clave, verificar_clave
from logica.usuarios.servicio import ServicioUsuarios

__all__ = [
    "DatosUsuario",
    "ErrorAutenticacion",
    "ErrorDatosUsuarioInvalidos",
    "ErrorIdentificadorDuplicado",
    "ErrorPermisoDenegado",
    "ErrorUltimoAdministrador",
    "ErrorUsuarioNoEncontrado",
    "ErrorUsuarios",
    "GestionUsuarios",
    "PERMISOS_ADMINISTRADOR",
    "PERMISOS_POR_ROL",
    "PERMISOS_VENDEDOR",
    "Permiso",
    "RolUsuario",
    "ServicioUsuarios",
    "generar_hash_clave",
    "verificar_clave",
]

