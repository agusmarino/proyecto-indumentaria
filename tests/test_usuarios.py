"""Pruebas de integracion para la parte Usuarios de la Logica de negocio (CU 6.13)."""

from collections.abc import Iterator
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

import pytest
from sqlalchemy import create_engine, select, text

from acceso_datos import (
    ProveedorBaseDatosLocal,
    ServicioPersistencia,
    Usuario,
    ejecutar_migraciones,
    revertir_migraciones,
)
from configuracion import ModoBaseDatos
from logica.usuarios import (
    PERMISOS_ADMINISTRADOR,
    PERMISOS_VENDEDOR,
    ErrorAutenticacion,
    ErrorDatosUsuarioInvalidos,
    ErrorIdentificadorDuplicado,
    ErrorPermisoDenegado,
    ErrorUltimoAdministrador,
    ErrorUsuarioNoEncontrado,
    GestionUsuarios,
    Permiso,
    RolUsuario,
    ServicioUsuarios,
    generar_hash_clave,
    verificar_clave,
)


@pytest.fixture(scope="module")
def url_postgresql_usuarios() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de Usuarios."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_usr_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55433",
            "PGUSER": "postgres",
            "LC_ALL": "C",
            "LANG": "C",
        }

        subprocess.run(
            [
                "initdb",
                "-D",
                str(dir_datos),
                "-U",
                "postgres",
                "--auth=trust",
                "--no-instructions",
                "--locale=C",
                "-E",
                "UTF8",
            ],
            check=True,
            capture_output=True,
            text=True,
            env=entorno_pg,
        )
        with (dir_datos / "postgresql.conf").open("a", encoding="utf-8") as cfg_pg:
            cfg_pg.write(f"\nunix_socket_directories = '{dir_socket}'\n")
            cfg_pg.write("listen_addresses = ''\n")
            cfg_pg.write("port = 55433\n")

        res_pg = subprocess.run(
            [
                "pg_ctl",
                "-D",
                str(dir_datos),
                "-l",
                str(archivo_log),
                "-w",
                "start",
            ],
            check=False,
            capture_output=True,
            text=True,
            env=entorno_pg,
        )
        if res_pg.returncode != 0:
            detalle_log = (
                archivo_log.read_text(encoding="utf-8", errors="replace")
                if archivo_log.exists()
                else ""
            )
            raise RuntimeError(
                f"Fallo pg_ctl start:\nSTDOUT: {res_pg.stdout}\nSTDERR: {res_pg.stderr}\nLOG:\n{detalle_log}"
            )

        url_admin = f"postgresql+psycopg://postgres@/postgres?host={dir_socket}&port=55433"
        motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
        with motor_admin.connect() as conn:
            conn.execute(text("CREATE DATABASE indumentaria_usuarios_test"))
        motor_admin.dispose()

        url_prueba = (
            f"postgresql+psycopg://postgres@/indumentaria_usuarios_test?host={dir_socket}&port=55433"
        )
        yield url_prueba
    finally:
        if (dir_datos / "postmaster.pid").exists():
            subprocess.run(
                ["pg_ctl", "-D", str(dir_datos), "-m", "immediate", "stop"],
                check=False,
                capture_output=True,
            )
        shutil.rmtree(directorio_temporal, ignore_errors=True)


@pytest.fixture()
def entorno_usuarios(
    url_postgresql_usuarios: str,
) -> Iterator[tuple[ServicioUsuarios, ProveedorBaseDatosLocal]]:
    """Prepara una base migrada limpia y devuelve el servicio de usuarios y el proveedor."""
    ejecutar_migraciones(url_postgresql_usuarios, "head")
    bd_local = ProveedorBaseDatosLocal(url_postgresql_usuarios)
    persistencia = ServicioPersistencia(modo=ModoBaseDatos.LOCAL, bd_local=bd_local)
    servicio = ServicioUsuarios(persistencia=persistencia)
    try:
        yield servicio, bd_local
    finally:
        bd_local.cerrar()
        revertir_migraciones(url_postgresql_usuarios, "base")


def test_protocolo_y_hash_con_sal(
    entorno_usuarios: tuple[ServicioUsuarios, ProveedorBaseDatosLocal],
) -> None:
    """Verifica que ServicioUsuarios cumpla GestionUsuarios y las claves usen hash con sal."""
    servicio, bd_local = entorno_usuarios
    assert isinstance(servicio, GestionUsuarios)

    hash_1 = generar_hash_clave("ClaveSegura123!")
    hash_2 = generar_hash_clave("ClaveSegura123!")
    assert hash_1 != hash_2
    assert "ClaveSegura123!" not in hash_1
    assert hash_1.startswith("scrypt$")
    assert verificar_clave("ClaveSegura123!", hash_1)
    assert verificar_clave("ClaveSegura123!", hash_2)
    assert not verificar_clave("ClaveIncorrecta", hash_1)
    assert not verificar_clave("ClaveSegura123!", "formato_invalido")

    with pytest.raises(ErrorDatosUsuarioInvalidos):
        generar_hash_clave("   ")

    admin = servicio.crear_usuario(
        identificador="duena",
        nombre="Laura Duena",
        clave="MiClaveSecreta2026",
        rol=RolUsuario.ADMINISTRADOR,
    )
    with bd_local.crear_sesion() as sesion:
        entidad = sesion.get(Usuario, admin.id)
        assert entidad is not None
        assert entidad.clave_hash != "MiClaveSecreta2026"
        assert entidad.clave_hash.startswith("scrypt$")
        assert verificar_clave("MiClaveSecreta2026", entidad.clave_hash)


def test_escenario_principal_gestionar_usuarios(
    entorno_usuarios: tuple[ServicioUsuarios, ProveedorBaseDatosLocal],
) -> None:
    """Prueba el escenario principal de CU 6.13: alta, listado, modificacion, desactivacion y reactivacion."""
    servicio, bd_local = entorno_usuarios

    # 1. Alta del primer Administrador (puesta en marcha)
    admin = servicio.crear_usuario(
        identificador="admin",
        nombre="Ana Administradora",
        clave="AdminPass123",
        rol=RolUsuario.ADMINISTRADOR,
    )
    assert admin.identificador == "admin"
    assert admin.rol == RolUsuario.ADMINISTRADOR
    assert admin.activo is True

    # Autenticacion del Administrador
    admin_autenticado = servicio.autenticar("admin", "AdminPass123")
    assert admin_autenticado.id == admin.id

    # 2. Alta de un Vendedor por el Administrador
    vendedor = servicio.crear_usuario(
        identificador="lucia",
        nombre="Lucia Vendedora",
        clave="VentaPass123",
        rol=RolUsuario.VENDEDOR,
        actor_id=admin.id,
    )
    assert vendedor.identificador == "lucia"
    assert vendedor.rol == RolUsuario.VENDEDOR
    assert vendedor.activo is True

    # 3. Listado de usuarios (paso 2 del escenario principal)
    usuarios = servicio.listar_usuarios(actor_id=admin.id)
    assert [u.identificador for u in usuarios] == ["admin", "lucia"]

    # 4. Modificacion de datos y rol (paso 3 y 4)
    vendedor_modificado = servicio.modificar_usuario(
        vendedor.id,
        actor_id=admin.id,
        nombre="Lucia Gomez",
        rol=RolUsuario.ADMINISTRADOR,
        nueva_clave="NuevaClave456",
    )
    assert vendedor_modificado.nombre == "Lucia Gomez"
    assert vendedor_modificado.rol == RolUsuario.ADMINISTRADOR

    # La clave anterior ya no sirve; la nueva si
    with pytest.raises(ErrorAutenticacion):
        servicio.autenticar("lucia", "VentaPass123")
    autenticada_nueva = servicio.autenticar("lucia", "NuevaClave456")
    assert autenticada_nueva.nombre == "Lucia Gomez"

    # Volvemos a Lucia al rol Vendedor para probar su desactivacion
    vendedor_modificado = servicio.modificar_usuario(
        vendedor.id,
        actor_id=admin.id,
        rol=RolUsuario.VENDEDOR,
    )
    assert vendedor_modificado.rol == RolUsuario.VENDEDOR

    # 5. Desactivacion de usuario (no se elimina de la base y no puede ingresar)
    desactivado = servicio.desactivar_usuario(vendedor.id, actor_id=admin.id)
    assert desactivado.activo is False

    with bd_local.crear_sesion() as sesion:
        registro_en_bd = sesion.get(Usuario, vendedor.id)
        assert registro_en_bd is not None
        assert registro_en_bd.activo is False
        assert registro_en_bd.nombre == "Lucia Gomez"

    with pytest.raises(ErrorAutenticacion, match="desactivado"):
        servicio.autenticar("lucia", "NuevaClave456")

    with pytest.raises(ErrorAutenticacion, match="desactivado"):
        servicio.obtener_usuario_autenticado(vendedor.id)

    # 6. Reactivacion del usuario desactivado
    reactivado = servicio.reactivar_usuario(vendedor.id, actor_id=admin.id)
    assert reactivado.activo is True
    assert servicio.autenticar("lucia", "NuevaClave456").id == vendedor.id


def test_extension_3a_identificador_duplicado_se_rechaza(
    entorno_usuarios: tuple[ServicioUsuarios, ProveedorBaseDatosLocal],
) -> None:
    """Extension 3a: si el identificador de acceso ya existe (activo o inactivo), se rechaza sin alterar datos."""
    servicio, bd_local = entorno_usuarios

    admin = servicio.crear_usuario(
        identificador="admin",
        nombre="Admin Principal",
        clave="ClaveAdmin1",
        rol=RolUsuario.ADMINISTRADOR,
    )
    vendedor = servicio.crear_usuario(
        identificador="martin",
        nombre="Martin Original",
        clave="ClaveMartin1",
        rol=RolUsuario.VENDEDOR,
        actor_id=admin.id,
    )

    # Intento de duplicar un usuario activo
    with pytest.raises(ErrorIdentificadorDuplicado):
        servicio.crear_usuario(
            identificador="martin",
            nombre="Otro Martin",
            clave="OtraClave99",
            rol=RolUsuario.ADMINISTRADOR,
            actor_id=admin.id,
        )

    # Incluso si el usuario original esta desactivado, su identificador sigue reservado por historial
    servicio.desactivar_usuario(vendedor.id, actor_id=admin.id)
    with pytest.raises(ErrorIdentificadorDuplicado):
        servicio.crear_usuario(
            identificador="martin",
            nombre="Martin Reemplazo",
            clave="OtraClave99",
            rol=RolUsuario.VENDEDOR,
            actor_id=admin.id,
        )

    # Garantias minimas: los datos originales no fueron alterados
    with bd_local.crear_sesion() as sesion:
        usuarios_martin = list(
            sesion.scalars(
                select(Usuario).where(Usuario.identificador == "martin")
            ).all()
        )
        assert len(usuarios_martin) == 1
        assert usuarios_martin[0].nombre == "Martin Original"
        assert usuarios_martin[0].rol == "vendedor"
        assert usuarios_martin[0].activo is False


def test_extension_3b_proteccion_ultimo_administrador_activo(
    entorno_usuarios: tuple[ServicioUsuarios, ProveedorBaseDatosLocal],
) -> None:
    """Extension 3b: no se permite desactivar ni pasar a Vendedor al ultimo Administrador activo."""
    servicio, _ = entorno_usuarios

    admin_1 = servicio.crear_usuario(
        identificador="admin1",
        nombre="Admin Uno",
        clave="ClaveAdmin1",
        rol=RolUsuario.ADMINISTRADOR,
    )

    # No se puede desactivar al unico Administrador activo
    with pytest.raises(ErrorUltimoAdministrador):
        servicio.desactivar_usuario(admin_1.id, actor_id=admin_1.id)

    # Tampoco se puede cambiar su rol a Vendedor siendo el unico Administrador activo
    with pytest.raises(ErrorUltimoAdministrador):
        servicio.modificar_usuario(
            admin_1.id,
            actor_id=admin_1.id,
            rol=RolUsuario.VENDEDOR,
        )

    # Si sumamos un segundo Administrador activo, ahora si se puede desactivar al primero
    admin_2 = servicio.crear_usuario(
        identificador="admin2",
        nombre="Admin Dos",
        clave="ClaveAdmin2",
        rol=RolUsuario.ADMINISTRADOR,
        actor_id=admin_1.id,
    )

    desactivado_1 = servicio.desactivar_usuario(admin_1.id, actor_id=admin_2.id)
    assert desactivado_1.activo is False

    # Ahora admin_2 quedo como el ultimo Administrador activo: no puede desactivarse ni pasar a Vendedor
    with pytest.raises(ErrorUltimoAdministrador):
        servicio.desactivar_usuario(admin_2.id, actor_id=admin_2.id)

    with pytest.raises(ErrorUltimoAdministrador):
        servicio.modificar_usuario(
            admin_2.id,
            actor_id=admin_2.id,
            rol=RolUsuario.VENDEDOR,
        )


def test_precondicion_autenticacion_y_permisos_por_rol(
    entorno_usuarios: tuple[ServicioUsuarios, ProveedorBaseDatosLocal],
) -> None:
    """Verifica la matriz de permisos de Vendedor y Administrador (con generalizacion de actores)."""
    servicio, _ = entorno_usuarios

    # El primer usuario del sistema no puede ser un Vendedor
    with pytest.raises(ErrorDatosUsuarioInvalidos):
        servicio.crear_usuario(
            identificador="vendedor_inicial",
            nombre="Intento Invalido",
            clave="Clave123",
            rol=RolUsuario.VENDEDOR,
        )

    admin = servicio.crear_usuario(
        identificador="admin",
        nombre="Admin General",
        clave="Admin123",
        rol=RolUsuario.ADMINISTRADOR,
    )

    # Una vez que existe un Administrador, no se puede crear otro usuario sin actor_id
    with pytest.raises(ErrorAutenticacion):
        servicio.crear_usuario(
            identificador="intruso",
            nombre="Intruso",
            clave="Clave123",
            rol=RolUsuario.ADMINISTRADOR,
        )

    vendedor = servicio.crear_usuario(
        identificador="vendedor",
        nombre="Carlos Vendedor",
        clave="Vendedor123",
        rol=RolUsuario.VENDEDOR,
        actor_id=admin.id,
    )

    # El Administrador posee todos los permisos del sistema (incluidos los del Vendedor)
    for permiso in Permiso:
        assert servicio.tiene_permiso(admin, permiso) is True
        assert servicio.exigir_permiso(admin.id, permiso).id == admin.id

    assert servicio.exigir_rol(admin.id, RolUsuario.VENDEDOR).id == admin.id
    assert servicio.exigir_rol(admin.id, RolUsuario.ADMINISTRADOR).id == admin.id

    # El Vendedor posee los permisos operativos (caja, ventas, cambios, consulta) pero no los de administracion
    for permiso in PERMISOS_VENDEDOR:
        assert servicio.tiene_permiso(vendedor, permiso) is True
        assert servicio.exigir_permiso(vendedor.id, permiso).id == vendedor.id

    permisos_exclusivos_admin = PERMISOS_ADMINISTRADOR - PERMISOS_VENDEDOR
    for permiso_admin in permisos_exclusivos_admin:
        assert servicio.tiene_permiso(vendedor, permiso_admin) is False
        with pytest.raises(ErrorPermisoDenegado):
            servicio.exigir_permiso(vendedor.id, permiso_admin)

    assert servicio.exigir_rol(vendedor.id, RolUsuario.VENDEDOR).id == vendedor.id
    with pytest.raises(ErrorPermisoDenegado):
        servicio.exigir_rol(vendedor.id, RolUsuario.ADMINISTRADOR)

    # El Vendedor no puede gestionar usuarios (listar, crear, modificar, desactivar ni reactivar)
    with pytest.raises(ErrorPermisoDenegado):
        servicio.listar_usuarios(actor_id=vendedor.id)

    with pytest.raises(ErrorPermisoDenegado):
        servicio.crear_usuario(
            identificador="nuevo",
            nombre="Nuevo",
            clave="Clave123",
            rol=RolUsuario.VENDEDOR,
            actor_id=vendedor.id,
        )

    with pytest.raises(ErrorPermisoDenegado):
        servicio.modificar_usuario(
            vendedor.id,
            actor_id=vendedor.id,
            nombre="Intento Autonomo",
        )

    with pytest.raises(ErrorPermisoDenegado):
        servicio.desactivar_usuario(admin.id, actor_id=vendedor.id)

    # Un usuario inexistente falla en precondicion de autenticacion y en busqueda por ID
    id_inexistente = uuid.uuid4()
    with pytest.raises(ErrorAutenticacion):
        servicio.exigir_permiso(id_inexistente, Permiso.REALIZAR_VENTA)

    with pytest.raises(ErrorUsuarioNoEncontrado):
        servicio.desactivar_usuario(id_inexistente, actor_id=admin.id)
