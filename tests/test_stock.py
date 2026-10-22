"""Pruebas de integracion para Stock: ajustes, carga inicial y recepcion de mercaderia (CU 6.8 y 6.9)."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID

import pytest
from sqlalchemy import create_engine, select, text

from acceso_datos import (
    Ajuste,
    ItemRecepcion,
    Producto,
    ProveedorBaseDatosLocal,
    Recepcion,
    ServicioPersistencia,
    Stock,
    ejecutar_migraciones,
    revertir_migraciones,
)
from configuracion import ModoBaseDatos, ZONA_HORARIA
from importacion import AnalizadorArchivosColeccion
from logica.catalogo import GestionCatalogo, ServicioCatalogo
from logica.stock import (
    AltaProductoCatalogo,
    DatosAltaProductoRecepcion,
    ErrorBoletaDuplicada,
    ErrorDatosStockInvalidos,
    ErrorProductoInexistenteEnRecepcion,
    ErrorProductoStockNoEncontrado,
    ErrorStockInsuficiente,
    GestionStock,
    ItemCargaInicial,
    ItemRecepcionEntrada,
    ServicioStock,
)
from logica.usuarios import (
    ErrorPermisoDenegado,
    RolUsuario,
    ServicioUsuarios,
)


@pytest.fixture(scope="module")
def url_postgresql_stock() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de Stock."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_stk_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55435",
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
            cfg_pg.write("port = 55435\n")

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

        url_admin = f"postgresql+psycopg://postgres@/postgres?host={dir_socket}&port=55435"
        motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
        with motor_admin.connect() as conn:
            conn.execute(text("CREATE DATABASE indumentaria_stock_test"))
        motor_admin.dispose()

        url_prueba = (
            f"postgresql+psycopg://postgres@/indumentaria_stock_test?host={dir_socket}&port=55435"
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
def entorno_stock(
    url_postgresql_stock: str,
) -> Iterator[
    tuple[
        ServicioStock,
        ServicioCatalogo,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ]
]:
    """Prepara una base migrada con ServicioStock, ServicioCatalogo, un Administrador y un Vendedor."""
    ejecutar_migraciones(url_postgresql_stock, "head")
    bd_local = ProveedorBaseDatosLocal(url_postgresql_stock)
    persistencia = ServicioPersistencia(modo=ModoBaseDatos.LOCAL, bd_local=bd_local)
    servicio_usuarios = ServicioUsuarios(persistencia=persistencia)
    servicio_stock = ServicioStock(
        persistencia=persistencia,
        gestion_usuarios=servicio_usuarios,
    )
    analizador = AnalizadorArchivosColeccion()
    servicio_catalogo = ServicioCatalogo(
        persistencia=persistencia,
        gestion_usuarios=servicio_usuarios,
        gestion_stock=servicio_stock,
        analizador_archivos=analizador,
    )
    servicio_stock.configurar_catalogo(servicio_catalogo)

    admin = servicio_usuarios.crear_usuario(
        identificador="admin_stock",
        nombre="Carla Administradora",
        clave="AdminPass123",
        rol=RolUsuario.ADMINISTRADOR,
    )
    vendedor = servicio_usuarios.crear_usuario(
        identificador="vendedor_stock",
        nombre="Pedro Vendedor",
        clave="VentaPass123",
        rol=RolUsuario.VENDEDOR,
        actor_id=admin.id,
    )

    try:
        yield (
            servicio_stock,
            servicio_catalogo,
            servicio_usuarios,
            persistencia,
            admin.id,
            vendedor.id,
        )
    finally:
        bd_local.cerrar()
        revertir_migraciones(url_postgresql_stock, "base")


def test_cumplimiento_protocolos_stock(
    entorno_stock: tuple[
        ServicioStock,
        ServicioCatalogo,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Verifica que ServicioStock cumpla GestionStock y ServicioCatalogo cumpla AltaProductoCatalogo."""
    servicio_stock, servicio_catalogo, _, _, _, _ = entorno_stock

    assert isinstance(servicio_stock, GestionStock)
    assert isinstance(servicio_catalogo, GestionCatalogo)
    assert isinstance(servicio_catalogo, AltaProductoCatalogo)


def test_ajustar_stock_escenario_principal_carga_inicial_y_extensiones(
    entorno_stock: tuple[
        ServicioStock,
        ServicioCatalogo,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.9 completo: escenario principal, carga inicial (3a), codigo inexistente (2a), cantidad negativa (4a), reactivacion y permisos."""
    servicio_stock, servicio_catalogo, _, persistencia, admin_id, vendedor_id = (
        entorno_stock
    )

    # Creamos dos productos en el catalogo con stock inicial 0
    servicio_catalogo.crear_producto(
        codigo="REM-001%M",
        nombre="Remera Algodon",
        categoria="REMERAS",
        talle="M",
        precio_compra=Decimal("7000.00"),
        precio_venta=Decimal("15000.00"),
        actor_id=admin_id,
    )
    servicio_catalogo.crear_producto(
        codigo="PAN-002%42",
        nombre="Pantalon Cargo",
        categoria="PANTALONES",
        talle="42",
        precio_compra=Decimal("14000.00"),
        precio_venta=Decimal("32000.00"),
        actor_id=admin_id,
    )

    # Paso 2 y 3: Buscar el producto por codigo y mostrar el stock actual (0)
    assert (
        servicio_stock.obtener_stock_actual("REM-001%M", actor_id=admin_id) == 0
    )

    # --- Extension 3a: Carga inicial (individual con motivo por defecto y en lote) ---
    ajuste_inicial = servicio_stock.ajustar_stock(
        codigo_producto="REM-001%M",
        cantidad_nueva=15,
        actor_id=admin_id,
        es_carga_inicial=True,
    )
    assert ajuste_inicial.codigo_producto == "REM-001%M"
    assert ajuste_inicial.cantidad_anterior == 0
    assert ajuste_inicial.cantidad_nueva == 15
    assert ajuste_inicial.motivo == "Carga inicial"
    assert ajuste_inicial.es_carga_inicial is True
    assert ajuste_inicial.usuario_id == admin_id
    assert ajuste_inicial.producto_reactivado is False
    assert ajuste_inicial.creado_en.tzinfo == ZONA_HORARIA

    lote_inicial = servicio_stock.cargar_stock_inicial(
        items=[
            ItemCargaInicial(codigo_producto="PAN-002%42", cantidad=8),
        ],
        actor_id=admin_id,
    )
    assert len(lote_inicial) == 1
    assert lote_inicial[0].cantidad_anterior == 0
    assert lote_inicial[0].cantidad_nueva == 8
    assert lote_inicial[0].es_carga_inicial is True
    assert (
        servicio_stock.obtener_stock_actual("PAN-002%42", actor_id=admin_id) == 8
    )

    # --- Escenario principal: Ajuste manual por diferencia detectada ---
    ajuste_diferencia = servicio_stock.ajustar_stock(
        codigo_producto="REM-001%M",
        cantidad_nueva=13,
        motivo="Recuento fisico en mostrador: 2 prendas falladas",
        actor_id=admin_id,
    )
    assert ajuste_diferencia.cantidad_anterior == 15
    assert ajuste_diferencia.cantidad_nueva == 13
    assert (
        ajuste_diferencia.motivo
        == "Recuento fisico en mostrador: 2 prendas falladas"
    )
    assert ajuste_diferencia.es_carga_inicial is False
    assert (
        servicio_stock.obtener_stock_actual("REM-001%M", actor_id=admin_id) == 13
    )

    # Verificar persistencia de los 3 registros de ajuste en la tabla `ajustes`
    with persistencia.sesion_lectura() as sesion:
        ajustes_bd = list(
            sesion.scalars(select(Ajuste).order_by(Ajuste.creado_en.asc())).all()
        )
        assert len(ajustes_bd) == 3

    # --- Ajuste sobre producto desactivado: lo reactiva automaticamente ---
    servicio_catalogo.desactivar_producto("PAN-002%42", actor_id=admin_id)
    assert (
        servicio_stock.obtener_stock_actual("PAN-002%42", actor_id=admin_id) == 0
    )

    ajuste_reactivacion = servicio_stock.ajustar_stock(
        codigo_producto="PAN-002%42",
        cantidad_nueva=5,
        motivo="Hallazgo de unidades en deposito",
        actor_id=admin_id,
    )
    assert ajuste_reactivacion.producto_reactivado is True
    assert ajuste_reactivacion.cantidad_anterior == 0
    assert ajuste_reactivacion.cantidad_nueva == 5
    prod_pan = servicio_catalogo.obtener_producto("PAN-002%42", actor_id=admin_id)
    assert prod_pan.activo is True
    assert prod_pan.stock == 5

    # --- Extension 2a: El codigo no existe ---
    with pytest.raises(ErrorProductoStockNoEncontrado):
        servicio_stock.obtener_stock_actual("NO-EXISTE%00", actor_id=admin_id)

    with pytest.raises(ErrorProductoStockNoEncontrado):
        servicio_stock.ajustar_stock(
            codigo_producto="NO-EXISTE%00",
            cantidad_nueva=10,
            motivo="Intento sobre inexistente",
            actor_id=admin_id,
        )

    # Atomicidad en cargar_stock_inicial si un codigo del lote no existe
    with pytest.raises(ErrorProductoStockNoEncontrado):
        servicio_stock.cargar_stock_inicial(
            items=[
                ItemCargaInicial(codigo_producto="REM-001%M", cantidad=99),
                ItemCargaInicial(codigo_producto="INEXISTENTE%99", cantidad=4),
            ],
            actor_id=admin_id,
        )
    assert (
        servicio_stock.obtener_stock_actual("REM-001%M", actor_id=admin_id) == 13
    )

    # --- Extension 4a: Cantidad invalida (negativa o no entera) o motivo vacio ---
    with pytest.raises(ErrorDatosStockInvalidos):
        servicio_stock.ajustar_stock(
            codigo_producto="REM-001%M",
            cantidad_nueva=-1,
            motivo="Cantidad negativa",
            actor_id=admin_id,
        )

    with pytest.raises(ErrorDatosStockInvalidos):
        servicio_stock.ajustar_stock(
            codigo_producto="REM-001%M",
            cantidad_nueva=True,  # type: ignore[arg-type]
            motivo="Booleano no permitido",
            actor_id=admin_id,
        )

    with pytest.raises(ErrorDatosStockInvalidos):
        servicio_stock.ajustar_stock(
            codigo_producto="REM-001%M",
            cantidad_nueva=10,
            motivo="   ",
            actor_id=admin_id,
            es_carga_inicial=False,
        )

    # --- Restriccion de permisos: el Vendedor no puede ajustar stock ---
    with pytest.raises(ErrorPermisoDenegado):
        servicio_stock.ajustar_stock(
            codigo_producto="REM-001%M",
            cantidad_nueva=20,
            motivo="Intento de vendedor",
            actor_id=vendedor_id,
        )

    with pytest.raises(ErrorPermisoDenegado):
        servicio_stock.cargar_stock_inicial(
            items=[ItemCargaInicial(codigo_producto="REM-001%M", cantidad=20)],
            actor_id=vendedor_id,
        )


def test_registrar_recepcion_escenario_principal_y_extensiones_4a_4b_boleta_duplicada(
    entorno_stock: tuple[
        ServicioStock,
        ServicioCatalogo,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.8 completo: escenario principal, alta al vuelo mediante Catalogo (4a), reactivacion (4b), boleta duplicada y atomicidad."""
    servicio_stock, servicio_catalogo, _, persistencia, admin_id, vendedor_id = (
        entorno_stock
    )

    # Preparamos 2 productos en el catalogo:
    # 1) BUZ-100%L activo con stock 4 y precios definidos
    # 2) CAM-200%S desactivado (para probar Extension 4b)
    servicio_catalogo.crear_producto(
        codigo="BUZ-100%L",
        nombre="Buzo Canguro",
        categoria="BUZOS",
        talle="L",
        precio_compra=Decimal("18000.00"),
        precio_venta=Decimal("39000.00"),
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        codigo_producto="BUZ-100%L",
        cantidad_nueva=4,
        actor_id=admin_id,
        es_carga_inicial=True,
    )

    servicio_catalogo.crear_producto(
        codigo="CAM-200%S",
        nombre="Campera Liviana",
        categoria="CAMPERAS",
        talle="S",
        precio_compra=Decimal("25000.00"),
        precio_venta=Decimal("54000.00"),
        actor_id=admin_id,
    )
    servicio_catalogo.desactivar_producto("CAM-200%S", actor_id=admin_id)

    # --- Paso 4: Identificacion de productos antes de confirmar la recepcion ---
    ident_existente = servicio_stock.identificar_producto_recepcion(
        "BUZ-100%L", actor_id=admin_id
    )
    assert ident_existente.existe is True
    assert ident_existente.activo is True
    assert ident_existente.nombre == "Buzo Canguro"
    assert ident_existente.stock_actual == 4

    ident_inexistente = servicio_stock.identificar_producto_recepcion(
        "NUEVO-300%XL", actor_id=admin_id
    )
    assert ident_inexistente.existe is False
    assert ident_inexistente.activo is False
    assert ident_inexistente.nombre is None

    # --- Extension 4a (Garantia minima): codigo inexistente sin datos_alta rechaza toda la boleta sin sumar stock parcial ---
    with pytest.raises(ErrorProductoInexistenteEnRecepcion) as exc_info:
        servicio_stock.registrar_recepcion(
            proveedor="Fabrica Textil Sur",
            numero_boleta="0001-00045812",
            fecha_boleta=date(2026, 10, 20),
            items=[
                ItemRecepcionEntrada(codigo_producto="BUZ-100%L", cantidad=6),
                ItemRecepcionEntrada(codigo_producto="NUEVO-300%XL", cantidad=3),
            ],
            actor_id=admin_id,
        )
    assert exc_info.value.codigo_producto == "NUEVO-300%XL"
    # Garantias minimas: BUZ-100%L sigue con stock 4 y no se guardo ninguna recepcion
    assert (
        servicio_stock.obtener_stock_actual("BUZ-100%L", actor_id=admin_id) == 4
    )

    # --- Escenario principal + Extension 4a (con datos de alta via Catalogo) + Extension 4b (producto desactivado) ---
    recepcion = servicio_stock.registrar_recepcion(
        proveedor="Fabrica Textil Sur",
        numero_boleta="0001-00045812",
        fecha_boleta=date(2026, 10, 20),
        items=[
            # Item 1: Producto existente activo (stock 4 + 6 = 10)
            ItemRecepcionEntrada(codigo_producto="BUZ-100%L", cantidad=6),
            # Item 2: Producto desactivado -> Extension 4b (se reactiva y su stock pasa de 0 a 5)
            ItemRecepcionEntrada(codigo_producto="CAM-200%S", cantidad=5),
            # Item 3: Codigo inexistente -> Extension 4a (se da de alta mediante Catalogo con precio_compra=0.00 por defecto y suma 3)
            ItemRecepcionEntrada(
                codigo_producto="NUEVO-300%XL",
                cantidad=3,
                datos_alta=DatosAltaProductoRecepcion(
                    nombre="Remera Oversize Estampada",
                    categoria="REMERAS",
                    talle="XL",
                    precio_venta=Decimal("22500.00"),
                ),
            ),
        ],
        actor_id=admin_id,
    )

    assert recepcion.proveedor == "Fabrica Textil Sur"
    assert recepcion.numero_boleta == "0001-00045812"
    assert recepcion.fecha_boleta == date(2026, 10, 20)
    assert recepcion.usuario_id == admin_id
    assert len(recepcion.items) == 3

    item_1, item_2, item_3 = recepcion.items
    assert item_1.codigo_producto == "BUZ-100%L"
    assert item_1.stock_resultante == 10
    assert item_1.producto_creado is False
    assert item_1.producto_reactivado is False

    assert item_2.codigo_producto == "CAM-200%S"
    assert item_2.stock_resultante == 5
    assert item_2.producto_creado is False
    assert item_2.producto_reactivado is True

    assert item_3.codigo_producto == "NUEVO-300%XL"
    assert item_3.stock_resultante == 3
    assert item_3.producto_creado is True
    assert item_3.producto_reactivado is False

    # Verificar que los precios de BUZ-100%L no fueron alterados y su stock es 10
    prod_buzo = servicio_catalogo.obtener_producto("BUZ-100%L", actor_id=admin_id)
    assert prod_buzo.stock == 10
    assert prod_buzo.precio_compra == Decimal("18000.00")
    assert prod_buzo.precio_venta == Decimal("39000.00")

    # Verificar que CAM-200%S quedo activo y con stock 5
    prod_campera = servicio_catalogo.obtener_producto(
        "CAM-200%S", actor_id=admin_id
    )
    assert prod_campera.activo is True
    assert prod_campera.stock == 5

    # Verificar que NUEVO-300%XL fue creado en Catalogo con sus datos y tiene stock 3
    prod_nuevo = servicio_catalogo.obtener_producto(
        "NUEVO-300%XL", actor_id=admin_id
    )
    assert prod_nuevo.nombre == "Remera Oversize Estampada"
    assert prod_nuevo.categoria == "REMERAS"
    assert prod_nuevo.talle == "XL"
    assert prod_nuevo.precio_compra == Decimal("0.00")
    assert prod_nuevo.precio_venta == Decimal("22500.00")
    assert prod_nuevo.stock == 3

    # Verificar persistencia en tablas `recepciones` e `items_recepcion`
    with persistencia.sesion_lectura() as sesion:
        rec_bd = sesion.get(Recepcion, recepcion.id)
        assert rec_bd is not None
        items_bd = list(
            sesion.scalars(
                select(ItemRecepcion).where(
                    ItemRecepcion.recepcion_id == recepcion.id
                )
            ).all()
        )
        assert len(items_bd) == 3

    # --- Control para no cargar dos veces la misma boleta ---
    with pytest.raises(ErrorBoletaDuplicada):
        servicio_stock.registrar_recepcion(
            proveedor="  fabrica textil sur  ",
            numero_boleta="0001-00045812",
            fecha_boleta=date(2026, 10, 21),
            items=[
                ItemRecepcionEntrada(codigo_producto="BUZ-100%L", cantidad=2),
            ],
            actor_id=admin_id,
        )

    # Validaciones de datos invalidos en recepcion
    with pytest.raises(ErrorDatosStockInvalidos):
        servicio_stock.registrar_recepcion(
            proveedor="Fabrica Textil Sur",
            numero_boleta="0001-00045813",
            fecha_boleta=date(2026, 10, 21),
            items=[
                ItemRecepcionEntrada(codigo_producto="BUZ-100%L", cantidad=0),
            ],
            actor_id=admin_id,
        )

    with pytest.raises(ErrorDatosStockInvalidos):
        servicio_stock.registrar_recepcion(
            proveedor="Fabrica Textil Sur",
            numero_boleta="0001-00045814",
            fecha_boleta=date(2026, 10, 21),
            items=[],
            actor_id=admin_id,
        )

    # Permisos: el Vendedor no puede registrar recepciones ni identificar productos de boleta
    with pytest.raises(ErrorPermisoDenegado):
        servicio_stock.identificar_producto_recepcion(
            "BUZ-100%L", actor_id=vendedor_id
        )

    with pytest.raises(ErrorPermisoDenegado):
        servicio_stock.registrar_recepcion(
            proveedor="Proveedor X",
            numero_boleta="B-0001",
            fecha_boleta=date(2026, 10, 21),
            items=[
                ItemRecepcionEntrada(codigo_producto="BUZ-100%L", cantidad=1),
            ],
            actor_id=vendedor_id,
        )


def test_operaciones_descontar_y_reponer_stock_para_ventas(
    entorno_stock: tuple[
        ServicioStock,
        ServicioCatalogo,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Verifica el descuento y reposicion de stock requeridos por Ventas (CU 6.1, 6.2 y 6.10)."""
    servicio_stock, servicio_catalogo, _, persistencia, admin_id, vendedor_id = (
        entorno_stock
    )

    servicio_catalogo.crear_producto(
        codigo="GOR-01%U",
        nombre="Gorra Clasica",
        categoria="ACCESORIOS",
        talle="U",
        precio_compra=Decimal("4000.00"),
        precio_venta=Decimal("9500.00"),
        actor_id=admin_id,
    )

    # Con stock 0 no se puede descontar (Extension 2b de Realizar una venta)
    with pytest.raises(ErrorStockInsuficiente) as exc_stock_cero:
        servicio_stock.descontar_stock(
            [("GOR-01%U", 1)],
            actor_id=vendedor_id,
        )
    assert exc_stock_cero.value.codigo_producto == "GOR-01%U"
    assert exc_stock_cero.value.stock_disponible == 0
    assert exc_stock_cero.value.cantidad_solicitada == 1

    # El Administrador ajusta el stock a 5 y se retoma el descuento
    servicio_stock.ajustar_stock(
        codigo_producto="GOR-01%U",
        cantidad_nueva=5,
        motivo="Ajuste desde venta bloqueada por stock 0",
        actor_id=admin_id,
    )

    # El Vendedor descuenta 2 unidades
    servicio_stock.descontar_stock(
        [("GOR-01%U", 1), ("GOR-01%U", 1)],
        actor_id=vendedor_id,
    )
    assert (
        servicio_stock.obtener_stock_actual("GOR-01%U", actor_id=vendedor_id) == 3
    )

    # Reingreso de 1 unidad por cambio o anulacion
    servicio_stock.reponer_stock(
        [("GOR-01%U", 1)],
        actor_id=vendedor_id,
    )
    assert (
        servicio_stock.obtener_stock_actual("GOR-01%U", actor_id=vendedor_id) == 4
    )

    # Desactivar el producto desde Catalogo invoca poner_stock_en_cero en ServicioStock
    servicio_catalogo.desactivar_producto("GOR-01%U", actor_id=admin_id)
    with persistencia.sesion_lectura() as sesion:
        stk_bd = sesion.get(Stock, "GOR-01%U")
        assert stk_bd is not None and stk_bd.cantidad == 0
