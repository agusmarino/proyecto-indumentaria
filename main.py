"""Punto de entrada principal del ejecutable SistemaIndumentaria.exe y CLI de instalacion."""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
import logging
import os
from pathlib import Path
import sys

from sqlalchemy import func, inspect, select

from acceso_datos import (
    BaseDeDatosLocal,
    BaseDeDatosNube,
    Persistencia,
    ServicioPersistencia,
    Usuario,
    crear_proveedores_desde_configuracion,
    crear_respaldo_base_datos,
    ejecutar_migraciones,
    inicializar_base_datos,
    sincronizar_usuarios_base_nube,
)
from configuracion import (
    Configuracion,
    ModoBaseDatos,
    cargar_configuracion,
    configurar_registro,
    obtener_directorio_datos_aplicacion,
)
from importacion import AnalizadorArchivosColeccion
from integracion_arca import (
    EmisionComprobantes,
    crear_emision_comprobantes_desde_configuracion,
)
from logica import cargar_o_inicializar_datos_negocio
from logica.caja import ServicioCaja
from logica.catalogo import ServicioCatalogo
from logica.informes import ServicioInformes
from logica.stock import ServicioStock
from logica.usuarios import RolUsuario, ServicioUsuarios
from logica.ventas import (
    Impresion,
    ServicioVentas,
    crear_proveedor_impresion_desde_configuracion,
)
from ui import (
    ContextoServiciosUI,
    DialogoInicioSesion,
    VentanaPrincipal,
    aplicar_tema_aplicacion,
)

logger = logging.getLogger("indumentaria.main")


@dataclass
class EntornoEjecucionAplicacion:
    """Agrupa el contexto de servicios de UI y los proveedores de persistencia activos."""

    contexto_ui: ContextoServiciosUI
    persistencia: Persistencia
    bd_local: BaseDeDatosLocal
    bd_nube: BaseDeDatosNube | None = None

    def cerrar(self) -> None:
        """Libera los recursos de conexion de las bases de datos."""
        self.bd_local.cerrar()
        if self.bd_nube is not None:
            self.bd_nube.cerrar()


def construir_emision_comprobantes(
    configuracion: Configuracion,
) -> EmisionComprobantes:
    """Construye el proveedor de emision de comprobantes ARCA segun la configuracion."""
    return crear_emision_comprobantes_desde_configuracion(configuracion)


def construir_proveedor_impresion(configuracion: Configuracion) -> Impresion:
    """Construye el proveedor de impresion termica USB o el doble en memoria si no hay impresora configurada."""
    return crear_proveedor_impresion_desde_configuracion(configuracion)


def construir_contexto_aplicacion(
    configuracion: Configuracion,
    ruta_env: Path | None = None,
) -> EntornoEjecucionAplicacion:
    """Ensambla los componentes de acceso a datos, logica de negocio, importacion e integracion ARCA."""
    bd_local, bd_nube = crear_proveedores_desde_configuracion(configuracion)
    persistencia = ServicioPersistencia(
        modo=configuracion.modo_bd,
        bd_local=bd_local,
        bd_nube=bd_nube,
    )
    try:
        configuracion = cargar_o_inicializar_datos_negocio(
            persistencia, configuracion
        )
    except Exception as exc:
        logger.warning(
            "No se pudieron cargar los datos del negocio desde la base de datos: %s",
            exc,
        )

    gestion_usuarios = ServicioUsuarios(persistencia)
    gestion_stock = ServicioStock(persistencia, gestion_usuarios)
    analizador_archivos = AnalizadorArchivosColeccion()
    gestion_catalogo = ServicioCatalogo(
        persistencia=persistencia,
        gestion_usuarios=gestion_usuarios,
        gestion_stock=gestion_stock,
        analizador_archivos=analizador_archivos,
    )
    gestion_stock.configurar_catalogo(gestion_catalogo)

    gestion_caja = ServicioCaja(persistencia, gestion_usuarios)
    emision_comprobantes = construir_emision_comprobantes(configuracion)
    impresion = construir_proveedor_impresion(configuracion)

    gestion_ventas = ServicioVentas(
        persistencia=persistencia,
        gestion_usuarios=gestion_usuarios,
        gestion_catalogo=gestion_catalogo,
        gestion_stock=gestion_stock,
        gestion_caja=gestion_caja,
        impresion=impresion,
        emision_comprobantes=emision_comprobantes,
    )

    contexto_ui = ContextoServiciosUI(
        gestion_usuarios=gestion_usuarios,
        gestion_catalogo=gestion_catalogo,
        gestion_stock=gestion_stock,
        gestion_caja=gestion_caja,
        gestion_ventas=gestion_ventas,
        consulta_informes=ServicioInformes(persistencia, gestion_usuarios),
        configuracion=configuracion,
        ruta_env=ruta_env,
        persistencia=persistencia,
    )

    return EntornoEjecucionAplicacion(
        contexto_ui=contexto_ui,
        persistencia=persistencia,
        bd_local=bd_local,
        bd_nube=bd_nube,
    )


def existe_administrador_registrado(persistencia: Persistencia) -> bool:
    """Indica si ya existe al menos un usuario con rol Administrador en la base de datos."""
    with persistencia.sesion_lectura() as sesion:
        cantidad = int(
            sesion.scalar(
                select(func.count())
                .select_from(Usuario)
                .where(Usuario.rol == RolUsuario.ADMINISTRADOR.value)
            )
            or 0
        )
    return cantidad > 0


def preparar_dialogo_inicio_sesion(
    contexto_ui: ContextoServiciosUI,
    persistencia: Persistencia,
) -> DialogoInicioSesion:
    """Crea el dialogo de inicio de sesion y configura la visibilidad de la pestana de Primer Administrador."""
    dialogo = DialogoInicioSesion(contexto_ui.gestion_usuarios)
    dialogo.actualizar_visibilidad_primer_administrador()
    return dialogo


def ejecutar_comando_inicializar_bd(configuracion: Configuracion) -> int:
    """Crea la base de datos local si no existe y aplica todas las migraciones de Alembic."""
    creada = inicializar_base_datos(
        configuracion.url_bd_local,
        revision="head",
        reintentos_conexion=10,
        espera_segundos=2.0,
    )
    logger.info(
        "Inicializacion de base de datos local completada (creada_nueva=%s).",
        creada,
    )
    if (
        configuracion.modo_bd == ModoBaseDatos.NUBE
        and configuracion.url_bd_nube
    ):
        ejecutar_migraciones(configuracion.url_bd_nube, revision="head")
        logger.info("Migraciones aplicadas en la base de datos en la nube (Supabase).")
    return 0


def ejecutar_comando_respaldar_bd(
    configuracion: Configuracion,
    directorio_destino: Path | None = None,
) -> int:
    """Genera un respaldo comprimido (pg_dump) de la base de datos PostgreSQL local."""
    archivo = crear_respaldo_base_datos(
        configuracion.url_bd_local,
        directorio_destino=directorio_destino,
    )
    logger.info("Respaldo local generado en: %s", archivo)
    if sys.stdout is not None:
        print(f"Respaldo generado en: {archivo}")
    return 0


def ejecutar_comando_migrar(configuracion: Configuracion) -> int:
    """Aplica las migraciones de Alembic hasta head sobre la base local (y nube si corresponde)."""
    ejecutar_migraciones(configuracion.url_bd_local, revision="head")
    logger.info("Migraciones aplicadas en la base de datos local.")
    if (
        configuracion.modo_bd == ModoBaseDatos.NUBE
        and configuracion.url_bd_nube
    ):
        ejecutar_migraciones(configuracion.url_bd_nube, revision="head")
        logger.info("Migraciones aplicadas en la base de datos en la nube (Supabase).")
    return 0


def ejecutar_comando_verificar_entorno(configuracion: Configuracion) -> int:
    """Verifica la conectividad a PostgreSQL y la presencia del esquema migrado."""
    entorno = construir_contexto_aplicacion(configuracion)
    try:
        if not entorno.bd_local.verificar_conexion():
            logger.error("No se pudo conectar con la base de datos PostgreSQL local.")
            return 1

        inspector = inspect(entorno.bd_local.motor)
        tablas = set(inspector.get_table_names())
        if "alembic_version" not in tablas or "usuarios" not in tablas:
            logger.error(
                "La base de datos local no tiene las migraciones de Alembic aplicadas (tablas=%s).",
                sorted(tablas),
            )
            return 1

        if entorno.bd_nube is not None and not entorno.bd_nube.verificar_conexion():
            logger.error(
                "No se pudo conectar con la base de datos PostgreSQL en la nube (Supabase)."
            )
            return 1

        logger.info(
            "Verificacion de entorno exitosa (modo_bd=%s, tablas=%d).",
            configuracion.modo_bd.value,
            len(tablas),
        )
        return 0
    finally:
        entorno.cerrar()


def ejecutar_interfaz_grafica(
    configuracion: Configuracion,
    ruta_env: Path | None = None,
) -> int:
    """Inicializa la aplicacion PySide6, autentica al usuario y muestra la ventana principal."""
    from PySide6.QtWidgets import QApplication, QMessageBox

    instancia_app = QApplication.instance()
    app = (
        instancia_app
        if isinstance(instancia_app, QApplication)
        else QApplication(sys.argv)
    )
    app.setApplicationName("Sistema de Indumentaria")
    aplicar_tema_aplicacion(app)

    try:
        inicializar_base_datos(configuracion.url_bd_local, revision="head")
        if (
            configuracion.modo_bd == ModoBaseDatos.NUBE
            and configuracion.url_bd_nube
        ):
            ejecutar_migraciones(configuracion.url_bd_nube, revision="head")
        entorno = construir_contexto_aplicacion(
            configuracion, ruta_env=ruta_env
        )
        if entorno.bd_nube is not None:
            try:
                sincronizados = sincronizar_usuarios_base_nube(
                    entorno.bd_local, entorno.bd_nube
                )
                if sincronizados > 0:
                    logger.info(
                        "Se sincronizaron %d usuarios desde la nube hacia la base local.",
                        sincronizados,
                    )
            except Exception as exc:
                logger.warning(
                    "No se pudieron sincronizar usuarios desde la nube al iniciar: %s",
                    exc,
                )
    except Exception as exc:
        logger.exception("Error al inicializar la base de datos o los servicios.")
        QMessageBox.critical(
            None,
            "Error de inicializacion",
            "No se pudo conectar o inicializar la base de datos.\n\n"
            f"Detalle: {exc}\n\n"
            f"Verifique el servicio PostgreSQL y el archivo .env en:\n"
            f"{obtener_directorio_datos_aplicacion()}",
        )
        return 1

    try:
        dialogo_login = preparar_dialogo_inicio_sesion(
            entorno.contexto_ui, entorno.persistencia
        )
        resultado = dialogo_login.exec()
        if (
            resultado != DialogoInicioSesion.DialogCode.Accepted
            or dialogo_login.usuario_autenticado is None
        ):
            logger.info("Inicio de sesion cancelado por el usuario.")
            return 0

        ventana = VentanaPrincipal(
            entorno.contexto_ui,
            dialogo_login.usuario_autenticado,
        )
        ventana.showMaximized()
        return int(app.exec())
    finally:
        entorno.cerrar()


def _construir_parser_cli() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="SistemaIndumentaria",
        description="Sistema de gestion para tienda minorista de indumentaria",
    )
    parser.add_argument(
        "--env",
        dest="ruta_env",
        type=Path,
        default=None,
        help="Ruta explicita al archivo .env de configuracion.",
    )
    parser.add_argument(
        "--inicializar-bd",
        action="store_true",
        help="Crea la base de datos PostgreSQL local si no existe y ejecuta las migraciones de Alembic.",
    )
    parser.add_argument(
        "--migrar",
        action="store_true",
        help="Aplica las migraciones de Alembic hasta la revision head.",
    )
    parser.add_argument(
        "--verificar-entorno",
        action="store_true",
        help="Verifica la configuracion, conexion a PostgreSQL y estado de las migraciones.",
    )
    parser.add_argument(
        "--respaldar-bd",
        action="store_true",
        help="Genera un respaldo (pg_dump) de la base de datos PostgreSQL local en backups/.",
    )
    parser.add_argument(
        "--dir-respaldo",
        dest="dir_respaldo",
        type=Path,
        default=None,
        help="Directorio opcional donde guardar el respaldo generado por --respaldar-bd.",
    )
    return parser


def _obtener_ruta_log_defecto() -> Path | None:
    """Devuelve la ruta al archivo de log rotativo en ejecuciones congeladas o con INDUMENTARIA_DATOS_DIR."""
    dir_datos = obtener_directorio_datos_aplicacion()
    if getattr(sys, "frozen", False) or os.getenv("INDUMENTARIA_DATOS_DIR"):
        return dir_datos / "logs" / "sistema_indumentaria.log"
    return None


def _mostrar_error_critico_ui(titulo: str, mensaje: str) -> None:
    """Muestra un QMessageBox critico si el entorno grafico esta disponible (util en .exe con console=False)."""
    if os.getenv("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
        return
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        instancia_app = QApplication.instance()
        if not isinstance(instancia_app, QApplication):
            QApplication(sys.argv)
        QMessageBox.critical(None, titulo, mensaje)
    except Exception:
        logger.debug("No se pudo mostrar el dialogo grafico de error.", exc_info=True)


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada principal para CLI y aplicacion de escritorio."""
    parser = _construir_parser_cli()
    args = parser.parse_args(list(argv) if argv is not None else None)

    ruta_log_defecto = _obtener_ruta_log_defecto()
    es_modo_cli = bool(
        args.inicializar_bd
        or args.migrar
        or args.verificar_entorno
        or args.respaldar_bd
    )

    try:
        configuracion = cargar_configuracion(ruta_env=args.ruta_env)
    except Exception as exc:
        configurar_registro(nivel="ERROR", ruta_archivo_log=ruta_log_defecto)
        logger.exception("Error al cargar la configuracion (.env): %s", exc)
        if sys.stderr is not None:
            print(f"Error al cargar la configuracion: {exc}", file=sys.stderr)
        if not es_modo_cli:
            ruta_referencia = (
                args.ruta_env
                if args.ruta_env is not None
                else obtener_directorio_datos_aplicacion() / ".env"
            )
            _mostrar_error_critico_ui(
                "Error de configuracion",
                "No se pudo iniciar el sistema debido a un error en la configuracion (.env).\n\n"
                f"Detalle: {exc}\n\n"
                f"Revise el archivo de configuracion en:\n{ruta_referencia}",
            )
        return 1

    configurar_registro(
        nivel=configuracion.nivel_log,
        ruta_archivo_log=ruta_log_defecto,
    )

    try:
        if args.inicializar_bd:
            return ejecutar_comando_inicializar_bd(configuracion)
        if args.migrar:
            return ejecutar_comando_migrar(configuracion)
        if args.verificar_entorno:
            return ejecutar_comando_verificar_entorno(configuracion)
        if args.respaldar_bd:
            return ejecutar_comando_respaldar_bd(
                configuracion, directorio_destino=args.dir_respaldo
            )
        return ejecutar_interfaz_grafica(
            configuracion, ruta_env=args.ruta_env
        )
    except Exception as exc:
        logger.exception("Fallo en la ejecucion del sistema: %s", exc)
        if not es_modo_cli:
            _mostrar_error_critico_ui(
                "Error inesperado",
                f"Ocurrio un error inesperado durante la ejecucion del sistema.\n\nDetalle: {exc}",
            )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
