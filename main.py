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
    ejecutar_migraciones,
    inicializar_base_datos,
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
    ClienteServiciosWebARCA,
    EmisionComprobantes,
    ServicioEmisionComprobantes,
    ServiciosWebARCA,
    SimuladorServiciosWebARCA,
)
from logica.caja import ServicioCaja
from logica.catalogo import ServicioCatalogo
from logica.informes import ServicioInformes
from logica.stock import ServicioStock
from logica.usuarios import RolUsuario, ServicioUsuarios
from logica.ventas import (
    DatosComercioImpresion,
    DobleImpresion,
    ImpresoraTermicaEscpos,
    Impresion,
    ServicioVentas,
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
    punto_venta = configuracion.arca_punto_venta or 1
    servicios_web: ServiciosWebARCA

    cert_existe = (
        configuracion.arca_ruta_certificado is not None
        and configuracion.arca_ruta_certificado.is_file()
    )
    key_existe = (
        configuracion.arca_ruta_clave_privada is not None
        and configuracion.arca_ruta_clave_privada.is_file()
    )

    if configuracion.arca_cuit and cert_existe and key_existe:
        assert configuracion.arca_ruta_certificado is not None
        assert configuracion.arca_ruta_clave_privada is not None
        ruta_cache_ta = (
            obtener_directorio_datos_aplicacion() / "certificados" / "ta_wsfe_cache.xml"
        )
        servicios_web = ClienteServiciosWebARCA(
            cuit=configuracion.arca_cuit,
            ruta_certificado=configuracion.arca_ruta_certificado,
            ruta_clave_privada=configuracion.arca_ruta_clave_privada,
            entorno=configuracion.arca_entorno,
            url_wsaa=configuracion.arca_url_wsaa,
            url_wsfev1=configuracion.arca_url_wsfev1,
            ruta_cache_ta=ruta_cache_ta,
        )
        logger.info(
            "Cliente de servicios web de ARCA configurado en entorno '%s' (punto_venta=%d).",
            configuracion.arca_entorno,
            punto_venta,
        )
    else:
        cuit_simulado = (
            "".join(c for c in (configuracion.arca_cuit or "") if c.isdigit())
            or "20304050609"
        )
        servicios_web = SimuladorServiciosWebARCA(cuit=cuit_simulado)
        logger.info(
            "Certificados de ARCA no configurados o ausentes; usando SimuladorServiciosWebARCA en homologacion."
        )

    return ServicioEmisionComprobantes(
        servicios_web=servicios_web,
        punto_venta_defecto=punto_venta,
        monto_tope_sin_identificar=configuracion.arca_monto_tope_sin_identificar,
    )


def construir_proveedor_impresion(configuracion: Configuracion) -> Impresion:
    """Construye el proveedor de impresion termica USB o el doble en memoria si no hay impresora configurada."""
    if (
        configuracion.impresora_usb_id_vendor is not None
        and configuracion.impresora_usb_id_product is not None
    ):
        logger.info(
            "Impresora termica USB configurada (vendor=0x%04x, product=0x%04x).",
            configuracion.impresora_usb_id_vendor,
            configuracion.impresora_usb_id_product,
        )
        return ImpresoraTermicaEscpos.desde_configuracion(configuracion)

    logger.info(
        "Impresora termica USB sin IDs configurados; usando proveedor en memoria (DobleImpresion)."
    )
    return DobleImpresion(
        datos_comercio=DatosComercioImpresion.desde_configuracion(configuracion)
    )


def construir_contexto_aplicacion(
    configuracion: Configuracion,
) -> EntornoEjecucionAplicacion:
    """Ensambla los componentes de acceso a datos, logica de negocio, importacion e integracion ARCA."""
    bd_local, bd_nube = crear_proveedores_desde_configuracion(configuracion)
    persistencia = ServicioPersistencia(
        modo=configuracion.modo_bd,
        bd_local=bd_local,
        bd_nube=bd_nube,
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
    """Crea el dialogo de inicio de sesion y selecciona la pestana de Primer Administrador si la base esta vacia."""
    dialogo = DialogoInicioSesion(contexto_ui.gestion_usuarios)
    if not existe_administrador_registrado(persistencia):
        dialogo.pestanas.setCurrentIndex(1)
    else:
        dialogo.pestanas.setCurrentIndex(0)
    return dialogo


def ejecutar_comando_inicializar_bd(configuracion: Configuracion) -> int:
    """Crea la base de datos local si no existe y aplica todas las migraciones de Alembic."""
    creada = inicializar_base_datos(configuracion.url_bd_local, revision="head")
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


def ejecutar_interfaz_grafica(configuracion: Configuracion) -> int:
    """Inicializa la aplicacion PySide6, autentica al usuario y muestra la ventana principal."""
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Sistema de Indumentaria")
    aplicar_tema_aplicacion(app)

    try:
        inicializar_base_datos(configuracion.url_bd_local, revision="head")
        if (
            configuracion.modo_bd == ModoBaseDatos.NUBE
            and configuracion.url_bd_nube
        ):
            ejecutar_migraciones(configuracion.url_bd_nube, revision="head")
        entorno = construir_contexto_aplicacion(configuracion)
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
        ventana.show()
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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada principal para CLI y aplicacion de escritorio."""
    parser = _construir_parser_cli()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        configuracion = cargar_configuracion(ruta_env=args.ruta_env)
    except Exception as exc:
        print(f"Error al cargar la configuracion: {exc}", file=sys.stderr)
        return 1

    ruta_log_defecto: Path | None = None
    dir_datos = obtener_directorio_datos_aplicacion()
    if getattr(sys, "frozen", False) or os.getenv("INDUMENTARIA_DATOS_DIR"):
        ruta_log_defecto = dir_datos / "logs" / "sistema_indumentaria.log"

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
        return ejecutar_interfaz_grafica(configuracion)
    except Exception as exc:
        logger.exception("Fallo en la ejecucion del sistema: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
