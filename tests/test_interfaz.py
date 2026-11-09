"""Pruebas de integracion punta a punta para las pantallas de la Interfaz de usuario (PySide6)."""

from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel
from sqlalchemy import create_engine, text

from acceso_datos import (
    ProveedorBaseDatosLocal,
    ServicioPersistencia,
    ejecutar_migraciones,
    revertir_migraciones,
)
from configuracion import ModoBaseDatos, ZONA_HORARIA
from importacion import AnalizadorArchivosColeccion
from logica.caja import MedioPago, ServicioCaja
from logica.catalogo import ServicioCatalogo
from logica.informes import (
    ServicioInformes,
    TipoPeriodoInforme,
)
from logica.stock import ServicioStock
from logica.usuarios import Permiso, RolUsuario, ServicioUsuarios
from logica.ventas import (
    DobleEmisionComprobantes,
    DobleImpresion,
    ServicioVentas,
    TipoComprobanteVenta,
)
from ui import (
    ContextoServiciosUI,
    DialogoInicioSesion,
    VentanaPrincipal,
)


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provee la instancia unica de QApplication en modo headless para las pruebas."""
    instancia = QApplication.instance()
    if instancia is None:
        instancia = QApplication([])
    assert isinstance(instancia, QApplication)
    return instancia


@pytest.fixture(scope="module")
def url_postgresql_ui() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de Interfaz."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_ui_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55441",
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
        with (dir_datos / "postgresql.conf").open(
            "a", encoding="utf-8"
        ) as cfg_pg:
            cfg_pg.write(f"\nunix_socket_directories = '{dir_socket}'\n")
            cfg_pg.write("listen_addresses = ''\n")
            cfg_pg.write("port = 55441\n")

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

        subprocess.run(
            ["createdb", "-h", str(dir_socket), "-p", "55441", "indumentaria_ui_test"],
            check=True,
            capture_output=True,
            text=True,
            env=entorno_pg,
        )

        yield f"postgresql+psycopg:///indumentaria_ui_test?host={dir_socket}&port=55441&user=postgres"
    finally:
        if (dir_datos / "postmaster.pid").exists():
            subprocess.run(
                ["pg_ctl", "-D", str(dir_datos), "-m", "immediate", "stop"],
                check=False,
                capture_output=True,
            )
        shutil.rmtree(directorio_temporal, ignore_errors=True)


@pytest.fixture()
def entorno_ui(
    url_postgresql_ui: str,
) -> Iterator[
    tuple[ContextoServiciosUI, DobleEmisionComprobantes, DobleImpresion]
]:
    """Prepara una base limpia y cablea los 6 servicios de la logica dentro de ContextoServiciosUI."""
    motor_limpieza = create_engine(url_postgresql_ui)
    try:
        with motor_limpieza.begin() as conexion:
            conexion.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            conexion.execute(text("CREATE SCHEMA public"))
    finally:
        motor_limpieza.dispose()

    ejecutar_migraciones(url_postgresql_ui)
    proveedor_local = ProveedorBaseDatosLocal(url_postgresql_ui)
    persistencia = ServicioPersistencia(
        modo=ModoBaseDatos.LOCAL,
        bd_local=proveedor_local,
    )

    servicio_usuarios = ServicioUsuarios(persistencia)
    servicio_stock = ServicioStock(persistencia, servicio_usuarios)
    analizador = AnalizadorArchivosColeccion()
    servicio_catalogo = ServicioCatalogo(
        persistencia,
        servicio_usuarios,
        servicio_stock,
        analizador,
    )
    servicio_stock.configurar_catalogo(servicio_catalogo)

    servicio_caja = ServicioCaja(persistencia, servicio_usuarios)
    doble_arca = DobleEmisionComprobantes()
    doble_impresion = DobleImpresion()

    servicio_ventas = ServicioVentas(
        persistencia=persistencia,
        gestion_usuarios=servicio_usuarios,
        gestion_catalogo=servicio_catalogo,
        gestion_stock=servicio_stock,
        gestion_caja=servicio_caja,
        emision_comprobantes=doble_arca,
        impresion=doble_impresion,
    )
    servicio_informes = ServicioInformes(persistencia, servicio_usuarios)

    contexto = ContextoServiciosUI(
        gestion_usuarios=servicio_usuarios,
        gestion_catalogo=servicio_catalogo,
        gestion_stock=servicio_stock,
        gestion_caja=servicio_caja,
        gestion_ventas=servicio_ventas,
        consulta_informes=servicio_informes,
    )

    try:
        yield contexto, doble_arca, doble_impresion
    finally:
        proveedor_local.cerrar()
        revertir_migraciones(url_postgresql_ui, "base")


def test_login_primer_admin_y_visibilidad_por_rol(
    qapp: QApplication,
    entorno_ui: tuple[ContextoServiciosUI, DobleEmisionComprobantes, DobleImpresion],
) -> None:
    """Verifica el alta del primer Administrador desde Login, gestion de usuarios (CU 6.13) y permisos visibles por rol."""
    contexto, _, _ = entorno_ui

    # 1. Crear primer Administrador desde DialogoInicioSesion
    dialogo = DialogoInicioSesion(contexto.gestion_usuarios)
    assert dialogo.pestanas.count() == 2
    assert dialogo.pestanas.tabText(1) == "Primer Administrador"
    dialogo.campo_admin_identificador.setText("admin")
    dialogo.campo_admin_nombre.setText("Ana Administradora")
    dialogo.campo_admin_clave.setText("ClaveAdmin123!")
    admin = dialogo.registrar_primer_administrador()
    assert admin is not None
    assert admin.rol == RolUsuario.ADMINISTRADOR
    assert dialogo.pestanas.count() == 1

    # Intentar registrar otro "primer administrador" sin actor debe fallar y la pestana no se muestra
    dialogo2 = DialogoInicioSesion(contexto.gestion_usuarios)
    assert dialogo2.pestanas.count() == 1
    assert "Primer Administrador" not in [
        dialogo2.pestanas.tabText(i) for i in range(dialogo2.pestanas.count())
    ]
    dialogo2.campo_admin_identificador.setText("otro_admin")
    dialogo2.campo_admin_nombre.setText("Otro")
    dialogo2.campo_admin_clave.setText("Clave123!")
    assert dialogo2.registrar_primer_administrador() is None
    assert dialogo2.ultimo_error != ""

    # 2. Abrir VentanaPrincipal como Administrador: ve las 14 pantallas del sistema
    ventana = VentanaPrincipal(contexto, admin)
    assert len(ventana.permisos_visibles) == 14
    assert Permiso.GESTIONAR_USUARIOS in ventana.permisos_visibles
    assert Permiso.GESTIONAR_PROMOCIONES in ventana.permisos_visibles
    assert Permiso.IMPORTAR_COLECCION in ventana.permisos_visibles
    assert Permiso.CONSULTAR_INFORMES in ventana.permisos_visibles
    assert Permiso.CONFIGURAR_ARCA in ventana.permisos_visibles

    # 3. CU 6.13 Gestionar usuarios desde la pantalla
    assert ventana.ir_a_caso_de_uso(Permiso.GESTIONAR_USUARIOS) is True
    p_usr = ventana.pantalla_gestionar_usuarios
    usuarios_iniciales = p_usr.cargar_usuarios()
    assert len(usuarios_iniciales) == 1

    # Extension 3b: intentar desactivar al unico Administrador activo se rechaza
    p_usr.seleccionar_usuario_para_edicion(admin)
    assert p_usr.ejecutar_desactivacion_usuario() is None
    assert "ultimo Administrador" in p_usr.ultimo_error

    # Dar de alta un Vendedor
    p_usr.limpiar_formulario()
    p_usr.campo_identificador.setText("vendedor1")
    p_usr.campo_nombre.setText("Valeria Vendedora")
    p_usr.campo_clave.setText("ClaveVend123!")
    idx_vend = p_usr.combo_rol.findData(RolUsuario.VENDEDOR.value)
    p_usr.combo_rol.setCurrentIndex(idx_vend)
    vendedor = p_usr.ejecutar_alta_usuario()
    assert vendedor is not None
    assert vendedor.rol == RolUsuario.VENDEDOR
    assert p_usr.tabla_usuarios.rowCount() == 2

    # Extension 3a: identificador duplicado
    assert p_usr.ejecutar_alta_usuario() is None
    assert "ya existe" in p_usr.ultimo_error

    # Modificar nombre del vendedor
    p_usr.seleccionar_usuario_para_edicion(vendedor)
    p_usr.campo_nombre.setText("Valeria Vendedora Senior")
    vendedor_mod = p_usr.ejecutar_modificacion_usuario()
    assert vendedor_mod is not None
    assert vendedor_mod.nombre == "Valeria Vendedora Senior"

    # Desactivar y reactivar al vendedor
    vendedor_des = p_usr.ejecutar_desactivacion_usuario()
    assert vendedor_des is not None and not vendedor_des.activo
    vendedor_rea = p_usr.ejecutar_reactivacion_usuario()
    assert vendedor_rea is not None and vendedor_rea.activo

    # 4. Iniciar sesion como Vendedor y verificar visibilidad en VentanaPrincipal
    dialogo_login = DialogoInicioSesion(contexto.gestion_usuarios)
    dialogo_login.campo_identificador.setText("vendedor1")
    dialogo_login.campo_clave.setText("ClaveVend123!")
    vendedor_autenticado = dialogo_login.iniciar_sesion()
    assert vendedor_autenticado is not None

    ventana.cambiar_usuario(vendedor_autenticado)
    assert ventana.permisos_visibles == {
        Permiso.CONSULTAR_CATALOGO,
        Permiso.ABRIR_CAJA,
        Permiso.REALIZAR_VENTA,
        Permiso.REALIZAR_CAMBIO,
        Permiso.CERRAR_CAJA,
    }
    # El Vendedor no puede navegar a pantallas de Administrador
    assert ventana.ir_a_caso_de_uso(Permiso.GESTIONAR_PRODUCTOS) is False
    assert ventana.ir_a_caso_de_uso(Permiso.ANULAR_VENTA) is False
    assert ventana.ir_a_caso_de_uso(Permiso.CONSULTAR_INFORMES) is False


def test_recorrido_catalogo_importacion_stock_y_recepcion(
    qapp: QApplication,
    entorno_ui: tuple[ContextoServiciosUI, DobleEmisionComprobantes, DobleImpresion],
    tmp_path: Path,
) -> None:
    """Recorre CU 6.6 (Importar), CU 6.7 (Gestionar productos), CU 6.9 (Ajustar stock), CU 6.8 (Recepcion) y CU 6.5 (Consultar)."""
    contexto, _, _ = entorno_ui

    admin = contexto.gestion_usuarios.crear_usuario(
        "admin", "Admin", "Admin123!", RolUsuario.ADMINISTRADOR
    )
    vendedor = contexto.gestion_usuarios.crear_usuario(
        "vend", "Vendedor", "Vend123!", RolUsuario.VENDEDOR, actor_id=admin.id
    )
    ventana = VentanaPrincipal(contexto, admin)

    # 1. CU 6.6 Importar coleccion desde archivo CSV
    archivo_csv = tmp_path / "coleccion_otoño.csv"
    archivo_csv.write_text(
        "codigo,nombre,categoria,talle,precio_compra,precio_venta\n"
        "REM-001-S,Remera Basica,Remeras,S,5000.00,12000.00\n"
        "REM-001-M,Remera Basica,Remeras,M,5000.00,12000.00\n"
        "FILA-MALA,Sin Precio,Remeras,L,no_es_numero,12000.00\n",
        encoding="utf-8",
    )
    ventana.ir_a_caso_de_uso(Permiso.IMPORTAR_COLECCION)
    p_imp = ventana.pantalla_importar_coleccion
    p_imp.campo_ruta_archivo.setText(str(archivo_csv))
    resumen_imp = p_imp.ejecutar_importacion()
    assert resumen_imp is not None
    assert resumen_imp.creados == 2
    assert resumen_imp.con_error == 1
    assert p_imp.tabla_errores.rowCount() == 1

    # 2. CU 6.7 Gestionar productos: alta, modificacion y desactivacion
    ventana.ir_a_caso_de_uso(Permiso.GESTIONAR_PRODUCTOS)
    p_prod = ventana.pantalla_gestionar_productos
    p_prod.campo_codigo.setText("CAM-010-U")
    p_prod.campo_nombre.setText("Campera Abrigo")
    p_prod.campo_categoria.setText("Camperas")
    p_prod.campo_talle.setText("U")
    p_prod.campo_precio_compra.setText("20000.00")
    p_prod.campo_precio_venta.setText("45000.00")
    creado = p_prod.ejecutar_alta_producto()
    assert creado is not None
    assert creado.stock == 0

    # Modificar precio de venta
    p_prod.campo_precio_venta.setText("48000.00")
    modificado = p_prod.ejecutar_modificacion_producto()
    assert modificado is not None
    assert modificado.precio_venta == Decimal("48000.00")

    # 3. CU 6.9 Ajustar stock (individual con lector returnPressed + carga inicial por lote)
    ventana.ir_a_caso_de_uso(Permiso.AJUSTAR_STOCK)
    p_stk = ventana.pantalla_ajustar_stock
    p_stk.campo_codigo.setText("REM-001-S")
    p_stk.campo_codigo.returnPressed.emit()
    assert p_stk.stock_actual_consultado == 0

    p_stk.campo_cantidad_nueva.setText("15")
    p_stk.campo_motivo.setText("Recuento inicial")
    p_stk.casilla_es_carga_inicial.setChecked(True)
    ajuste = p_stk.confirmar_ajuste_individual()
    assert ajuste is not None
    assert ajuste.cantidad_nueva == 15

    # Carga inicial por lote (Extension 3a)
    p_stk.campo_lote_codigo.setText("CAM-010-U")
    p_stk.campo_lote_cantidad.setText("5")
    p_stk.agregar_item_carga_inicial()
    ajustes_lote = p_stk.confirmar_carga_inicial_lote()
    assert ajustes_lote is not None and len(ajustes_lote) == 1
    assert ajustes_lote[0].cantidad_nueva == 5

    # Desactivar CAM-010-U desde Gestionar productos pone su stock en 0 y luego lo reactivamos
    ventana.ir_a_caso_de_uso(Permiso.GESTIONAR_PRODUCTOS)
    p_prod.campo_codigo.setText("CAM-010-U")
    desact = p_prod.ejecutar_desactivacion_producto()
    assert desact is not None and not desact.activo and desact.stock == 0
    react = p_prod.ejecutar_reactivacion_producto()
    assert react is not None and react.activo and react.stock == 0

    # 4. CU 6.8 Registrar recepcion de mercaderia (con codigo existente + codigo nuevo Extension 4a)
    ventana.ir_a_caso_de_uso(Permiso.REGISTRAR_RECEPCION)
    p_rec = ventana.pantalla_recepcion_mercaderia
    p_rec.campo_proveedor.setText("Textil Sur")
    p_rec.campo_numero_boleta.setText("BOL-0001")

    # Item 1: codigo existente escaneado con lector (returnPressed)
    p_rec.campo_codigo_item.setText("REM-001-M")
    p_rec.campo_cantidad_item.setValue(8)
    p_rec.campo_codigo_item.returnPressed.emit()
    assert len(p_rec.items_pendientes) == 1

    # Item 2: codigo inexistente -> habilita Extension 4a en el momento
    p_rec.campo_codigo_item.setText("JEAN-099-40")
    p_rec.campo_cantidad_item.setValue(6)
    p_rec.campo_codigo_item.returnPressed.emit()
    assert not p_rec.grupo_alta_en_recepcion.isHidden()

    p_rec.campo_alta_nombre.setText("Jean Clasico")
    p_rec.campo_alta_categoria.setText("Pantalones")
    p_rec.campo_alta_talle.setText("40")
    p_rec.campo_alta_precio_compra.setText("14000.00")
    p_rec.campo_alta_precio_venta.setText("32000.00")
    p_rec.confirmar_item_con_datos_alta()
    assert len(p_rec.items_pendientes) == 2

    recepcion = p_rec.confirmar_recepcion()
    assert recepcion is not None
    assert len(recepcion.items) == 2

    # 5. CU 6.5 Consultar productos, stock y precios (como Admin y como Vendedor)
    ventana.ir_a_caso_de_uso(Permiso.CONSULTAR_CATALOGO)
    p_con = ventana.pantalla_consulta_catalogo
    p_con.campo_criterio.setText("JEAN-099-40")
    p_con.campo_criterio.returnPressed.emit()
    assert len(p_con.productos_mostrados) == 1
    assert p_con.productos_mostrados[0].stock == 6
    assert p_con.productos_mostrados[0].precio_compra == Decimal("14000.00")
    assert not p_con.tabla_productos.isColumnHidden(6)

    # Cambiar a Vendedor: precio_compra es None y columna oculta
    ventana.cambiar_usuario(vendedor)
    p_con.campo_criterio.setText("JEAN-099-40")
    p_con.buscar_productos()
    assert len(p_con.productos_mostrados) == 1
    assert p_con.productos_mostrados[0].precio_compra is None
    assert p_con.tabla_productos.isColumnHidden(6)


def test_recorrido_caja_ventas_cambios_anulacion_e_informes(
    qapp: QApplication,
    entorno_ui: tuple[ContextoServiciosUI, DobleEmisionComprobantes, DobleImpresion],
) -> None:
    """Recorre de punta a punta CU 6.3, CU 6.1 (con atajos y fallas ARCA), CU 6.2, CU 6.10, CU 6.12 y CU 6.4."""
    contexto, doble_arca, doble_impresion = entorno_ui

    admin = contexto.gestion_usuarios.crear_usuario(
        "admin", "Admin", "Admin123!", RolUsuario.ADMINISTRADOR
    )
    vendedor = contexto.gestion_usuarios.crear_usuario(
        "vend", "Vendedor", "Vend123!", RolUsuario.VENDEDOR, actor_id=admin.id
    )

    # Preparar catalogo y stock
    contexto.gestion_catalogo.crear_producto(
        "REM-100-S",
        "Remera Algodon",
        "Remeras",
        "S",
        Decimal("4000.00"),
        Decimal("10000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_catalogo.crear_producto(
        "BUZ-200-M",
        "Buzo Hoodie",
        "Buzos",
        "M",
        Decimal("10000.00"),
        Decimal("25000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_catalogo.crear_producto(
        "SIN-STK-L",
        "Pantalon Agotado",
        "Pantalones",
        "L",
        Decimal("8000.00"),
        Decimal("18000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_stock.ajustar_stock(
        "REM-100-S", 10, "Inicial", actor_id=admin.id, es_carga_inicial=True
    )
    contexto.gestion_stock.ajustar_stock(
        "BUZ-200-M", 10, "Inicial", actor_id=admin.id, es_carga_inicial=True
    )

    ventana = VentanaPrincipal(contexto, vendedor)

    # 1. CU 6.3 Abrir caja (como Vendedor)
    ventana.ir_a_caso_de_uso(Permiso.ABRIR_CAJA)
    p_abr = ventana.pantalla_abrir_caja
    p_abr.campo_monto_inicial.setText("5000.00")
    jornada = p_abr.ejecutar_apertura()
    assert jornada is not None
    assert jornada.monto_inicial_efectivo == Decimal("5000.00")

    # Extension 2a: intentar abrir de nuevo rechaza
    assert p_abr.ejecutar_apertura() is None
    assert "abierta" in p_abr.ultimo_error.lower()

    # 2. CU 6.1 Realizar una venta (con atajos de teclado, pagos multiples y extensiones)
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA)
    p_ven = ventana.pantalla_venta

    # Atajo F2 inicia venta y pone foco en codigo
    p_ven.activar_atajo_foco_codigo()
    assert p_ven.venta_en_curso is not None

    # Extension 2b como Vendedor: producto con stock 0 se bloquea sin ofrecer ajuste
    p_ven.campo_codigo_producto.setText("SIN-STK-L")
    p_ven.campo_codigo_producto.returnPressed.emit()
    assert p_ven.grupo_ajuste_stock_bloqueado.isHidden()
    assert "Stock insuficiente" in p_ven.ultimo_error

    # Agregar REM-100-S escaneando con Enter (lector HID)
    p_ven.campo_codigo_producto.setText("REM-100-S")
    p_ven.campo_codigo_producto.returnPressed.emit()
    assert p_ven.venta_en_curso is not None
    assert p_ven.venta_en_curso.total == Decimal("10000.00")

    # Atajo F5 selecciona Factura B
    p_ven.activar_atajo_factura_b()
    assert (
        p_ven.venta_en_curso.tipo_comprobante == TipoComprobanteVenta.FACTURA_B
    )

    # Extension 6a: pago insuficiente
    p_ven.campo_importe_pago.setText("4000.00")
    p_ven.agregar_pago_desde_campo()
    assert p_ven.confirmar_venta_actual() is None
    assert "no cubren el total" in p_ven.ultimo_error

    # Completar con segundo medio de pago (Transferencia 6000.00) usando atajo F6
    idx_transf = p_ven.combo_medio_pago.findData(MedioPago.TRANSFERENCIA.value)
    p_ven.combo_medio_pago.setCurrentIndex(idx_transf)
    p_ven.activar_atajo_foco_pago()
    assert p_ven.campo_importe_pago.text() == "6000.00"
    p_ven.agregar_pago_desde_campo()

    # Extension 7a: simular falla de ARCA al confirmar Factura B y reintentar con exito
    doble_arca.fallar_emision = True
    assert p_ven.confirmar_venta_actual() is None
    assert not p_ven.grupo_contingencia_arca.isHidden()

    doble_arca.fallar_emision = False
    venta_1 = p_ven.reintentar_confirmacion_factura_b()
    assert venta_1 is not None
    assert venta_1.comprobante.cae is not None
    assert len(doble_impresion.comprobantes_impresos) == 1

    # Segunda venta (como Administrador): probar Extension 2b (ajuste rapido en venta) y Extension 7a (pasar a ticket no fiscal)
    ventana.cambiar_usuario(admin)
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA)
    p_ven.activar_atajo_foco_codigo()
    p_ven.campo_codigo_producto.setText("SIN-STK-L")
    p_ven.campo_codigo_producto.returnPressed.emit()
    # Como es Administrador, se ofrece el ajuste de stock en el momento
    assert not p_ven.grupo_ajuste_stock_bloqueado.isHidden()
    p_ven.campo_nueva_cantidad_stock.setValue(4)
    ajuste_en_venta = p_ven.ejecutar_ajuste_stock_desde_venta()
    assert ajuste_en_venta is not None and ajuste_en_venta.cantidad_nueva == 4
    assert p_ven.venta_en_curso is not None
    assert len(p_ven.venta_en_curso.items) == 1
    assert p_ven.venta_en_curso.total == Decimal("18000.00")

    p_ven.activar_atajo_factura_b()
    idx_ef = p_ven.combo_medio_pago.findData(MedioPago.EFECTIVO.value)
    p_ven.combo_medio_pago.setCurrentIndex(idx_ef)
    p_ven.activar_atajo_foco_pago()
    p_ven.agregar_pago_desde_campo()

    # Falla ARCA -> elegir emitir Ticket no fiscal en su lugar (Extension 7a -> 4a)
    doble_arca.fallar_emision = True
    assert p_ven.confirmar_venta_actual() is None
    venta_2 = p_ven.confirmar_como_ticket_no_fiscal()
    doble_arca.fallar_emision = False
    assert venta_2 is not None
    assert (
        venta_2.comprobante.tipo_comprobante
        == TipoComprobanteVenta.TICKET_NO_FISCAL
    )

    # 3. CU 6.2 Realizar un cambio sobre venta_1 (facturada) llevando BUZ-200-M ($25000)
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_CAMBIO)
    p_cam = ventana.pantalla_cambio
    p_cam.campo_id_venta_origen.setText(str(venta_1.id))
    encontrada = p_cam.buscar_venta_original()
    assert encontrada is not None
    cambio_ini = p_cam.seleccionar_prenda_a_devolver()
    assert cambio_ini is not None
    assert cambio_ini.saldo_a_favor == Decimal("10000.00")

    # Agregar prenda nueva por lector (returnPressed)
    p_cam.campo_codigo_nuevo.setText("BUZ-200-M")
    p_cam.campo_codigo_nuevo.returnPressed.emit()
    assert p_cam.cambio_en_curso is not None
    assert p_cam.cambio_en_curso.diferencia_a_pagar == Decimal("15000.00")

    # Registrar pago de la diferencia ($15000 en Debito)
    idx_deb = p_cam.combo_medio_pago_cambio.findData(MedioPago.DEBITO.value)
    p_cam.combo_medio_pago_cambio.setCurrentIndex(idx_deb)
    p_cam.campo_importe_pago_cambio.setText("15000.00")
    p_cam.agregar_pago_diferencia()

    # Extension 10a: falla de ARCA al emitir Nota de Credito B -> solo ofrece reintentar
    doble_arca.fallar_emision = True
    assert p_cam.confirmar_cambio_actual() is None
    assert not p_cam.grupo_contingencia_arca_cambio.isHidden()
    assert p_cam.boton_ticket_nueva_venta_cambio.isHidden()

    doble_arca.fallar_emision = False
    resultado_cambio = p_cam.reintentar_confirmacion_cambio()
    assert resultado_cambio is not None
    assert resultado_cambio.nota_credito is not None
    assert resultado_cambio.diferencia_abonada == Decimal("15000.00")

    # 4. CU 6.10 Anular una venta (anulamos venta_2)
    ventana.ir_a_caso_de_uso(Permiso.ANULAR_VENTA)
    p_anu = ventana.pantalla_anular_venta
    p_anu.campo_id_venta.setText(str(venta_2.id))
    p_anu.buscar_venta()
    anulacion = p_anu.confirmar_anulacion()
    assert anulacion is not None
    assert anulacion.venta.estado == "anulada"

    # Extension 3a: intentar anular de nuevo la misma venta falla
    assert p_anu.confirmar_anulacion() is None
    assert "anulada" in p_anu.ultimo_error.lower()

    # 5. CU 6.12 Consultar informes de ventas (jornada, semanal y mensual)
    ventana.ir_a_caso_de_uso(Permiso.CONSULTAR_INFORMES)
    p_inf = ventana.pantalla_informes
    p_inf.cargar_id_jornada_abierta()
    inf_jornada = p_inf.generar_informe()
    assert inf_jornada is not None
    assert inf_jornada.es_parcial is True
    assert p_inf.tabla_movimientos.rowCount() >= 4

    # Informe semanal y mensual
    idx_sem = p_inf.combo_tipo_periodo.findData(TipoPeriodoInforme.SEMANAL.value)
    p_inf.combo_tipo_periodo.setCurrentIndex(idx_sem)
    inf_semanal = p_inf.generar_informe()
    assert inf_semanal is not None and not inf_semanal.sin_movimientos

    idx_men = p_inf.combo_tipo_periodo.findData(TipoPeriodoInforme.MENSUAL.value)
    p_inf.combo_tipo_periodo.setCurrentIndex(idx_men)
    hoy = datetime.now(tz=ZONA_HORARIA).date()
    p_inf.campo_anio.setValue(hoy.year)
    p_inf.campo_mes.setValue(hoy.month)
    inf_mensual = p_inf.generar_informe()
    assert inf_mensual is not None and not inf_mensual.sin_movimientos

    # 6. CU 6.4 Cerrar caja (probando primero bloqueo con venta en curso Extension 1a)
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA)
    p_ven.iniciar_nueva_venta()

    ventana.ir_a_caso_de_uso(Permiso.CERRAR_CAJA)
    p_cer = ventana.pantalla_cerrar_caja
    p_cer.autocompletar_con_esperado()
    assert p_cer.confirmar_cierre_caja() is None
    assert "en curso" in p_cer.ultimo_error.lower()

    # Cancelar la venta en curso con atajo Esc y cerrar la caja
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA)
    p_ven.cancelar_venta_actual()

    ventana.ir_a_caso_de_uso(Permiso.CERRAR_CAJA)
    p_cer.autocompletar_con_esperado()
    resumen_arq = p_cer.previsualizar_arqueo()
    assert resumen_arq is not None
    assert resumen_arq.tiene_diferencias is False

    jornada_cerrada = p_cer.confirmar_cierre_caja()
    assert jornada_cerrada is not None
    assert jornada_cerrada.abierta is False


def test_extensiones_adicionales_en_pantallas_ui(
    qapp: QApplication,
    entorno_ui: tuple[ContextoServiciosUI, DobleEmisionComprobantes, DobleImpresion],
) -> None:
    """Verifica desvio de stock 0 con navegacion cruzada, prenda anterior al sistema, cambio menor al saldo, falla NC en anulacion y arqueo con diferencias."""
    contexto, doble_arca, _ = entorno_ui

    admin = contexto.gestion_usuarios.crear_usuario(
        "admin", "Admin", "Admin123!", RolUsuario.ADMINISTRADOR
    )
    contexto.gestion_catalogo.crear_producto(
        "PRENDA-BARATA",
        "Medias Cortas",
        "Accesorios",
        "U",
        Decimal("1000.00"),
        Decimal("3000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_catalogo.crear_producto(
        "PRENDA-CARA",
        "Tapado Invierno",
        "Abrigos",
        "M",
        Decimal("30000.00"),
        Decimal("60000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_catalogo.crear_producto(
        "PRENDA-CERO",
        "Bufanda Lana",
        "Accesorios",
        "U",
        Decimal("2500.00"),
        Decimal("7000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_stock.ajustar_stock(
        "PRENDA-BARATA", 10, "Inicial", actor_id=admin.id, es_carga_inicial=True
    )
    contexto.gestion_stock.ajustar_stock(
        "PRENDA-CARA", 10, "Inicial", actor_id=admin.id, es_carga_inicial=True
    )

    ventana = VentanaPrincipal(contexto, admin)

    # 1. Informe mensual de un anio sin movimientos (CU 6.12 Extension 3a)
    ventana.ir_a_caso_de_uso(Permiso.CONSULTAR_INFORMES)
    p_inf = ventana.pantalla_informes
    idx_men = p_inf.combo_tipo_periodo.findData(TipoPeriodoInforme.MENSUAL.value)
    p_inf.combo_tipo_periodo.setCurrentIndex(idx_men)
    p_inf.campo_anio.setValue(2020)
    p_inf.campo_mes.setValue(1)
    inf_vacio = p_inf.generar_informe()
    assert inf_vacio is not None
    assert inf_vacio.sin_movimientos is True
    assert "No se registraron movimientos" in p_inf.ultimo_mensaje

    # 2. Abrir caja
    ventana.ir_a_caso_de_uso(Permiso.ABRIR_CAJA)
    ventana.pantalla_abrir_caja.ejecutar_apertura()

    # 3. Venta: Extension 2a (codigo inexistente) y Extension 2b con navegacion a PantallaAjustarStock y retorno automatico
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA)
    p_ven = ventana.pantalla_venta
    p_ven.iniciar_nueva_venta()

    p_ven.campo_codigo_producto.setText("CODIGO-NO-EXISTE")
    p_ven.agregar_producto_desde_campo()
    assert "no existe" in p_ven.ultimo_error.lower()

    p_ven.campo_codigo_producto.setText("PRENDA-CERO")
    p_ven.agregar_producto_desde_campo()
    assert not p_ven.grupo_ajuste_stock_bloqueado.isHidden()

    # Navegar a la pantalla Ajustar stock desde el bloqueo y al confirmar volver a la venta
    p_ven.boton_ir_pantalla_stock.click()
    assert ventana.permiso_pantalla_actual() == Permiso.AJUSTAR_STOCK
    p_stk = ventana.pantalla_ajustar_stock
    assert p_stk.campo_codigo.text() == "PRENDA-CERO"
    p_stk.campo_cantidad_nueva.setText("5")
    p_stk.confirmar_ajuste_individual()
    # Retorno automatico a la pantalla de venta con el codigo cargado
    assert ventana.permiso_pantalla_actual() == Permiso.REALIZAR_VENTA
    assert p_ven.campo_codigo_producto.text() == "PRENDA-CERO"
    p_ven.agregar_producto_desde_campo()
    assert p_ven.venta_en_curso is not None
    assert len(p_ven.venta_en_curso.items) == 1

    # Aplicar descuento del 10%, pagar y confirmar con Factura B
    p_ven.campo_porcentaje_descuento.setText("10")
    p_ven.aplicar_descuento_porcentual()
    assert p_ven.venta_en_curso.total == Decimal("6300.00")
    p_ven.activar_atajo_factura_b()
    p_ven.activar_atajo_foco_pago()
    p_ven.agregar_pago_desde_campo()
    venta_facturada = p_ven.confirmar_venta_actual()
    assert venta_facturada is not None

    # 4. Cambio: Extension 2c (prenda anterior al sistema con saldo manual), Extension 7a (menor al saldo) y Extension 11a (falla Factura B nueva)
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_CAMBIO)
    p_cam = ventana.pantalla_cambio
    p_cam.casilla_anterior_sistema.setChecked(True)
    p_cam.campo_codigo_prenda_devuelta.setText("PRENDA-CARA")
    p_cam.campo_saldo_manual.setText("50000.00")
    cambio_ant = p_cam.seleccionar_prenda_a_devolver()
    assert cambio_ant is not None
    assert cambio_ant.es_anterior_al_sistema is True
    assert cambio_ant.saldo_a_favor == Decimal("50000.00")

    # Extension 7a: agregar solo PRENDA-BARATA ($3000) e intentar confirmar -> rechaza por no cubrir saldo
    p_cam.campo_codigo_nuevo.setText("PRENDA-BARATA")
    p_cam.agregar_prenda_nueva_desde_campo()
    assert p_cam.confirmar_cambio_actual() is None
    assert "no cubre el saldo" in p_cam.ultimo_error

    # Agregar PRENDA-CARA ($60000) -> total $63000, diferencia $13000
    p_cam.campo_codigo_nuevo.setText("PRENDA-CARA")
    p_cam.agregar_prenda_nueva_desde_campo()
    assert p_cam.cambio_en_curso is not None
    assert p_cam.cambio_en_curso.diferencia_a_pagar == Decimal("13000.00")

    idx_fb = p_cam.combo_comprobante_cambio.findData(
        TipoComprobanteVenta.FACTURA_B.value
    )
    p_cam.combo_comprobante_cambio.setCurrentIndex(idx_fb)
    p_cam.campo_importe_pago_cambio.setText("13000.00")
    p_cam.agregar_pago_diferencia()

    # Extension 11a: falla ARCA al emitir la nueva Factura B -> permite emitir Ticket no fiscal
    doble_arca.fallar_emision = True
    assert p_cam.confirmar_cambio_actual() is None
    assert not p_cam.boton_ticket_nueva_venta_cambio.isHidden()
    cambio_res = p_cam.confirmar_cambio_con_ticket_no_fiscal()
    doble_arca.fallar_emision = False
    assert cambio_res is not None
    assert (
        cambio_res.venta_nueva.comprobante.tipo_comprobante
        == TipoComprobanteVenta.TICKET_NO_FISCAL
    )

    # 5. Anular una venta facturada: Extension 5a (falla ARCA en Nota de Credito B y reintento exitoso)
    ventana.ir_a_caso_de_uso(Permiso.ANULAR_VENTA)
    p_anu = ventana.pantalla_anular_venta
    p_anu.campo_id_venta.setText(str(venta_facturada.id))
    p_anu.buscar_venta()

    doble_arca.fallar_emision = True
    assert p_anu.confirmar_anulacion() is None
    assert not p_anu.grupo_contingencia_nc.isHidden()

    doble_arca.fallar_emision = False
    anulacion_ok = p_anu.confirmar_anulacion()
    assert anulacion_ok is not None
    assert anulacion_ok.nota_credito is not None

    # 6. Cerrar caja con diferencia en arqueo (Extension 4a)
    ventana.ir_a_caso_de_uso(Permiso.CERRAR_CAJA)
    p_cer = ventana.pantalla_cerrar_caja
    p_cer.cargar_esperado_arqueo()
    p_cer.campos_contado[MedioPago.EFECTIVO].setText("100.00")
    prev = p_cer.previsualizar_arqueo()
    assert prev is not None and prev.tiene_diferencias is True
    cerrada_dif = p_cer.confirmar_cierre_caja()
    assert cerrada_dif is not None and cerrada_dif.tiene_diferencias is True


def test_rediseno_layout_general_navegacion_y_badges(
    qapp: QApplication,
    entorno_ui: tuple[ContextoServiciosUI, DobleEmisionComprobantes, DobleImpresion],
) -> None:
    """Verifica el nuevo diseno de navegacion por secciones, atajos globales y badges en tiempo real."""
    contexto, _, _ = entorno_ui

    admin = contexto.gestion_usuarios.crear_usuario(
        "admin_layout", "Admin Layout", "Admin123!", RolUsuario.ADMINISTRADOR
    )
    vendedor = contexto.gestion_usuarios.crear_usuario(
        "vend_layout", "Vendedor Layout", "Vend123!", RolUsuario.VENDEDOR, actor_id=admin.id
    )

    ventana = VentanaPrincipal(contexto, admin)

    # 1. Verificar elementos de la barra superior
    etiqueta_marca = ventana.findChild(QLabel, "etiqueta_marca_app")
    assert etiqueta_marca is not None and "TIENDA DE INDUMENTARIA" in etiqueta_marca.text()
    assert "⚪ Caja Cerrada" in ventana.etiqueta_estado_caja.text()
    assert "ARCA: Homologación" in ventana.etiqueta_estado_arca.text()
    assert "Admin Layout" in ventana.etiqueta_usuario_activo.text()

    # 2. Las 3 secciones de navegacion estan visibles para Administrador
    assert len(ventana._secciones_navegacion) == 3
    for etiqueta_sec, _ in ventana._secciones_navegacion:
        assert not etiqueta_sec.isHidden()

    # 3. Al cambiar a Vendedor, se oculta la seccion Administracion
    ventana.cambiar_usuario(vendedor)
    assert "Vendedor Layout" in ventana.etiqueta_usuario_activo.text()
    assert not ventana._secciones_navegacion[0][0].isHidden()
    assert not ventana._secciones_navegacion[1][0].isHidden()
    assert ventana._secciones_navegacion[2][0].isHidden()

    # 4. Abrir caja y verificar actualizacion automatica del badge en la barra superior
    ventana.ir_a_caso_de_uso(Permiso.ABRIR_CAJA)
    ventana.pantalla_abrir_caja.campo_monto_inicial.setText("15000.00")
    jornada = ventana.pantalla_abrir_caja.ejecutar_apertura()
    assert jornada is not None
    assert "🟢 Caja Abierta" in ventana.etiqueta_estado_caja.text()
    assert "15000.00" in ventana.etiqueta_estado_caja.text()

    # 5. Atajo rapido de caja (Ctrl+3) navega a Cerrar Caja porque la caja esta abierta
    ventana._atajo_caja_rapido()
    assert ventana.permiso_pantalla_actual() == Permiso.CERRAR_CAJA

    # 6. Atajo rapido a catalogo (Ctrl+2) y a venta (Ctrl+1)
    ventana.ir_a_caso_de_uso(Permiso.CONSULTAR_CATALOGO)
    assert ventana.permiso_pantalla_actual() == Permiso.CONSULTAR_CATALOGO
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA)
    assert ventana.permiso_pantalla_actual() == Permiso.REALIZAR_VENTA

    # 7. Cerrar caja y verificar que el badge vuelve a '⚪ Caja Cerrada'
    ventana.ir_a_caso_de_uso(Permiso.CERRAR_CAJA)
    ventana.pantalla_cerrar_caja.cargar_esperado_arqueo()
    ventana.pantalla_cerrar_caja.campos_contado[MedioPago.EFECTIVO].setText("15000.00")
    ventana.pantalla_cerrar_caja.previsualizar_arqueo()
    cierre = ventana.pantalla_cerrar_caja.confirmar_cierre_caja()
    assert cierre is not None
    assert "⚪ Caja Cerrada" in ventana.etiqueta_estado_caja.text()


def test_usabilidad_flujos_y_casos_borde_ui(
    qapp: QApplication,
    entorno_ui: tuple[ContextoServiciosUI, DobleEmisionComprobantes, DobleImpresion],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifica las mejoras de usabilidad en navegacion automatica, documentos de comprador, recepcion, stock e informes."""
    from integracion_arca import (
        DOC_TIPO_CONSUMIDOR_FINAL,
        DOC_TIPO_CUIT,
        DOC_TIPO_DNI,
    )

    for var_arca in (
        "ARCA_CUIT",
        "ARCA_PUNTO_VENTA",
        "ARCA_RUTA_CERTIFICADO",
        "ARCA_RUTA_CLAVE_PRIVADA",
    ):
        monkeypatch.delenv(var_arca, raising=False)

    contexto, _, _ = entorno_ui

    admin = contexto.gestion_usuarios.crear_usuario(
        "admin_ux", "Admin UX", "Admin123!", RolUsuario.ADMINISTRADOR
    )
    contexto.gestion_catalogo.crear_producto(
        "UX-001",
        "Remera UX",
        "Remeras",
        "M",
        Decimal("5000.00"),
        Decimal("10000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_catalogo.crear_producto(
        "UX-002",
        "Buzo UX",
        "Buzos",
        "L",
        Decimal("10000.00"),
        Decimal("20000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_stock.ajustar_stock(
        "UX-001", 10, "Inicial UX", actor_id=admin.id, es_carga_inicial=True
    )
    contexto.gestion_stock.ajustar_stock(
        "UX-002", 10, "Inicial UX", actor_id=admin.id, es_carga_inicial=True
    )
    contexto.gestion_ventas.crear_promocion(
        nombre="3 cuotas UX",
        cuotas=3,
        porcentaje_recargo=Decimal("10.00"),
        actor_id=admin.id,
    )

    # 1. Verificar carga de estado ARCA desde ruta_env cuando configuracion es None
    cert_falso = tmp_path / "cert_ux.crt"
    key_falsa = tmp_path / "key_ux.key"
    cert_falso.write_text("CERT", encoding="utf-8")
    key_falsa.write_text("KEY", encoding="utf-8")
    env_ux = tmp_path / ".env.ux"
    env_ux.write_text(
        "MODO_BD=local\n"
        f"ARCA_CUIT=20304050609\n"
        f"ARCA_PUNTO_VENTA=4\n"
        f"ARCA_RUTA_CERTIFICADO={cert_falso}\n"
        f"ARCA_RUTA_CLAVE_PRIVADA={key_falsa}\n",
        encoding="utf-8",
    )
    contexto.configuracion = None
    contexto.ruta_env = env_ux

    ventana = VentanaPrincipal(contexto, admin)
    assert "Pto. 4" in ventana.etiqueta_estado_arca.text()

    # 2. Al iniciar o navegar a Consultar Catalogo, Gestionar Productos, Usuarios, Promociones y Abrir Caja,
    # los listados y estados se refrescan automaticamente sin exigir clic manual
    assert ventana.pantalla_consulta_catalogo.tabla_productos.rowCount() == 2

    ventana.ir_a_caso_de_uso(Permiso.GESTIONAR_PRODUCTOS)
    assert ventana.pantalla_gestionar_productos.tabla_productos.rowCount() == 2

    ventana.ir_a_caso_de_uso(Permiso.GESTIONAR_USUARIOS)
    assert ventana.pantalla_gestionar_usuarios.tabla_usuarios.rowCount() == 1

    ventana.ir_a_caso_de_uso(Permiso.GESTIONAR_PROMOCIONES)
    assert ventana.pantalla_gestionar_promociones.tabla_promociones.rowCount() == 1

    ventana.ir_a_caso_de_uso(Permiso.ABRIR_CAJA)
    assert "Caja cerrada" in ventana.pantalla_abrir_caja.etiqueta_jornada_actual.text()
    ventana.pantalla_abrir_caja.campo_monto_inicial.setText("2000.00")
    ventana.pantalla_abrir_caja.ejecutar_apertura()

    # 3. Venta: manejo de tipo/numero de documento, formato con puntos/guiones, limpieza tras confirmar y alerta de excedente
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA)
    p_ven = ventana.pantalla_venta
    assert not p_ven.campo_doc_nro.isEnabled()
    assert p_ven.campo_doc_nro.text() == "0"

    p_ven.campo_codigo_producto.setText("UX-001")
    p_ven.agregar_producto_desde_campo()
    p_ven.activar_atajo_factura_b()

    # Seleccionar DNI habilita el campo y limpia el "0"; si luego vuelve a Consumidor Final, restablece "0" y deshabilita
    idx_dni = p_ven.combo_doc_tipo.findData(DOC_TIPO_DNI)
    p_ven.combo_doc_tipo.setCurrentIndex(idx_dni)
    assert p_ven.campo_doc_nro.isEnabled()
    assert p_ven.campo_doc_nro.text() == ""
    p_ven.campo_doc_nro.setText("30.405.060")

    idx_cf = p_ven.combo_doc_tipo.findData(DOC_TIPO_CONSUMIDOR_FINAL)
    p_ven.combo_doc_tipo.setCurrentIndex(idx_cf)
    assert not p_ven.campo_doc_nro.isEnabled()
    assert p_ven.campo_doc_nro.text() == "0"

    # Seleccionar CUIT con guiones (20-30405060-9) -> se acepta sin error de entero
    idx_cuit = p_ven.combo_doc_tipo.findData(DOC_TIPO_CUIT)
    p_ven.combo_doc_tipo.setCurrentIndex(idx_cuit)
    p_ven.campo_doc_nro.setText("20-30405060-9")

    # Pagar $10000 y luego aplicar 10% de descuento con Enter -> muestra Excedente en el resumen
    p_ven.activar_atajo_foco_pago()
    p_ven.agregar_pago_desde_campo()
    p_ven.campo_porcentaje_descuento.setText("10")
    p_ven.campo_porcentaje_descuento.returnPressed.emit()
    assert "Excedente:" in p_ven.etiqueta_resumen_totales.text()

    # Ajustar pagos y confirmar venta -> controles de comprobante y documento vuelven al estado por defecto
    p_ven.limpiar_pagos_venta()
    p_ven.activar_atajo_foco_pago()
    p_ven.agregar_pago_desde_campo()
    venta_ux = p_ven.confirmar_venta_actual()
    assert venta_ux is not None
    assert p_ven.combo_comprobante.currentData() == TipoComprobanteVenta.TICKET_NO_FISCAL.value
    assert p_ven.combo_doc_tipo.currentData() == DOC_TIPO_CONSUMIDOR_FINAL
    assert p_ven.campo_doc_nro.text() == "0"
    assert not p_ven.campo_doc_nro.isEnabled()

    # 4. Recepcion de mercaderia: ocultar panel de alta si se escanea existente y reutilizar datos_alta si se repite codigo nuevo
    ventana.ir_a_caso_de_uso(Permiso.REGISTRAR_RECEPCION)
    p_rec = ventana.pantalla_recepcion_mercaderia
    p_rec.campo_proveedor.setText("Proveedor UX")
    p_rec.campo_numero_boleta.setText("BOL-UX-1")

    p_rec.campo_codigo_item.setText("NUEVO-UX-99")
    p_rec.campo_cantidad_item.setValue(2)
    p_rec.identificar_y_agregar_item()
    assert not p_rec.grupo_alta_en_recepcion.isHidden()

    # Si antes de completar el alta escanea un producto existente, el panel de alta se oculta
    p_rec.campo_codigo_item.setText("UX-001")
    p_rec.campo_cantidad_item.setValue(3)
    p_rec.identificar_y_agregar_item()
    assert p_rec.grupo_alta_en_recepcion.isHidden()
    assert len(p_rec.items_pendientes) == 1

    # Ahora da de alta NUEVO-UX-99 y luego vuelve a escanear NUEVO-UX-99 en la misma recepcion -> reutiliza datos_alta
    p_rec.campo_codigo_item.setText("NUEVO-UX-99")
    p_rec.campo_cantidad_item.setValue(2)
    p_rec.identificar_y_agregar_item()
    p_rec.campo_alta_nombre.setText("Camisa Nueva UX")
    p_rec.campo_alta_categoria.setText("Camisas")
    p_rec.campo_alta_talle.setText("M")
    p_rec.campo_alta_precio_compra.setText("7000.00")
    p_rec.campo_alta_precio_venta.setText("15000.00")
    p_rec.confirmar_item_con_datos_alta()
    assert len(p_rec.items_pendientes) == 2

    p_rec.campo_codigo_item.setText("NUEVO-UX-99")
    p_rec.campo_cantidad_item.setValue(4)
    p_rec.identificar_y_agregar_item()
    assert p_rec.grupo_alta_en_recepcion.isHidden()
    assert len(p_rec.items_pendientes) == 3
    assert p_rec.items_pendientes[2].datos_alta is not None
    assert p_rec.confirmar_recepcion() is not None

    # 5. Ajustar stock: flujo con Enter en lote (codigo vacio de cantidad pasa foco sin error, Enter en cantidad agrega)
    ventana.ir_a_caso_de_uso(Permiso.AJUSTAR_STOCK)
    p_stk = ventana.pantalla_ajustar_stock
    p_stk.ultimo_error = ""
    p_stk.campo_lote_codigo.setText("\x02UX-002\x03\r\n")
    p_stk.campo_lote_cantidad.clear()
    p_stk.campo_lote_codigo.returnPressed.emit()
    assert p_stk.campo_lote_codigo.text() == "UX-002"
    assert p_stk.ultimo_error == ""
    p_stk.campo_lote_cantidad.setText("12")
    p_stk.campo_lote_cantidad.returnPressed.emit()
    assert len(p_stk.items_carga_inicial) == 1

    # 6. Informes: visibilidad dinamica de controles segun el tipo de periodo elegido
    ventana.ir_a_caso_de_uso(Permiso.CONSULTAR_INFORMES)
    p_inf = ventana.pantalla_informes
    idx_jor = p_inf.combo_tipo_periodo.findData(TipoPeriodoInforme.JORNADA.value)
    p_inf.combo_tipo_periodo.setCurrentIndex(idx_jor)
    assert not p_inf.campo_jornada_id.isHidden()
    assert p_inf.campo_fecha_referencia.isHidden()
    assert p_inf.campo_anio.isHidden()

    idx_sem = p_inf.combo_tipo_periodo.findData(TipoPeriodoInforme.SEMANAL.value)
    p_inf.combo_tipo_periodo.setCurrentIndex(idx_sem)
    assert p_inf.campo_jornada_id.isHidden()
    assert not p_inf.campo_fecha_referencia.isHidden()
    assert p_inf.campo_anio.isHidden()

    idx_men = p_inf.combo_tipo_periodo.findData(TipoPeriodoInforme.MENSUAL.value)
    p_inf.combo_tipo_periodo.setCurrentIndex(idx_men)
    assert p_inf.campo_jornada_id.isHidden()
    assert p_inf.campo_fecha_referencia.isHidden()
    assert not p_inf.campo_anio.isHidden()
    assert not p_inf.campo_mes.isHidden()

    # 7. Navegar a Cerrar Caja con jornada abierta precarga automaticamente los totales esperados
    ventana.ir_a_caso_de_uso(Permiso.CERRAR_CAJA)
    assert len(ventana.pantalla_cerrar_caja.esperados_actuales) > 0


def test_edicion_eliminacion_renglones_confirmaciones_y_autocompletado_ui(
    qapp: QApplication,
    entorno_ui: tuple[ContextoServiciosUI, object, list],
) -> None:
    """Verifica:
    - Tarea 3: Eliminacion y edicion individual de renglones e importes de pago en Venta, Cambio y Recepcion.
    - Tarea 4: Confirmacion antes de acciones destructivas (Desactivar producto, Anular venta y Cerrar caja).
    - Tarea 5: QCompleter y busqueda rapida por nombre/talle en Venta y Cambio.
    """
    _ = qapp
    contexto, _, _ = entorno_ui
    admin = contexto.gestion_usuarios.crear_usuario(
        "admin_tareas_ux",
        "Admin Tareas UX",
        "Admin123!",
        RolUsuario.ADMINISTRADOR,
    )
    ventana = VentanaPrincipal(contexto, admin)

    # Preparar catalogo con varios productos y stock
    contexto.gestion_catalogo.crear_producto(
        codigo="REM-ALG-S",
        nombre="Remera Algodon Peinado",
        categoria="Remeras",
        talle="S",
        precio_compra=Decimal("4000.00"),
        precio_venta=Decimal("10000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_catalogo.crear_producto(
        codigo="REM-ALG-M",
        nombre="Remera Algodon Peinado",
        categoria="Remeras",
        talle="M",
        precio_compra=Decimal("4000.00"),
        precio_venta=Decimal("10000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_catalogo.crear_producto(
        codigo="JEAN-AZ-42",
        nombre="Jean Clasico Azul",
        categoria="Pantalones",
        talle="42",
        precio_compra=Decimal("12000.00"),
        precio_venta=Decimal("25000.00"),
        actor_id=admin.id,
    )
    contexto.gestion_catalogo.crear_producto(
        codigo="CAM-INV-L",
        nombre="Campera Invierno Abrigo",
        categoria="Camperas",
        talle="L",
        precio_compra=Decimal("20000.00"),
        precio_venta=Decimal("40000.00"),
        actor_id=admin.id,
    )
    for cod_stk in ("REM-ALG-S", "REM-ALG-M", "JEAN-AZ-42", "CAM-INV-L"):
        contexto.gestion_stock.ajustar_stock(
            cod_stk,
            10,
            "Inicial tareas UX",
            actor_id=admin.id,
            es_carga_inicial=True,
        )

    # Abrir caja
    ventana.ir_a_caso_de_uso(Permiso.ABRIR_CAJA)
    ventana.pantalla_abrir_caja.campo_monto_inicial.setText("5000.00")
    assert ventana.pantalla_abrir_caja.ejecutar_apertura() is not None

    # =========================================================================
    # TAREA 5 + TAREA 3 en PantallaRealizarVenta
    # =========================================================================
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA)
    p_ven = ventana.pantalla_venta

    # Verificar que el QCompleter esta configurado con los 4 productos activos
    completer_venta = p_ven.campo_codigo_producto.completer()
    assert completer_venta is not None
    assert completer_venta.model().rowCount() == 4

    # Buscar producto escribiendo nombre + talle ("Remera Algodon Peinado M") sin saber el codigo
    p_ven.campo_codigo_producto.setText("Remera Algodon Peinado M")
    p_ven.campo_cantidad.setValue(1)
    venta_curso = p_ven.agregar_producto_desde_campo()
    assert venta_curso is not None
    assert len(venta_curso.items) == 1
    assert venta_curso.items[0].codigo_producto == "REM-ALG-M"

    # Buscar producto seleccionando texto de sugerencia de QCompleter ("JEAN-AZ-42 | Jean Clasico Azul...")
    p_ven.campo_codigo_producto.setText(
        "JEAN-AZ-42 | Jean Clasico Azul (Talle 42) - $ 25000.00 [Stock: 10]"
    )
    p_ven.campo_cantidad.setValue(2)
    venta_curso = p_ven.agregar_producto_desde_campo()
    assert venta_curso is not None
    assert len(venta_curso.items) == 2

    # Buscar tercer producto por su nombre unico ("Campera Invierno Abrigo")
    p_ven.campo_codigo_producto.setText("Campera Invierno Abrigo")
    p_ven.campo_cantidad.setValue(1)
    venta_curso = p_ven.agregar_producto_desde_campo()
    assert venta_curso is not None
    assert len(venta_curso.items) == 3
    assert venta_curso.total == Decimal("100000.00")

    # Tarea 3 en Venta: Quitar el item equivocado (fila 2: CAM-INV-L) sin cancelar toda la venta
    p_ven.tabla_items.selectRow(2)
    venta_curso = p_ven.quitar_item_seleccionado()
    assert venta_curso is not None
    assert len(venta_curso.items) == 2
    assert [i.codigo_producto for i in venta_curso.items] == [
        "REM-ALG-M",
        "JEAN-AZ-42",
    ]
    assert venta_curso.total == Decimal("60000.00")

    # Tarea 3 en Venta: Editar la cantidad de JEAN-AZ-42 (fila 1) de 2 a 1 unidad
    p_ven.tabla_items.selectRow(1)
    assert p_ven.campo_editar_cantidad_item.value() == 2
    p_ven.campo_editar_cantidad_item.setValue(1)
    venta_curso = p_ven.cambiar_cantidad_item_seleccionado()
    assert venta_curso is not None
    assert venta_curso.items[1].cantidad == 1
    assert venta_curso.total == Decimal("35000.00")

    # Tarea 3 en Venta: Registrar 2 pagos y quitar individualmente el primero
    p_ven.campo_importe_pago.setText("15000.00")
    p_ven.agregar_pago_desde_campo()
    p_ven.campo_importe_pago.setText("20000.00")
    p_ven.agregar_pago_desde_campo()
    assert p_ven.tabla_pagos.rowCount() == 2

    p_ven.tabla_pagos.selectRow(0)
    venta_curso = p_ven.quitar_pago_seleccionado()
    assert venta_curso is not None
    assert len(venta_curso.pagos) == 1
    assert venta_curso.pagos[0].importe == Decimal("20000.00")
    assert venta_curso.saldo_pendiente == Decimal("15000.00")

    # Completar el pago restante y confirmar la venta
    p_ven.activar_atajo_foco_pago()
    p_ven.agregar_pago_desde_campo()
    venta_confirmada = p_ven.confirmar_venta_actual()
    assert venta_confirmada is not None
    assert venta_confirmada.total == Decimal("35000.00")

    # =========================================================================
    # TAREA 5 + TAREA 3 en PantallaRealizarCambio
    # =========================================================================
    ventana.ir_a_caso_de_uso(Permiso.REALIZAR_CAMBIO)
    p_cam = ventana.pantalla_cambio
    assert p_cam.campo_codigo_nuevo.completer() is not None
    assert p_cam.campo_codigo_prenda_devuelta.completer() is not None

    p_cam.campo_nro_comprobante.setText(
        str(venta_confirmada.comprobante.numero_comprobante)
    )
    assert p_cam.buscar_venta_original() is not None

    # Seleccionar prenda devuelta buscando por nombre + talle ("Remera Algodon Peinado M")
    p_cam.campo_codigo_prenda_devuelta.setText("Remera Algodon Peinado M")
    cambio_curso = p_cam.seleccionar_prenda_a_devolver()
    assert cambio_curso is not None
    assert cambio_curso.saldo_a_favor == Decimal("10000.00")

    # Agregar 2 prendas nuevas buscando por nombre/talle
    p_cam.campo_codigo_nuevo.setText("Jean Clasico Azul 42")
    p_cam.campo_cantidad_nueva.setValue(1)
    cambio_curso = p_cam.agregar_prenda_nueva_desde_campo()
    assert cambio_curso is not None

    p_cam.campo_codigo_nuevo.setText("Campera Invierno Abrigo")
    p_cam.campo_cantidad_nueva.setValue(2)
    cambio_curso = p_cam.agregar_prenda_nueva_desde_campo()
    assert cambio_curso is not None
    assert len(cambio_curso.items_nuevos) == 2

    # Quitar individualmente la primera prenda nueva (JEAN-AZ-42) y cambiar la cantidad de CAM-INV-L de 2 a 1
    p_cam.tabla_items_nuevos.selectRow(0)
    cambio_curso = p_cam.quitar_prenda_nueva_seleccionada()
    assert cambio_curso is not None
    assert len(cambio_curso.items_nuevos) == 1
    assert cambio_curso.items_nuevos[0].codigo_producto == "CAM-INV-L"

    p_cam.tabla_items_nuevos.selectRow(0)
    p_cam.campo_editar_cantidad_item_nuevo.setValue(1)
    cambio_curso = p_cam.cambiar_cantidad_prenda_nueva_seleccionada()
    assert cambio_curso is not None
    assert cambio_curso.items_nuevos[0].cantidad == 1
    assert cambio_curso.diferencia_a_pagar == Decimal("30000.00")

    # Registrar 2 pagos de diferencia y quitar el primero individualmente
    p_cam.campo_importe_pago_cambio.setText("10000.00")
    p_cam.agregar_pago_diferencia()
    p_cam.campo_importe_pago_cambio.setText("20000.00")
    p_cam.agregar_pago_diferencia()
    assert p_cam.tabla_pagos_cambio.rowCount() == 2

    p_cam.tabla_pagos_cambio.selectRow(0)
    cambio_curso = p_cam.quitar_pago_diferencia_seleccionado()
    assert cambio_curso is not None
    assert len(cambio_curso.pagos) == 1
    assert cambio_curso.saldo_pendiente == Decimal("10000.00")

    p_cam.campo_importe_pago_cambio.setText("10000.00")
    p_cam.agregar_pago_diferencia()
    cambio_confirmado = p_cam.confirmar_cambio_actual()
    assert cambio_confirmado is not None

    # =========================================================================
    # TAREA 3 en PantallaRegistrarRecepcion
    # =========================================================================
    ventana.ir_a_caso_de_uso(Permiso.REGISTRAR_RECEPCION)
    p_rec = ventana.pantalla_recepcion_mercaderia
    p_rec.campo_proveedor.setText("Fabrica Sur")
    p_rec.campo_numero_boleta.setText("REM-3030")

    p_rec.campo_codigo_item.setText("REM-ALG-S")
    p_rec.campo_cantidad_item.setValue(5)
    p_rec.identificar_y_agregar_item()

    p_rec.campo_codigo_item.setText("JEAN-AZ-42")
    p_rec.campo_cantidad_item.setValue(8)
    p_rec.identificar_y_agregar_item()
    assert len(p_rec.items_pendientes) == 2

    # Quitar el primer item (REM-ALG-S) y editar la cantidad del restante (JEAN-AZ-42) de 8 a 4
    p_rec.tabla_items.selectRow(0)
    eliminado = p_rec.quitar_item_pendiente_seleccionado()
    assert eliminado is not None
    assert eliminado.codigo_producto == "REM-ALG-S"
    assert len(p_rec.items_pendientes) == 1

    p_rec.tabla_items.selectRow(0)
    p_rec.campo_editar_cantidad_recepcion.setValue(4)
    editado = p_rec.cambiar_cantidad_item_pendiente_seleccionado()
    assert editado is not None
    assert editado.cantidad == 4
    recepcion = p_rec.confirmar_recepcion()
    assert recepcion is not None
    assert len(recepcion.items) == 1
    assert recepcion.items[0].cantidad == 4

    # =========================================================================
    # TAREA 4: Confirmacion antes de acciones destructivas
    # =========================================================================
    # 4.1 Desactivar producto en PantallaGestionarProductos: rechazar confirmacion conserva stock, aceptar desactiva
    ventana.ir_a_caso_de_uso(Permiso.GESTIONAR_PRODUCTOS)
    p_prod = ventana.pantalla_gestionar_productos
    p_prod.campo_codigo.setText("REM-ALG-S")

    mensajes_confirmacion: list[tuple[str, str]] = []

    def _rechazar(titulo: str, mensaje: str) -> bool:
        mensajes_confirmacion.append((titulo, mensaje))
        return False

    def _aceptar(titulo: str, mensaje: str) -> bool:
        mensajes_confirmacion.append((titulo, mensaje))
        return True

    p_prod.confirmador_accion = _rechazar
    assert p_prod.ejecutar_desactivacion_producto() is None
    assert "cancelada" in p_prod.ultimo_mensaje.lower()
    prod_intacto = contexto.gestion_catalogo.obtener_producto(
        "REM-ALG-S", actor_id=admin.id
    )
    assert prod_intacto.activo is True
    assert prod_intacto.stock == 10

    p_prod.confirmador_accion = _aceptar
    desactivado = p_prod.ejecutar_desactivacion_producto()
    assert desactivado is not None
    assert desactivado.activo is False
    assert desactivado.stock == 0

    # 4.2 Anular venta en PantallaAnularVenta: rechazar confirmacion conserva la venta activa, aceptar la anula
    ventana.ir_a_caso_de_uso(Permiso.ANULAR_VENTA)
    p_anu = ventana.pantalla_anular_venta
    venta_para_anular_id = cambio_confirmado.venta_nueva.id
    p_anu.campo_id_venta.setText(str(venta_para_anular_id))
    assert p_anu.buscar_venta() is not None

    p_anu.confirmador_accion = _rechazar
    assert p_anu.confirmar_anulacion() is None
    assert "cancelada" in p_anu.ultimo_mensaje.lower()
    assert (
        contexto.gestion_ventas.obtener_venta(
            venta_para_anular_id, actor_id=admin.id
        ).estado
        == "completada"
    )

    p_anu.confirmador_accion = _aceptar
    anulacion = p_anu.confirmar_anulacion()
    assert anulacion is not None
    assert anulacion.venta.estado == "anulada"

    # 4.3 Cerrar caja en PantallaCerrarCaja: rechazar confirmacion mantiene la caja abierta, aceptar la cierra
    ventana.ir_a_caso_de_uso(Permiso.CERRAR_CAJA)
    p_cie = ventana.pantalla_cerrar_caja
    p_cie.autocompletar_con_esperado()

    p_cie.confirmador_accion = _rechazar
    assert p_cie.confirmar_cierre_caja() is None
    assert "cancelado" in p_cie.ultimo_mensaje.lower()
    assert (
        contexto.gestion_caja.obtener_jornada_abierta(actor_id=admin.id)
        is not None
    )

    p_cie.confirmador_accion = _aceptar
    jornada_cerrada = p_cie.confirmar_cierre_caja()
    assert jornada_cerrada is not None
    assert jornada_cerrada.abierta is False
    assert len(mensajes_confirmacion) == 6




