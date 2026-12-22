"""Pruebas de la Etapa 13: Empaquetado en .exe, instalador con PostgreSQL local y punto de entrada."""

from collections.abc import Iterator
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from acceso_datos import (
    asegurar_base_datos_existe,
    obtener_ruta_migraciones,
)
from configuracion import (
    NOMBRE_CARPETA_DATOS,
    ModoBaseDatos,
    cargar_configuracion,
    configurar_registro,
    obtener_directorio_datos_aplicacion,
    resolver_ruta_env_por_defecto,
)
from logica.usuarios import RolUsuario
import main as modulo_main

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provee la instancia unica de QApplication en modo headless para las pruebas."""
    instancia = QApplication.instance()
    if instancia is None:
        instancia = QApplication([])
    assert isinstance(instancia, QApplication)
    return instancia


def _eliminar_bases_prueba(url_admin: str, nombres_bd: tuple[str, ...]) -> None:
    """Elimina bases temporales si existen usando autocommit."""
    motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
    try:
        with motor_admin.connect() as conexion:
            for nombre_bd in nombres_bd:
                conexion.execute(
                    text(f'DROP DATABASE IF EXISTS "{nombre_bd}" WITH (FORCE)')
                )
    finally:
        motor_admin.dispose()


@pytest.fixture(scope="module")
def servidor_postgresql_instalador() -> Iterator[tuple[str, str]]:
    """Provee URLs a dos bases inexistentes (sobre URL_BD_LOCAL_PRUEBA o un cluster temporal)."""
    nombres_bd = ("indumentaria_instalada", "indumentaria_cli_setup")
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        url_base = make_url(url_env)
        url_admin = url_base.set(database="postgres").render_as_string(
            hide_password=False
        )
        url_bd_nueva = url_base.set(database=nombres_bd[0]).render_as_string(
            hide_password=False
        )
        url_bd_cli = url_base.set(database=nombres_bd[1]).render_as_string(
            hide_password=False
        )
        _eliminar_bases_prueba(url_admin, nombres_bd)
        try:
            yield url_bd_nueva, url_bd_cli
        finally:
            _eliminar_bases_prueba(url_admin, nombres_bd)
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_pkg_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"
    puerto = 55443

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": str(puerto),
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
            cfg_pg.write(f"port = {puerto}\n")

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
            pytest.skip(
                f"No se pudo iniciar PostgreSQL temporal: {res_pg.stderr}\n{detalle_log}"
            )

        yield (
            f"postgresql+psycopg:///{nombres_bd[0]}?host={dir_socket}&port={puerto}&user=postgres",
            f"postgresql+psycopg:///{nombres_bd[1]}?host={dir_socket}&port={puerto}&user=postgres",
        )
    finally:
        if (dir_datos / "postmaster.pid").exists():
            subprocess.run(
                ["pg_ctl", "-D", str(dir_datos), "-m", "immediate", "stop"],
                check=False,
                capture_output=True,
            )
        shutil.rmtree(directorio_temporal, ignore_errors=True)


def test_resolucion_directorio_datos_y_env_en_windows_programdata(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verifica que en entorno Windows/congelado se resuelvan .env, logs y certificados desde %ProgramData%\\SistemaIndumentaria."""
    dir_program_data = tmp_path / "ProgramDataSimulado"
    dir_app_data = dir_program_data / NOMBRE_CARPETA_DATOS
    dir_certificados = dir_app_data / "certificados"
    dir_certificados.mkdir(parents=True)

    cert_file = dir_certificados / "arca_homo.crt"
    key_file = dir_certificados / "arca_homo.key"
    cert_file.write_text("CERT-SIMULADO", encoding="utf-8")
    key_file.write_text("KEY-SIMULADA", encoding="utf-8")

    env_program_data = dir_app_data / ".env"
    env_program_data.write_text(
        "\n".join(
            [
                "MODO_BD=local",
                "URL_BD_LOCAL=postgresql+psycopg://postgres:clave@localhost:5432/indumentaria_local",
                "ARCA_CUIT=20304050609",
                "ARCA_RUTA_CERTIFICADO=certificados/arca_homo.crt",
                "ARCA_RUTA_CLAVE_PRIVADA=certificados/arca_homo.key",
            ]
        ),
        encoding="utf-8",
    )

    dir_trabajo_vacio = tmp_path / "cwd_vacio"
    dir_trabajo_vacio.mkdir()
    monkeypatch.chdir(dir_trabajo_vacio)
    monkeypatch.delenv("INDUMENTARIA_DATOS_DIR", raising=False)
    monkeypatch.delenv("INDUMENTARIA_RUTA_ENV", raising=False)
    monkeypatch.delenv("MODO_BD", raising=False)
    monkeypatch.delenv("URL_BD_LOCAL", raising=False)
    monkeypatch.delenv("ARCA_CUIT", raising=False)
    monkeypatch.delenv("ARCA_RUTA_CERTIFICADO", raising=False)
    monkeypatch.delenv("ARCA_RUTA_CLAVE_PRIVADA", raising=False)

    monkeypatch.setenv("PROGRAMDATA", str(dir_program_data))
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    assert obtener_directorio_datos_aplicacion() == dir_app_data
    assert resolver_ruta_env_por_defecto() == env_program_data

    cfg = cargar_configuracion()
    assert cfg.modo_bd == ModoBaseDatos.LOCAL
    assert (
        cfg.url_bd_local
        == "postgresql+psycopg://postgres:clave@localhost:5432/indumentaria_local"
    )
    assert cfg.arca_ruta_certificado == cert_file
    assert cfg.arca_ruta_clave_privada == key_file


def test_registro_en_archivo_rotativo(tmp_path: Path) -> None:
    """Verifica que configurar_registro escriba logs en archivo dentro de la carpeta logs/."""
    ruta_log = tmp_path / "logs" / "sistema_indumentaria.log"
    logger = configurar_registro(
        nivel="INFO",
        nombre_logger="indumentaria.test_archivo_log",
        ruta_archivo_log=ruta_log,
    )
    logger.info("Evento de prueba para instalacion en Windows 10")
    for handler in logger.handlers:
        handler.flush()

    assert ruta_log.is_file()
    contenido = ruta_log.read_text(encoding="utf-8")
    assert "Evento de prueba para instalacion en Windows 10" in contenido


def test_ruta_migraciones_en_modo_congelado_pyinstaller(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verifica que obtener_ruta_migraciones resuelva el directorio dentro de sys._MEIPASS cuando esta congelado."""
    meipass_simulado = tmp_path / "_internal"
    dir_migraciones_bundle = meipass_simulado / "acceso_datos" / "migraciones"
    dir_migraciones_bundle.mkdir(parents=True)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass_simulado), raising=False)

    assert obtener_ruta_migraciones() == dir_migraciones_bundle


def test_aprovisionamiento_bd_y_cli_instalador(
    servidor_postgresql_instalador: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    qapp: QApplication,
) -> None:
    """Verifica la creacion automatica de la BD local, aplicacion de migraciones y flujo de primer inicio."""
    _ = qapp
    url_bd_nueva, url_bd_cli = servidor_postgresql_instalador

    # 1. La primera vez crea la base de datos y devuelve True
    fue_creada = asegurar_base_datos_existe(url_bd_nueva)
    assert fue_creada is True

    # 2. Si ya existe, es idempotente y devuelve False
    fue_creada_segunda_vez = asegurar_base_datos_existe(url_bd_nueva)
    assert fue_creada_segunda_vez is False

    # 3. Probar CLI del instalador: main(["--env", ..., "--inicializar-bd"]) y "--verificar-entorno"
    dir_datos = tmp_path / "ProgramData" / NOMBRE_CARPETA_DATOS
    dir_datos.mkdir(parents=True)
    archivo_env = dir_datos / ".env"
    archivo_env.write_text(
        f"MODO_BD=local\nURL_BD_LOCAL={url_bd_cli}\nNIVEL_LOG=INFO\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("INDUMENTARIA_DATOS_DIR", str(dir_datos))
    monkeypatch.delenv("MODO_BD", raising=False)
    monkeypatch.delenv("URL_BD_LOCAL", raising=False)
    monkeypatch.delenv("URL_BD_NUBE", raising=False)

    codigo_init = modulo_main.main(["--env", str(archivo_env), "--inicializar-bd"])
    assert codigo_init == 0

    codigo_verif = modulo_main.main(["--env", str(archivo_env), "--verificar-entorno"])
    assert codigo_verif == 0

    codigo_migrar = modulo_main.main(["--env", str(archivo_env), "--migrar"])
    assert codigo_migrar == 0

    # 4. Verificar que todas las tablas del esquema y el primer inicio de Administrador funcionen
    cfg = cargar_configuracion(ruta_env=archivo_env)
    entorno = modulo_main.construir_contexto_aplicacion(cfg)
    try:
        inspector = inspect(entorno.bd_local.motor)
        tablas = set(inspector.get_table_names())
        assert {
            "alembic_version",
            "usuarios",
            "productos",
            "stock",
            "recepciones",
            "items_recepcion",
            "ajustes",
            "jornadas_caja",
            "arqueos_caja",
            "ventas",
            "items_venta",
            "pagos",
            "comprobantes",
            "cola_sincronizacion",
        }.issubset(tablas)

        # Al no haber usuarios, el dialogo de inicio de sesion selecciona la pestana "Primer Administrador" (indice 1)
        assert modulo_main.existe_administrador_registrado(entorno.persistencia) is False
        dialogo_inicial = modulo_main.preparar_dialogo_inicio_sesion(
            entorno.contexto_ui, entorno.persistencia
        )
        assert dialogo_inicial.pestanas.currentIndex() == 1

        # Registrar el primer Administrador desde el dialogo (como en el primer arranque tras instalar)
        dialogo_inicial.campo_admin_identificador.setText("admin")
        dialogo_inicial.campo_admin_nombre.setText("Administrador Local")
        dialogo_inicial.campo_admin_clave.setText("ClaveSegura123")
        creado = dialogo_inicial.registrar_primer_administrador()
        assert creado is not None
        assert creado.rol == RolUsuario.ADMINISTRADOR

        # En los inicios posteriores, el dialogo abre directamente en la pestana "Ingresar" (indice 0)
        assert modulo_main.existe_administrador_registrado(entorno.persistencia) is True
        dialogo_posterior = modulo_main.preparar_dialogo_inicio_sesion(
            entorno.contexto_ui, entorno.persistencia
        )
        assert dialogo_posterior.pestanas.currentIndex() == 0
    finally:
        entorno.cerrar()


def test_validacion_nombre_base_datos_invalido() -> None:
    """Verifica que asegurar_base_datos_existe rechace nombres de base de datos inseguros o vacios."""
    with pytest.raises(ValueError, match="no puede estar vacia"):
        asegurar_base_datos_existe("")

    with pytest.raises(ValueError, match="Nombre de base de datos invalido"):
        asegurar_base_datos_existe(
            "postgresql+psycopg://postgres:clave@localhost:5432/bd-con-guion;DROP"
        )


def test_archivos_empaquetado_e_instalador_presentes_y_validos() -> None:
    """Verifica que el spec de PyInstaller, el script de Inno Setup y los scripts PowerShell existan y sean consistentes."""
    ruta_spec = RAIZ_PROYECTO / "sistema_indumentaria.spec"
    ruta_iss = RAIZ_PROYECTO / "empaquetado" / "instalador.iss"
    ruta_ps1_exe = RAIZ_PROYECTO / "empaquetado" / "construir_exe.ps1"
    ruta_ps1_inst = RAIZ_PROYECTO / "empaquetado" / "construir_instalador.ps1"
    ruta_ps1_verif = RAIZ_PROYECTO / "empaquetado" / "verificar_instalacion_win10.ps1"
    ruta_ps1_driver = RAIZ_PROYECTO / "empaquetado" / "instalar_driver_impresora.ps1"

    for archivo in (
        ruta_spec,
        ruta_iss,
        ruta_ps1_exe,
        ruta_ps1_inst,
        ruta_ps1_verif,
        ruta_ps1_driver,
    ):
        assert archivo.is_file(), f"Debe existir el archivo {archivo}"

    contenido_spec = ruta_spec.read_text(encoding="utf-8")
    compile(contenido_spec, str(ruta_spec), "exec")
    assert "acceso_datos/migraciones" in contenido_spec
    assert "COLLECT(" in contenido_spec
    assert "PyQt6" in contenido_spec  # Excluido explicitamente por licencia GPL

    contenido_iss = ruta_iss.read_text(encoding="utf-8")
    assert "postgresql-16-windows-x64.exe" in contenido_iss
    assert "--mode unattended" in contenido_iss
    assert "--inicializar-bd" in contenido_iss
    assert "MODO_BD=local" in contenido_iss
    assert "ARCA_HABILITAR_PRODUCCION=false" in contenido_iss
    assert "IMPRESORA_MODO=usb" in contenido_iss
    assert "IMPRESORA_RED_HOST=" in contenido_iss
    assert "IMPRESORA_RED_PUERTO=9100" in contenido_iss
    assert "{commonappdata}" in contenido_iss
    assert "CodificarComponenteURL" in contenido_iss
    assert "InstalarPostgresYValidar" in contenido_iss
    assert "InicializarBaseDatosYValidar" in contenido_iss
    assert "respaldar_bd.ps1" in contenido_iss
    assert "respaldoautomatico" in contenido_iss
    assert "backups" in contenido_iss

    contenido_driver = ruta_ps1_driver.read_text(encoding="utf-8")
    assert "(Join-Path $PSScriptRoot" in contenido_driver
    assert "IMPRESORA_MODO" in contenido_driver
    assert "IMPRESORA_ANCHO_COLUMNAS" in contenido_driver
    assert "if ($Silencioso)" in contenido_driver
    assert "UTF8Encoding($false)" in contenido_driver
    assert "ForzarEnv" in contenido_driver
    assert "TieneConfigPersonalizada" in contenido_driver

    ruta_constraints = RAIZ_PROYECTO / "empaquetado" / "constraints-win64.txt"
    ruta_respaldo_ps1 = RAIZ_PROYECTO / "empaquetado" / "respaldar_bd.ps1"
    assert ruta_constraints.is_file()
    assert ruta_respaldo_ps1.is_file()
    assert "constraints-win64.txt" in ruta_ps1_exe.read_text(encoding="utf-8")


def test_alembic_soporta_clave_percent_encoded_en_url() -> None:
    """Verifica que construir_config_alembic preserve claves con caracteres especiales codificados (%40, %23, %25)."""
    from acceso_datos.migraciones import construir_config_alembic

    url_codificada = (
        "postgresql+psycopg://postgres:Cl%40ve%23Seg%25ura%3A1@localhost:5432/indumentaria_local"
    )
    cfg = construir_config_alembic(url_codificada)
    assert cfg.get_main_option("sqlalchemy.url") == url_codificada


def test_main_muestra_error_grafico_y_log_si_falla_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verifica que un error en .env se registre en logs y dispare dialogo grafico en modo escritorio."""
    dir_datos = tmp_path / "ProgramData" / NOMBRE_CARPETA_DATOS
    dir_datos.mkdir(parents=True)
    env_invalido = dir_datos / ".env"
    env_invalido.write_text("MODO_BD=modo_inexistente\n", encoding="utf-8")

    monkeypatch.setenv("INDUMENTARIA_DATOS_DIR", str(dir_datos))
    monkeypatch.delenv("MODO_BD", raising=False)

    alertas_ui: list[tuple[str, str]] = []
    monkeypatch.setattr(
        modulo_main,
        "_mostrar_error_critico_ui",
        lambda titulo, mensaje: alertas_ui.append((titulo, mensaje)),
    )

    # En modo GUI debe avisar con dialogo grafico y escribir en archivo de log
    codigo_gui = modulo_main.main(["--env", str(env_invalido)])
    assert codigo_gui == 1
    assert len(alertas_ui) == 1
    assert "configuracion" in alertas_ui[0][0].lower()
    ruta_log = dir_datos / "logs" / "sistema_indumentaria.log"
    assert ruta_log.is_file()
    assert "modo_inexistente" in ruta_log.read_text(encoding="utf-8")

    # En modo CLI no abre dialogo grafico
    alertas_ui.clear()
    codigo_cli = modulo_main.main(
        ["--env", str(env_invalido), "--verificar-entorno"]
    )
    assert codigo_cli == 1
    assert alertas_ui == []


def test_respaldo_base_datos_y_rotacion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verifica la generacion de respaldos con pg_dump (PGPASSWORD en env) y rotacion automatica."""
    from types import SimpleNamespace
    import acceso_datos.respaldo as modulo_respaldo

    pg_dump_falso = tmp_path / "pg_dump"
    pg_dump_falso.write_text("#!/bin/sh\n", encoding="utf-8")
    dir_backups = tmp_path / "backups"
    dir_backups.mkdir()

    # Crear 2 respaldos antiguos para verificar rotacion (retener_ultimos=2)
    antiguo_1 = dir_backups / "respaldo_indumentaria_local_20250101_000001.dump"
    antiguo_2 = dir_backups / "respaldo_indumentaria_local_20250102_000001.dump"
    antiguo_1.write_bytes(b"old1")
    antiguo_2.write_bytes(b"old2")
    os.utime(antiguo_1, (1_700_000_001, 1_700_000_001))
    os.utime(antiguo_2, (1_700_000_002, 1_700_000_002))

    llamadas: list[tuple[list[str], dict[str, str]]] = []

    def _run_falso(
        cmd: list[str],
        *,
        check: bool,
        capture_output: bool,
        text: bool,
        env: dict[str, str],
        timeout: float,
    ) -> SimpleNamespace:
        _ = (check, capture_output, text, timeout)
        llamadas.append((cmd, env))
        arg_file = next(a for a in cmd if a.startswith("--file="))
        ruta_out = Path(arg_file.split("=", 1)[1])
        ruta_out.write_bytes(b"PGDMP-CONTENIDO-SIMULADO")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(modulo_respaldo.subprocess, "run", _run_falso)

    archivo = modulo_respaldo.crear_respaldo_base_datos(
        "postgresql+psycopg://postgres:Clave%40Secreta@localhost:5432/indumentaria_local",
        directorio_destino=dir_backups,
        retener_ultimos=2,
        ruta_pg_dump=pg_dump_falso,
    )

    assert archivo.is_file()
    assert len(llamadas) == 1
    cmd_ejecutado, env_ejecutado = llamadas[0]
    assert env_ejecutado["PGPASSWORD"] == "Clave@Secreta"
    assert "--format=custom" in cmd_ejecutado
    assert "Clave@Secreta" not in " ".join(cmd_ejecutado)

    # El respaldo mas antiguo fue rotado
    restantes = modulo_respaldo.listar_respaldos(dir_backups)
    assert len(restantes) == 2
    assert antiguo_1 not in restantes
    assert archivo in restantes


def test_ventana_principal_indicadores_nube_y_arca_produccion_sin_certs(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Verifica badges de ARCA produccion sin certificados y estado vivo de sincronizacion en modo nube."""
    _ = qapp
    from datetime import datetime
    from uuid import uuid4
    from acceso_datos import EstadoSincronizacion
    from configuracion import (
        ENTORNO_ARCA_PRODUCCION,
        ZONA_HORARIA,
        Configuracion,
    )
    from logica.usuarios import DatosUsuario, Permiso
    from ui.contexto import ContextoServiciosUI
    from ui.ventana_principal import VentanaPrincipal

    class _DobleUsuarios:
        def tiene_permiso(self, _u: DatosUsuario, _p: Permiso) -> bool:
            return True

    class _DobleCaja:
        def obtener_jornada_abierta(self, *, actor_id: object) -> None:
            _ = actor_id
            return None

    class _DobleCatalogo:
        def consultar_productos(self, **_kwargs: object) -> list[object]:
            return []

    class _DobleVentas:
        def listar_promociones(self, **_kwargs: object) -> list[object]:
            return []

    class _DoblePersistencia:
        def __init__(self) -> None:
            self.estado = EstadoSincronizacion(
                modo=ModoBaseDatos.NUBE,
                nube_conectada=False,
                pendientes_cola=3,
                pendientes_replica_local=0,
            )

        def obtener_estado_sincronizacion(self) -> EstadoSincronizacion:
            return self.estado

        def sincronizar_pendientes(self) -> int:
            self.estado = EstadoSincronizacion(
                modo=ModoBaseDatos.NUBE,
                nube_conectada=True,
                pendientes_cola=0,
                pendientes_replica_local=0,
            )
            return 3

    cfg = Configuracion(
        modo_bd=ModoBaseDatos.NUBE,
        url_bd_local="postgresql+psycopg://postgres:clave@localhost:5432/local",
        url_bd_nube="postgresql+psycopg://postgres:clave@supabase.local:5432/postgres",
        arca_entorno=ENTORNO_ARCA_PRODUCCION,
        arca_habilitar_produccion=True,
        arca_cuit="20304050609",
        arca_ruta_certificado=tmp_path / "faltante.crt",
        arca_ruta_clave_privada=tmp_path / "faltante.key",
    )
    persistencia_doble = _DoblePersistencia()
    contexto = ContextoServiciosUI(
        gestion_usuarios=_DobleUsuarios(),  # type: ignore[arg-type]
        gestion_catalogo=_DobleCatalogo(),  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=_DobleCaja(),  # type: ignore[arg-type]
        gestion_ventas=_DobleVentas(),  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
        configuracion=cfg,
        persistencia=persistencia_doble,  # type: ignore[arg-type]
    )
    admin = DatosUsuario(
        id=uuid4(),
        identificador="admin",
        nombre="Admin",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )

    ventana = VentanaPrincipal(contexto, admin)

    # ARCA en produccion sin certificados muestra alerta explicita
    assert "Certificados faltantes" in ventana.etiqueta_estado_arca.text()
    assert ventana.etiqueta_estado_arca.property("estado") == "error"

    # Modo nube desconectado con 3 pendientes muestra alerta y boton Sincronizar
    assert "Sin conexión" in ventana.etiqueta_estado_sistema.text()
    assert "3 en cola local" in ventana.etiqueta_estado_sistema.text()
    assert ventana.etiqueta_estado_sistema.property("estado") == "error"
    assert ventana.boton_sincronizar_nube.isHidden() is False

    # Al sincronizar y quedar en linea se oculta el boton y pasa a estado OK
    ventana._disparar_sincronizacion_nube()
    assert "Sincronizado" in ventana.etiqueta_estado_sistema.text()
    assert ventana.etiqueta_estado_sistema.property("estado") == "ok"
    assert ventana.boton_sincronizar_nube.isHidden() is True

    # Verificar que la version sea consistente y se muestre en la ventana principal
    from configuracion import VERSION_APLICACION

    assert f"v{VERSION_APLICACION}" in ventana.windowTitle()
    assert ventana.etiqueta_version.text() == f"v{VERSION_APLICACION}"
    assert (
        f'version = "{VERSION_APLICACION}"'
        in (RAIZ_PROYECTO / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert (
        f'#define VersionApp "{VERSION_APLICACION}"'
        in (RAIZ_PROYECTO / "empaquetado" / "instalador.iss").read_text(encoding="utf-8")
    )

    # Verificar que las pantallas principales esten envueltas en QScrollArea sin romper navegacion
    from PySide6.QtWidgets import QScrollArea
    assert isinstance(
        ventana._contenedores_pila_por_permiso[Permiso.REALIZAR_VENTA],
        QScrollArea,
    )
    assert ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA) is True
    assert ventana.permiso_pantalla_actual() == Permiso.REALIZAR_VENTA
