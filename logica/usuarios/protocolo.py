"""Protocolos de la parte Usuarios de la Logica de negocio (Tabla 2.3 y CU 6.13)."""

from typing import Protocol, runtime_checkable
from uuid import UUID

from logica.usuarios.modelos import DatosUsuario, Permiso, RolUsuario


@runtime_checkable
class GestionUsuarios(Protocol):
    """Interfaz provista por Usuarios y requerida por Interfaz de usuario y las demas partes."""

    def autenticar(self, identificador: str, clave: str) -> DatosUsuario:
        """Autentica un usuario activo mediante su identificador y clave."""
        ...

    def obtener_usuario_autenticado(self, usuario_id: UUID) -> DatosUsuario:
        """Verifica que el usuario exista y siga activo (precondicion de los casos de uso)."""
        ...

    def tiene_permiso(
        self, rol_o_usuario: RolUsuario | DatosUsuario | str, permiso: Permiso
    ) -> bool:
        """Indica si el rol o usuario provisto cuenta con el permiso indicado."""
        ...

    def exigir_permiso(self, actor_id: UUID, permiso: Permiso) -> DatosUsuario:
        """Verifica que el usuario exista, este activo y posea el permiso solicitado."""
        ...

    def exigir_rol(
        self, actor_id: UUID, rol_requerido: RolUsuario | str
    ) -> DatosUsuario:
        """Verifica que el usuario exista, este activo y cumpla el rol requerido."""
        ...

    def listar_usuarios(self, actor_id: UUID) -> list[DatosUsuario]:
        """Lista todos los usuarios registrados (requiere rol Administrador)."""
        ...

    def crear_usuario(
        self,
        identificador: str,
        nombre: str,
        clave: str,
        rol: RolUsuario | str,
        *,
        actor_id: UUID | None = None,
    ) -> DatosUsuario:
        """Da de alta un nuevo usuario con su rol y clave con hash y sal."""
        ...

    def modificar_usuario(
        self,
        usuario_id: UUID,
        *,
        actor_id: UUID,
        nombre: str | None = None,
        rol: RolUsuario | str | None = None,
        nueva_clave: str | None = None,
    ) -> DatosUsuario:
        """Modifica nombre, rol y/o clave de un usuario existente."""
        ...

    def desactivar_usuario(
        self,
        usuario_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosUsuario:
        """Desactiva un usuario conservando su historial, sin permitir desactivar al ultimo Administrador."""
        ...

    def reactivar_usuario(
        self,
        usuario_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosUsuario:
        """Reactiva un usuario previamente desactivado."""
        ...

    def existe_administrador(self) -> bool:
        """Indica si existe al menos un usuario con rol Administrador registrado."""
        ...

