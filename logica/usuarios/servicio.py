"""Implementacion del servicio de gestion de usuarios, autenticacion y permisos (CU 6.13)."""

import logging
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from acceso_datos import Persistencia, Usuario
from logica.usuarios.errores import (
    ErrorAutenticacion,
    ErrorDatosUsuarioInvalidos,
    ErrorIdentificadorDuplicado,
    ErrorPermisoDenegado,
    ErrorUltimoAdministrador,
    ErrorUsuarioNoEncontrado,
)
from logica.usuarios.modelos import (
    PERMISOS_POR_ROL,
    DatosUsuario,
    Permiso,
    RolUsuario,
)
from logica.usuarios.seguridad import generar_hash_clave, verificar_clave

logger = logging.getLogger("indumentaria.logica.usuarios")


def _a_datos_usuario(entidad: Usuario) -> DatosUsuario:
    """Convierte una entidad ORM ``Usuario`` en el DTO inmutable ``DatosUsuario``."""
    return DatosUsuario(
        id=entidad.id,
        identificador=entidad.identificador,
        nombre=entidad.nombre,
        rol=RolUsuario.desde_valor(entidad.rol),
        activo=entidad.activo,
        creado_en=entidad.creado_en,
    )


def _normalizar_identificador(identificador: str) -> str:
    """Limpia y valida el identificador de acceso de un usuario."""
    if not isinstance(identificador, str):
        raise ErrorDatosUsuarioInvalidos("El identificador debe ser una cadena de texto.")
    limpio = identificador.strip()
    if not limpio:
        raise ErrorDatosUsuarioInvalidos("El identificador de acceso no puede estar vacio.")
    if len(limpio) > 50:
        raise ErrorDatosUsuarioInvalidos(
            "El identificador de acceso no puede superar los 50 caracteres."
        )
    return limpio


def _normalizar_nombre(nombre: str) -> str:
    """Limpia y valida el nombre completo del usuario."""
    if not isinstance(nombre, str):
        raise ErrorDatosUsuarioInvalidos("El nombre debe ser una cadena de texto.")
    limpio = nombre.strip()
    if not limpio:
        raise ErrorDatosUsuarioInvalidos("El nombre del usuario no puede estar vacio.")
    if len(limpio) > 120:
        raise ErrorDatosUsuarioInvalidos(
            "El nombre del usuario no puede superar los 120 caracteres."
        )
    return limpio


class ServicioUsuarios:
    """Implementacion de la interfaz ``GestionUsuarios`` sobre ``Persistencia``."""

    def __init__(self, persistencia: Persistencia) -> None:
        self._persistencia = persistencia

    def autenticar(self, identificador: str, clave: str) -> DatosUsuario:
        """Autentica un usuario activo mediante su identificador y clave."""
        if not isinstance(identificador, str) or not identificador.strip():
            raise ErrorAutenticacion("Identificador o clave invalidos.")
        if not isinstance(clave, str) or not clave:
            raise ErrorAutenticacion("Identificador o clave invalidos.")

        identificador_limpio = identificador.strip()

        with self._persistencia.sesion_lectura() as sesion:
            consulta = select(Usuario).where(
                Usuario.identificador == identificador_limpio
            )
            usuario = sesion.scalar(consulta)
            if usuario is None:
                logger.warning(
                    "Intento de autenticacion fallido: identificador '%s' inexistente.",
                    identificador_limpio,
                )
                raise ErrorAutenticacion("Identificador o clave invalidos.")

            if not verificar_clave(clave, usuario.clave_hash):
                logger.warning(
                    "Intento de autenticacion fallido: clave incorrecta para '%s'.",
                    identificador_limpio,
                )
                raise ErrorAutenticacion("Identificador o clave invalidos.")

            if not usuario.activo:
                logger.warning(
                    "Intento de autenticacion rechazado: usuario '%s' desactivado.",
                    identificador_limpio,
                )
                raise ErrorAutenticacion(
                    f"El usuario '{identificador_limpio}' se encuentra desactivado."
                )

            datos = _a_datos_usuario(usuario)

        logger.info(
            "Usuario '%s' (rol=%s) autenticado exitosamente.",
            datos.identificador,
            datos.rol.value,
        )
        return datos

    def obtener_usuario_autenticado(self, usuario_id: UUID) -> DatosUsuario:
        """Verifica que el usuario exista y siga activo (precondicion de los demas casos de uso)."""
        if not isinstance(usuario_id, UUID):
            raise ErrorAutenticacion("Se requiere un usuario autenticado valido.")

        with self._persistencia.sesion_lectura() as sesion:
            usuario = sesion.get(Usuario, usuario_id)
            if usuario is None:
                raise ErrorAutenticacion("El usuario autenticado no existe.")
            if not usuario.activo:
                raise ErrorAutenticacion(
                    f"El usuario '{usuario.identificador}' se encuentra desactivado."
                )
            return _a_datos_usuario(usuario)

    def tiene_permiso(
        self, rol_o_usuario: RolUsuario | DatosUsuario | str, permiso: Permiso
    ) -> bool:
        """Indica si el rol o usuario provisto cuenta con el permiso indicado."""
        if isinstance(rol_o_usuario, DatosUsuario):
            if not rol_o_usuario.activo:
                return False
            rol = rol_o_usuario.rol
        else:
            rol = RolUsuario.desde_valor(rol_o_usuario)

        return permiso in PERMISOS_POR_ROL.get(rol, frozenset())

    def exigir_permiso(self, actor_id: UUID, permiso: Permiso) -> DatosUsuario:
        """Verifica en persistencia que el usuario este activo y posea el permiso solicitado."""
        actor = self.obtener_usuario_autenticado(actor_id)
        if not self.tiene_permiso(actor, permiso):
            logger.warning(
                "Permiso denegado: usuario '%s' (rol=%s) intento ejecutar '%s'.",
                actor.identificador,
                actor.rol.value,
                permiso.value,
            )
            raise ErrorPermisoDenegado(
                f"El usuario '{actor.identificador}' con rol '{actor.rol.value}' "
                f"no tiene permiso para '{permiso.value}'."
            )
        return actor

    def exigir_rol(
        self, actor_id: UUID, rol_requerido: RolUsuario | str
    ) -> DatosUsuario:
        """Verifica que el usuario este activo y posea el rol requerido (Administrador generaliza a Vendedor)."""
        rol_objetivo = RolUsuario.desde_valor(rol_requerido)
        actor = self.obtener_usuario_autenticado(actor_id)
        if rol_objetivo == RolUsuario.ADMINISTRADOR and actor.rol != RolUsuario.ADMINISTRADOR:
            logger.warning(
                "Rol insuficiente: usuario '%s' (rol=%s) requiere rol 'administrador'.",
                actor.identificador,
                actor.rol.value,
            )
            raise ErrorPermisoDenegado(
                f"Se requiere rol 'administrador' para esta operacion (rol actual: '{actor.rol.value}')."
            )
        return actor

    def listar_usuarios(self, actor_id: UUID) -> list[DatosUsuario]:
        """Lista todos los usuarios registrados (paso 2 de CU 6.13, requiere Administrador)."""
        self.exigir_permiso(actor_id, Permiso.GESTIONAR_USUARIOS)
        with self._persistencia.sesion_lectura() as sesion:
            consulta = select(Usuario).order_by(Usuario.identificador.asc())
            entidades = list(sesion.scalars(consulta).all())
            return [_a_datos_usuario(u) for u in entidades]

    def crear_usuario(
        self,
        identificador: str,
        nombre: str,
        clave: str,
        rol: RolUsuario | str,
        *,
        actor_id: UUID | None = None,
    ) -> DatosUsuario:
        """Da de alta un nuevo usuario con su rol y clave con hash y sal (CU 6.13)."""
        identificador_limpio = _normalizar_identificador(identificador)
        nombre_limpio = _normalizar_nombre(nombre)
        rol_valido = RolUsuario.desde_valor(rol)
        clave_hasheada = generar_hash_clave(clave)

        def _operacion_alta(sesion: Session) -> DatosUsuario:
            cantidad_admins = self._contar_administradores_totales_en_sesion(sesion)
            if cantidad_admins == 0:
                if rol_valido != RolUsuario.ADMINISTRADOR:
                    raise ErrorDatosUsuarioInvalidos(
                        "El primer usuario del sistema debe tener rol 'administrador'."
                    )
                if actor_id is not None:
                    self._validar_actor_administrador_en_sesion(sesion, actor_id)
            else:
                if actor_id is None:
                    raise ErrorAutenticacion(
                        "Se requiere un Administrador autenticado para crear usuarios."
                    )
                self._validar_actor_administrador_en_sesion(sesion, actor_id)

            existente = sesion.scalar(
                select(Usuario).where(Usuario.identificador == identificador_limpio)
            )
            if existente is not None:
                logger.warning(
                    "Rechazo de alta (Extension 3a): identificador '%s' ya existe.",
                    identificador_limpio,
                )
                raise ErrorIdentificadorDuplicado(
                    f"El identificador de acceso '{identificador_limpio}' ya existe."
                )

            nuevo_usuario = Usuario(
                identificador=identificador_limpio,
                nombre=nombre_limpio,
                clave_hash=clave_hasheada,
                rol=rol_valido.value,
                activo=True,
            )
            sesion.add(nuevo_usuario)
            sesion.flush()
            return _a_datos_usuario(nuevo_usuario)

        creado = self._persistencia.ejecutar_escritura(_operacion_alta)
        logger.info(
            "Usuario '%s' creado con rol '%s' (id=%s).",
            creado.identificador,
            creado.rol.value,
            creado.id,
        )
        return creado

    def modificar_usuario(
        self,
        usuario_id: UUID,
        *,
        actor_id: UUID,
        nombre: str | None = None,
        rol: RolUsuario | str | None = None,
        nueva_clave: str | None = None,
    ) -> DatosUsuario:
        """Modifica nombre, rol y/o clave de un usuario existente (CU 6.13)."""
        if nombre is None and rol is None and nueva_clave is None:
            raise ErrorDatosUsuarioInvalidos(
                "Debe indicar al menos un dato para modificar (nombre, rol o nueva_clave)."
            )

        nombre_limpio = _normalizar_nombre(nombre) if nombre is not None else None
        rol_valido = RolUsuario.desde_valor(rol) if rol is not None else None
        nuevo_hash = (
            generar_hash_clave(nueva_clave) if nueva_clave is not None else None
        )

        def _operacion_modificar(sesion: Session) -> DatosUsuario:
            self._validar_actor_administrador_en_sesion(sesion, actor_id)

            usuario = sesion.get(Usuario, usuario_id)
            if usuario is None:
                raise ErrorUsuarioNoEncontrado(
                    f"No se encontro el usuario con ID '{usuario_id}'."
                )

            if (
                rol_valido is not None
                and usuario.rol == RolUsuario.ADMINISTRADOR.value
                and rol_valido != RolUsuario.ADMINISTRADOR
                and usuario.activo
            ):
                admins_activos = self._contar_administradores_activos_en_sesion(sesion)
                if admins_activos <= 1:
                    logger.warning(
                        "Rechazo de cambio de rol (Extension 3b): '%s' es el ultimo Administrador activo.",
                        usuario.identificador,
                    )
                    raise ErrorUltimoAdministrador(
                        "No se puede cambiar el rol al ultimo Administrador activo."
                    )

            if nombre_limpio is not None:
                usuario.nombre = nombre_limpio
            if rol_valido is not None:
                usuario.rol = rol_valido.value
            if nuevo_hash is not None:
                usuario.clave_hash = nuevo_hash

            sesion.flush()
            return _a_datos_usuario(usuario)

        modificado = self._persistencia.ejecutar_escritura(_operacion_modificar)
        logger.info(
            "Usuario '%s' (id=%s) modificado por actor_id=%s.",
            modificado.identificador,
            modificado.id,
            actor_id,
        )
        return modificado

    def desactivar_usuario(
        self,
        usuario_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosUsuario:
        """Desactiva un usuario sin eliminarlo, protegiendo al ultimo Administrador activo (Extension 3b)."""
        def _operacion_desactivar(sesion: Session) -> DatosUsuario:
            self._validar_actor_administrador_en_sesion(sesion, actor_id)

            usuario = sesion.get(Usuario, usuario_id)
            if usuario is None:
                raise ErrorUsuarioNoEncontrado(
                    f"No se encontro el usuario con ID '{usuario_id}'."
                )

            if (
                usuario.activo
                and usuario.rol == RolUsuario.ADMINISTRADOR.value
            ):
                admins_activos = self._contar_administradores_activos_en_sesion(sesion)
                if admins_activos <= 1:
                    logger.warning(
                        "Rechazo de desactivacion (Extension 3b): '%s' es el ultimo Administrador activo.",
                        usuario.identificador,
                    )
                    raise ErrorUltimoAdministrador(
                        "No se puede desactivar al ultimo Administrador activo."
                    )

            usuario.activo = False
            sesion.flush()
            return _a_datos_usuario(usuario)

        desactivado = self._persistencia.ejecutar_escritura(_operacion_desactivar)
        logger.info(
            "Usuario '%s' (id=%s) desactivado por actor_id=%s.",
            desactivado.identificador,
            desactivado.id,
            actor_id,
        )
        return desactivado

    def reactivar_usuario(
        self,
        usuario_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosUsuario:
        """Reactiva un usuario previamente desactivado."""
        def _operacion_reactivar(sesion: Session) -> DatosUsuario:
            self._validar_actor_administrador_en_sesion(sesion, actor_id)

            usuario = sesion.get(Usuario, usuario_id)
            if usuario is None:
                raise ErrorUsuarioNoEncontrado(
                    f"No se encontro el usuario con ID '{usuario_id}'."
                )

            usuario.activo = True
            sesion.flush()
            return _a_datos_usuario(usuario)

        reactivado = self._persistencia.ejecutar_escritura(_operacion_reactivar)
        logger.info(
            "Usuario '%s' (id=%s) reactivado por actor_id=%s.",
            reactivado.identificador,
            reactivado.id,
            actor_id,
        )
        return reactivado

    def existe_administrador(self) -> bool:
        """Indica si existe al menos un usuario con rol Administrador registrado."""
        with self._persistencia.sesion_lectura() as sesion:
            return self._contar_administradores_totales_en_sesion(sesion) > 0

    @staticmethod
    def _validar_actor_administrador_en_sesion(
        sesion: Session, actor_id: UUID
    ) -> Usuario:
        """Verifica dentro de la sesion actual que el actor exista, este activo y sea Administrador."""
        if not isinstance(actor_id, UUID):
            raise ErrorAutenticacion("Se requiere un usuario autenticado valido.")

        actor = sesion.get(Usuario, actor_id)
        if actor is None:
            raise ErrorAutenticacion("El usuario autenticado no existe.")
        if not actor.activo:
            raise ErrorAutenticacion(
                f"El usuario '{actor.identificador}' se encuentra desactivado."
            )
        if actor.rol != RolUsuario.ADMINISTRADOR.value:
            raise ErrorPermisoDenegado(
                f"El usuario '{actor.identificador}' con rol '{actor.rol}' "
                f"no tiene permiso para '{Permiso.GESTIONAR_USUARIOS.value}'."
            )
        return actor

    @staticmethod
    def _contar_administradores_totales_en_sesion(sesion: Session) -> int:
        """Cuenta cuantos usuarios con rol Administrador existen en la tabla."""
        consulta = (
            select(func.count())
            .select_from(Usuario)
            .where(Usuario.rol == RolUsuario.ADMINISTRADOR.value)
        )
        return int(sesion.scalar(consulta) or 0)

    @staticmethod
    def _contar_administradores_activos_en_sesion(sesion: Session) -> int:
        """Cuenta cuantos usuarios con rol Administrador estan activos en la tabla."""
        consulta = (
            select(func.count())
            .select_from(Usuario)
            .where(
                Usuario.rol == RolUsuario.ADMINISTRADOR.value,
                Usuario.activo.is_(True),
            )
        )
        return int(sesion.scalar(consulta) or 0)
