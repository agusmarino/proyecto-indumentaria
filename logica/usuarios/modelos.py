"""Modelos de dominio, roles y permisos de la parte Usuarios (Secciones 2, 5 y 6.13)."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from logica.usuarios.errores import ErrorDatosUsuarioInvalidos


class RolUsuario(StrEnum):
    """Roles de actor definidos en el sistema (Seccion 2 de casos-de-uso.md)."""

    ADMINISTRADOR = "administrador"
    VENDEDOR = "vendedor"

    @classmethod
    def desde_valor(cls, valor: "RolUsuario | str") -> "RolUsuario":
        """Convierte una cadena o RolUsuario en una instancia valida de RolUsuario."""
        if isinstance(valor, cls):
            return valor
        if isinstance(valor, str):
            limpio = valor.strip().lower()
            for miembro in cls:
                if miembro.value == limpio:
                    return miembro
        raise ErrorDatosUsuarioInvalidos(
            f"Rol de usuario invalido: '{valor}'. Valores permitidos: 'administrador', 'vendedor'."
        )


class Permiso(StrEnum):
    """Permisos asociados a los casos de uso del sistema (Seccion 5 de casos-de-uso.md)."""

    # Casos de uso iniciados por Vendedor (y Administrador por generalizacion)
    CONSULTAR_CATALOGO = "consultar_catalogo"
    ABRIR_CAJA = "abrir_caja"
    CERRAR_CAJA = "cerrar_caja"
    REALIZAR_VENTA = "realizar_venta"
    REALIZAR_CAMBIO = "realizar_cambio"

    # Casos de uso exclusivos de Administrador
    IMPORTAR_COLECCION = "importar_coleccion"
    GESTIONAR_PRODUCTOS = "gestionar_productos"
    REGISTRAR_RECEPCION = "registrar_recepcion"
    AJUSTAR_STOCK = "ajustar_stock"
    ANULAR_VENTA = "anular_venta"
    GESTIONAR_PROMOCIONES = "gestionar_promociones"
    CONSULTAR_INFORMES = "consultar_informes"
    GESTIONAR_USUARIOS = "gestionar_usuarios"
    CONFIGURAR_ARCA = "configurar_arca"


PERMISOS_VENDEDOR: frozenset[Permiso] = frozenset(
    {
        Permiso.CONSULTAR_CATALOGO,
        Permiso.ABRIR_CAJA,
        Permiso.CERRAR_CAJA,
        Permiso.REALIZAR_VENTA,
        Permiso.REALIZAR_CAMBIO,
    }
)

# El Administrador generaliza al Vendedor: posee todos los permisos del Vendedor mas los propios.
PERMISOS_ADMINISTRADOR: frozenset[Permiso] = frozenset(Permiso)

PERMISOS_POR_ROL: dict[RolUsuario, frozenset[Permiso]] = {
    RolUsuario.VENDEDOR: PERMISOS_VENDEDOR,
    RolUsuario.ADMINISTRADOR: PERMISOS_ADMINISTRADOR,
}


@dataclass(frozen=True)
class DatosUsuario:
    """Representacion inmutable de un usuario del sistema sin exponer su hash de clave."""

    id: UUID
    identificador: str
    nombre: str
    rol: RolUsuario
    activo: bool
    creado_en: datetime
