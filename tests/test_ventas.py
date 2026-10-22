"""Pruebas de integracion para Ventas sin ARCA: ticket no fiscal y pagos multiples (CU 6.1 y 6.14)."""

from collections.abc import Iterator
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
    Comprobante,
    ItemVenta,
    Pago,
    ProveedorBaseDatosLocal,
    ServicioPersistencia,
    Stock,
    Venta,
    ejecutar_migraciones,
    revertir_migraciones,
)
from configuracion import ModoBaseDatos, ZONA_HORARIA
from importacion import AnalizadorArchivosColeccion
from integracion_arca import EmisionComprobantes
from logica.caja import (
    ErrorCajaCerrada,
    ErrorOperacionEnCurso,
    MedioPago,
    ServicioCaja,
)
from logica.catalogo import ServicioCatalogo
from logica.stock import ServicioStock
from logica.usuarios import (
    ErrorPermisoDenegado,
    RolUsuario,
    ServicioUsuarios,
)
from logica.ventas import (
    DatosPagoVenta,
    DobleEmisionComprobantes,
    DobleImpresion,
    ErrorComprobanteNoSoportado,
    ErrorDatosVentaInvalidos,
    ErrorPagoExcedeTotal,
    ErrorPagoInsuficiente,
    ErrorPagoInvalidoVenta,
    ErrorProductoNoDisponibleVenta,
    ErrorStockInsuficienteVenta,
    ErrorVentaEnCursoNoEncontrada,
    GestionVentas,
    Impresion,
    ItemVentaEntrada,
    ServicioVentas,
    TipoComprobanteVenta,
)


@pytest.fixture(scope="module")
def url_postgresql_ventas() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de Ventas."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_ven_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55437",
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
            cfg_pg.write("port = 55437\n")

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

        url_admin = f"postgresql+psycopg://postgres@/postgres?host={dir_socket}&port=55437"
        motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
        with motor_admin.connect() as conn:
            conn.execute(text("CREATE DATABASE indumentaria_ventas_test"))
        motor_admin.dispose()

        url_prueba = (
            f"postgresql+psycopg://postgres@/indumentaria_ventas_test?host={dir_socket}&port=55437"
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
def entorno_ventas(
    url_postgresql_ventas: str,
) -> Iterator[
    tuple[
        ServicioVentas,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        DobleImpresion,
        DobleEmisionComprobantes,
        UUID,
        UUID,
    ]
]:
    """Prepara la base migrada con Ventas, Catalogo, Stock, Caja, Usuarios y dobles de prueba."""
    ejecutar_migraciones(url_postgresql_ventas, "head")
    bd_local = ProveedorBaseDatosLocal(url_postgresql_ventas)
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

    servicio_caja = ServicioCaja(
        persistencia=persistencia,
        gestion_usuarios=servicio_usuarios,
    )

    doble_impresion = DobleImpresion()
    doble_emision = DobleEmisionComprobantes()

    servicio_ventas = ServicioVentas(
        persistencia=persistencia,
        gestion_usuarios=servicio_usuarios,
        gestion_catalogo=servicio_catalogo,
        gestion_stock=servicio_stock,
        gestion_caja=servicio_caja,
        impresion=doble_impresion,
        emision_comprobantes=doble_emision,
    )

    admin = servicio_usuarios.crear_usuario(
        identificador="admin_ventas",
        nombre="Sofia Administradora",
        clave="AdminPass123",
        rol=RolUsuario.ADMINISTRADOR,
    )
    vendedor = servicio_usuarios.crear_usuario(
        identificador="vendedor_ventas",
        nombre="Mateo Vendedor",
        clave="VentaPass123",
        rol=RolUsuario.VENDEDOR,
        actor_id=admin.id,
    )

    try:
        yield (
            servicio_ventas,
            servicio_catalogo,
            servicio_stock,
            servicio_caja,
            servicio_usuarios,
            persistencia,
            doble_impresion,
            doble_emision,
            admin.id,
            vendedor.id,
        )
    finally:
        bd_local.cerrar()
        revertir_migraciones(url_postgresql_ventas, "base")


def test_cumplimiento_protocolos_ventas_impresion_y_arca(
    entorno_ventas: tuple[
        ServicioVentas,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        DobleImpresion,
        DobleEmisionComprobantes,
        UUID,
        UUID,
    ],
) -> None:
    """Verifica que ServicioVentas y los dobles cumplan los protocolos en tiempo de ejecucion."""
    (
        servicio_ventas,
        _,
        _,
        _,
        _,
        _,
        doble_impresion,
        doble_emision,
        _,
        _,
    ) = entorno_ventas

    assert isinstance(servicio_ventas, GestionVentas)
    assert isinstance(doble_impresion, Impresion)
    assert isinstance(doble_emision, EmisionComprobantes)


def test_escenario_principal_y_extension_4a_ticket_no_fiscal(
    entorno_ventas: tuple[
        ServicioVentas,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        DobleImpresion,
        DobleEmisionComprobantes,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.1 escenario principal y Extension 4a: venta con ticket no fiscal, descuento de stock y asociacion a caja."""
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        persistencia,
        doble_impresion,
        _,
        admin_id,
        vendedor_id,
    ) = entorno_ventas

    # Preparamos catalogo y stock inicial
    servicio_catalogo.crear_producto(
        codigo="REM-001%M",
        nombre="Remera Algodon Basica",
        categoria="REMERAS",
        talle="M",
        precio_compra=Decimal("8000.00"),
        precio_venta=Decimal("18000.00"),
        actor_id=admin_id,
    )
    servicio_catalogo.crear_producto(
        codigo="PAN-010%42",
        nombre="Jean Clasico Azul",
        categoria="PANTALONES",
        talle="42",
        precio_compra=Decimal("22000.00"),
        precio_venta=Decimal("45000.00"),
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        "REM-001%M", 5, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )
    servicio_stock.ajustar_stock(
        "PAN-010%42", 3, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )

    # Precondicion: no se puede iniciar ni realizar una venta con la caja cerrada
    with pytest.raises(ErrorCajaCerrada):
        servicio_ventas.iniciar_venta(actor_id=vendedor_id)

    with pytest.raises(ErrorCajaCerrada):
        servicio_ventas.realizar_venta(
            items=[("REM-001%M", 1)],
            pagos=[(MedioPago.EFECTIVO, Decimal("18000.00"))],
            actor_id=vendedor_id,
        )

    # Abrimos la jornada de caja
    jornada = servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("20000.00"),
    )

    # Paso 1: El Vendedor inicia una venta
    en_curso = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    assert en_curso.jornada_id == jornada.id
    assert en_curso.usuario_id == vendedor_id
    assert en_curso.total == Decimal("0.00")
    assert servicio_caja.hay_operacion_en_curso is True

    # Mientras la venta esta en curso, la caja no puede cerrarse (CU 6.4 Extension 1a)
    with pytest.raises(ErrorOperacionEnCurso):
        servicio_caja.cerrar_caja(
            {MedioPago.EFECTIVO: Decimal("20000.00")},
            actor_id=vendedor_id,
        )

    # Paso 2: El Vendedor agrega productos por codigo; el sistema muestra talle y precio actual, verifica stock y suma
    en_curso = servicio_ventas.agregar_producto_a_venta(
        en_curso.id, "REM-001%M", 1, actor_id=vendedor_id
    )
    assert len(en_curso.items) == 1
    assert en_curso.items[0].talle == "M"
    assert en_curso.items[0].precio_unitario == Decimal("18000.00")
    assert en_curso.total == Decimal("18000.00")

    # Se repite por una segunda unidad de la misma remera y un pantalon
    en_curso = servicio_ventas.agregar_producto_a_venta(
        en_curso.id, "REM-001%M", 1, actor_id=vendedor_id
    )
    en_curso = servicio_ventas.agregar_producto_a_venta(
        en_curso.id, "PAN-010%42", 1, actor_id=vendedor_id
    )

    # Paso 3: El sistema calcula el total (2 * 18.000 + 1 * 45.000 = 81.000,00)
    assert len(en_curso.items) == 2
    assert en_curso.items[0].cantidad == 2
    assert en_curso.items[0].subtotal == Decimal("36000.00")
    assert en_curso.items[1].talle == "42"
    assert en_curso.items[1].subtotal == Decimal("45000.00")
    assert en_curso.subtotal == Decimal("81000.00")
    assert en_curso.total == Decimal("81000.00")

    # Paso 4 y Extension 4a: El Vendedor elige ticket no fiscal
    en_curso = servicio_ventas.seleccionar_comprobante_venta(
        en_curso.id, TipoComprobanteVenta.TICKET_NO_FISCAL, actor_id=vendedor_id
    )
    assert en_curso.tipo_comprobante == TipoComprobanteVenta.TICKET_NO_FISCAL

    # En Etapa 07 (sin ARCA), elegir factura_b lanza ErrorComprobanteNoSoportado
    with pytest.raises(ErrorComprobanteNoSoportado):
        servicio_ventas.seleccionar_comprobante_venta(
            en_curso.id, TipoComprobanteVenta.FACTURA_B, actor_id=vendedor_id
        )

    # Paso 5: El Vendedor registra el pago con un medio que cubre el total
    en_curso = servicio_ventas.registrar_pago_en_venta(
        en_curso.id, MedioPago.DEBITO, Decimal("81000.00"), actor_id=vendedor_id
    )
    assert en_curso.total_pagado == Decimal("81000.00")
    assert en_curso.saldo_pendiente == Decimal("0.00")

    # Pasos 6, 8 y 9: El sistema verifica que los pagos cubran el total, registra la venta,
    # descuenta el stock, la asocia a la jornada de caja y emite el ticket no fiscal
    venta_1 = servicio_ventas.confirmar_venta(en_curso.id, actor_id=vendedor_id)

    assert venta_1.id == en_curso.id
    assert venta_1.jornada_id == jornada.id
    assert venta_1.usuario_id == vendedor_id
    assert venta_1.fecha_hora.tzinfo == ZONA_HORARIA
    assert venta_1.subtotal == Decimal("81000.00")
    assert venta_1.recargo_total == Decimal("0.00")
    assert venta_1.total == Decimal("81000.00")
    assert venta_1.estado == "completada"
    assert len(venta_1.items) == 2
    assert len(venta_1.pagos) == 1
    assert venta_1.pagos[0].medio_pago == MedioPago.DEBITO
    assert venta_1.pagos[0].importe == Decimal("81000.00")

    # Comprobante ticket no fiscal correlativo #1 con punto_venta = None
    assert venta_1.comprobante.tipo_comprobante == TipoComprobanteVenta.TICKET_NO_FISCAL
    assert venta_1.comprobante.numero_comprobante == 1
    assert venta_1.comprobante.punto_venta is None
    assert venta_1.comprobante.cae is None
    assert venta_1.comprobante.vencimiento_cae is None
    assert venta_1.comprobante.importe_total == Decimal("81000.00")

    # El stock se desconto en Stock (REM-001%M: 5 -> 3; PAN-010%42: 3 -> 2)
    assert (
        servicio_stock.obtener_stock_actual("REM-001%M", actor_id=vendedor_id) == 3
    )
    assert (
        servicio_stock.obtener_stock_actual("PAN-010%42", actor_id=vendedor_id) == 2
    )

    # El comprobante fue impreso en el doble de Impresion
    assert len(doble_impresion.comprobantes_impresos) == 1
    comp_impreso, venta_impresa = doble_impresion.comprobantes_impresos[0]
    assert comp_impreso.id == venta_1.comprobante.id
    assert venta_impresa.id == venta_1.id

    # La operacion en curso finalizo en Caja
    assert servicio_caja.hay_operacion_en_curso is False

    # Segunda venta mediante el metodo directo realizar_venta -> ticket no fiscal #2
    venta_2 = servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="REM-001%M", cantidad=1)],
        pagos=[DatosPagoVenta(medio_pago=MedioPago.EFECTIVO, importe=Decimal("18000.00"))],
        actor_id=admin_id,
    )
    assert venta_2.comprobante.numero_comprobante == 2
    assert venta_2.comprobante.punto_venta is None
    assert (
        servicio_stock.obtener_stock_actual("REM-001%M", actor_id=vendedor_id) == 2
    )
    assert len(doble_impresion.comprobantes_impresos) == 2

    # Verificacion directa en PostgreSQL
    with persistencia.sesion_lectura() as sesion:
        ventas_bd = list(sesion.scalars(select(Venta)).all())
        items_bd = list(sesion.scalars(select(ItemVenta)).all())
        pagos_bd = list(sesion.scalars(select(Pago)).all())
        comprobantes_bd = list(
            sesion.scalars(
                select(Comprobante).order_by(Comprobante.numero_comprobante.asc())
            ).all()
        )
        assert len(ventas_bd) == 2
        assert len(items_bd) == 3
        assert len(pagos_bd) == 2
        assert [c.numero_comprobante for c in comprobantes_bd] == [1, 2]


def test_extension_2a_codigo_inexistente_o_producto_desactivado(
    entorno_ventas: tuple[
        ServicioVentas,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        DobleImpresion,
        DobleEmisionComprobantes,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.1 Extension 2a: codigo inexistente o producto desactivado informa error y no se agrega."""
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        persistencia,
        _,
        _,
        admin_id,
        vendedor_id,
    ) = entorno_ventas

    servicio_catalogo.crear_producto(
        codigo="CAM-100%L",
        nombre="Campera Abrigo",
        categoria="CAMPERAS",
        talle="L",
        precio_compra=Decimal("30000.00"),
        precio_venta=Decimal("65000.00"),
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        "CAM-100%L", 4, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )
    servicio_catalogo.desactivar_producto("CAM-100%L", actor_id=admin_id)

    servicio_caja.abrir_caja(actor_id=vendedor_id)
    en_curso = servicio_ventas.iniciar_venta(actor_id=vendedor_id)

    # 1. Codigo que no existe en el catalogo
    with pytest.raises(ErrorProductoNoDisponibleVenta) as exc_inexistente:
        servicio_ventas.agregar_producto_a_venta(
            en_curso.id, "NO-EXISTE%XL", 1, actor_id=vendedor_id
        )
    assert exc_inexistente.value.codigo_producto == "NO-EXISTE%XL"

    # 2. Producto desactivado intentado por un Vendedor
    with pytest.raises(ErrorProductoNoDisponibleVenta) as exc_desact_vend:
        servicio_ventas.agregar_producto_a_venta(
            en_curso.id, "CAM-100%L", 1, actor_id=vendedor_id
        )
    assert exc_desact_vend.value.codigo_producto == "CAM-100%L"

    # 3. Producto desactivado intentado por un Administrador (tambien debe bloquearse en la venta)
    with pytest.raises(ErrorProductoNoDisponibleVenta) as exc_desact_adm:
        servicio_ventas.agregar_producto_a_venta(
            en_curso.id, "CAM-100%L", 1, actor_id=admin_id
        )
    assert exc_desact_adm.value.codigo_producto == "CAM-100%L"

    # El carrito sigue vacio sin haber agregado nada
    estado = servicio_ventas.obtener_venta_en_curso(
        en_curso.id, actor_id=vendedor_id
    )
    assert estado.items == ()
    assert estado.total == Decimal("0.00")

    servicio_ventas.cancelar_venta(en_curso.id, actor_id=vendedor_id)

    with persistencia.sesion_lectura() as sesion:
        assert list(sesion.scalars(select(Venta)).all()) == []


def test_extension_2b_stock_cero_o_insuficiente_vendedor_y_administrador(
    entorno_ventas: tuple[
        ServicioVentas,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        DobleImpresion,
        DobleEmisionComprobantes,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.1 Extension 2b: bloqueo con stock 0 o insuficiente; Vendedor ve solo bloqueo y Administrador ajusta stock y retoma paso 2."""
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        _,
        _,
        _,
        admin_id,
        vendedor_id,
    ) = entorno_ventas

    # Producto con stock 0 inicial
    servicio_catalogo.crear_producto(
        codigo="BUZ-200%S",
        nombre="Buzo Canguro Gris",
        categoria="BUZOS",
        talle="S",
        precio_compra=Decimal("15000.00"),
        precio_venta=Decimal("32000.00"),
        actor_id=admin_id,
    )
    servicio_caja.abrir_caja(actor_id=vendedor_id)

    # --- Caso A: Quien opera es Vendedor -> ve solo el bloqueo (ofrece_ajuste_stock=False) ---
    venta_vendedor = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    with pytest.raises(ErrorStockInsuficienteVenta) as exc_vendedor:
        servicio_ventas.agregar_producto_a_venta(
            venta_vendedor.id, "BUZ-200%S", 1, actor_id=vendedor_id
        )
    assert exc_vendedor.value.codigo_producto == "BUZ-200%S"
    assert exc_vendedor.value.stock_disponible == 0
    assert exc_vendedor.value.cantidad_solicitada == 1
    assert exc_vendedor.value.ofrece_ajuste_stock is False

    # Si el Vendedor intenta invocar ajustar_stock_desde_venta, el sistema se lo impide por permisos
    with pytest.raises(ErrorPermisoDenegado):
        servicio_ventas.ajustar_stock_desde_venta(
            "BUZ-200%S", 2, "Intento vendedor", actor_id=vendedor_id
        )
    servicio_ventas.cancelar_venta(venta_vendedor.id, actor_id=vendedor_id)

    # --- Caso B: Quien opera es Administrador -> ofrece ajustar stock (ofrece_ajuste_stock=True) y vuelve al paso 2 ---
    venta_admin = servicio_ventas.iniciar_venta(actor_id=admin_id)
    with pytest.raises(ErrorStockInsuficienteVenta) as exc_admin:
        servicio_ventas.agregar_producto_a_venta(
            venta_admin.id, "BUZ-200%S", 1, actor_id=admin_id
        )
    assert exc_admin.value.stock_disponible == 0
    assert exc_admin.value.ofrece_ajuste_stock is True

    # El Administrador realiza el ajuste de stock (poniendo 2 unidades) desde la venta
    ajuste = servicio_ventas.ajustar_stock_desde_venta(
        "BUZ-200%S",
        2,
        "Prenda encontrada en perchero",
        actor_id=admin_id,
    )
    assert ajuste.cantidad_anterior == 0
    assert ajuste.cantidad_nueva == 2

    # Vuelve al paso 2 y agrega 2 unidades con exito
    estado_admin = servicio_ventas.agregar_producto_a_venta(
        venta_admin.id, "BUZ-200%S", 2, actor_id=admin_id
    )
    assert len(estado_admin.items) == 1
    assert estado_admin.items[0].cantidad == 2
    assert estado_admin.total == Decimal("64000.00")

    # --- Caso C: Stock insuficiente pero mayor a 0 (hay 2 en stock y se intenta agregar una 3ra unidad) ---
    with pytest.raises(ErrorStockInsuficienteVenta) as exc_insuf:
        servicio_ventas.agregar_producto_a_venta(
            venta_admin.id, "BUZ-200%S", 1, actor_id=admin_id
        )
    assert exc_insuf.value.stock_disponible == 2
    assert exc_insuf.value.cantidad_solicitada == 3
    assert exc_insuf.value.ofrece_ajuste_stock is True

    # El Administrador confirma la venta por las 2 unidades disponibles
    confirmada = servicio_ventas.confirmar_venta(
        venta_admin.id,
        actor_id=admin_id,
        pagos=[(MedioPago.TRANSFERENCIA, Decimal("64000.00"))],
    )
    assert confirmada.total == Decimal("64000.00")
    assert servicio_stock.obtener_stock_actual("BUZ-200%S", actor_id=admin_id) == 0


def test_extension_2c_cancelar_venta_antes_de_confirmar(
    entorno_ventas: tuple[
        ServicioVentas,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        DobleImpresion,
        DobleEmisionComprobantes,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.1 Extension 2c: cancelar la venta descarta todo sin descontar stock ni registrar pagos."""
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        persistencia,
        doble_impresion,
        _,
        admin_id,
        vendedor_id,
    ) = entorno_ventas

    servicio_catalogo.crear_producto(
        codigo="REM-300%L",
        nombre="Remera Estampada",
        categoria="REMERAS",
        talle="L",
        precio_compra=Decimal("7000.00"),
        precio_venta=Decimal("16000.00"),
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        "REM-300%L", 4, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )
    servicio_caja.abrir_caja(actor_id=vendedor_id)

    en_curso = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    servicio_ventas.agregar_producto_a_venta(
        en_curso.id, "REM-300%L", 2, actor_id=vendedor_id
    )
    servicio_ventas.registrar_pago_en_venta(
        en_curso.id, MedioPago.EFECTIVO, Decimal("32000.00"), actor_id=vendedor_id
    )

    # Extension 2c: El Vendedor cancela antes de confirmar
    servicio_ventas.cancelar_venta(en_curso.id, actor_id=vendedor_id)

    # Ya no existe como venta en curso
    with pytest.raises(ErrorVentaEnCursoNoEncontrada):
        servicio_ventas.obtener_venta_en_curso(en_curso.id, actor_id=vendedor_id)

    # Garantias minimas: stock intacto en 4, sin ventas ni pagos ni impresiones, y caja libre
    assert servicio_stock.obtener_stock_actual("REM-300%L", actor_id=vendedor_id) == 4
    assert doble_impresion.comprobantes_impresos == []
    assert servicio_caja.hay_operacion_en_curso is False

    with persistencia.sesion_lectura() as sesion:
        assert list(sesion.scalars(select(Venta)).all()) == []
        assert list(sesion.scalars(select(Pago)).all()) == []
        assert list(sesion.scalars(select(Comprobante)).all()) == []


def test_extension_5a_pagos_multiples_y_arqueo_en_caja(
    entorno_ventas: tuple[
        ServicioVentas,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        DobleImpresion,
        DobleEmisionComprobantes,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.1 Extension 5a y Subfuncion 6.14: pago combinado con multiples medios de pago."""
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        _,
        _,
        _,
        admin_id,
        vendedor_id,
    ) = entorno_ventas

    servicio_catalogo.crear_producto(
        codigo="VES-400%M",
        nombre="Vestido Fiesta",
        categoria="VESTIDOS",
        talle="M",
        precio_compra=Decimal("40000.00"),
        precio_venta=Decimal("95000.00"),
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        "VES-400%M", 2, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )
    servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("10000.00"),
    )

    en_curso = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    en_curso = servicio_ventas.agregar_producto_a_venta(
        en_curso.id, "VES-400%M", 1, actor_id=vendedor_id
    )
    assert en_curso.total == Decimal("95000.00")

    # Extension 5a: El cliente paga con 4 medios de pago distintos hasta cubrir los $95.000,00
    en_curso = servicio_ventas.registrar_pago_en_venta(
        en_curso.id, MedioPago.EFECTIVO, Decimal("25000.00"), actor_id=vendedor_id
    )
    assert en_curso.total_pagado == Decimal("25000.00")
    assert en_curso.saldo_pendiente == Decimal("70000.00")

    en_curso = servicio_ventas.registrar_pago_en_venta(
        en_curso.id, MedioPago.DEBITO, Decimal("30000.00"), actor_id=vendedor_id
    )
    en_curso = servicio_ventas.registrar_pago_en_venta(
        en_curso.id, MedioPago.QR, Decimal("15000.00"), actor_id=vendedor_id
    )
    en_curso = servicio_ventas.registrar_pago_en_venta(
        en_curso.id,
        MedioPago.CREDITO_1_PAGO,
        Decimal("25000.00"),
        actor_id=vendedor_id,
    )
    assert en_curso.total_pagado == Decimal("95000.00")
    assert en_curso.saldo_pendiente == Decimal("0.00")

    venta = servicio_ventas.confirmar_venta(en_curso.id, actor_id=vendedor_id)
    assert len(venta.pagos) == 4
    assert sum((p.importe for p in venta.pagos), Decimal("0.00")) == Decimal("95000.00")

    # Verificar que el arqueo de Caja refleja todos los medios de pago registrados en la venta
    esperado_caja = servicio_caja.calcular_esperado_arqueo(actor_id=vendedor_id)
    assert esperado_caja[MedioPago.EFECTIVO] == Decimal("35000.00")  # 10.000 inicial + 25.000
    assert esperado_caja[MedioPago.DEBITO] == Decimal("30000.00")
    assert esperado_caja[MedioPago.QR] == Decimal("15000.00")
    assert esperado_caja[MedioPago.CREDITO_1_PAGO] == Decimal("25000.00")
    assert esperado_caja[MedioPago.TRANSFERENCIA] == Decimal("0.00")


def test_extension_6a_pagos_no_cubren_total_o_exceden_total_y_validaciones_pago(
    entorno_ventas: tuple[
        ServicioVentas,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        DobleImpresion,
        DobleEmisionComprobantes,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.1 Extension 6a y Subfuncion 6.14: pagos insuficientes, pagos excedidos y ajuste posterior."""
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        persistencia,
        doble_impresion,
        _,
        admin_id,
        vendedor_id,
    ) = entorno_ventas

    servicio_catalogo.crear_producto(
        codigo="SWE-500%U",
        nombre="Sweater Lana",
        categoria="TEJIDOS",
        talle="U",
        precio_compra=Decimal("14000.00"),
        precio_venta=Decimal("30000.00"),
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        "SWE-500%U", 3, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )
    servicio_caja.abrir_caja(actor_id=vendedor_id)

    en_curso = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    servicio_ventas.agregar_producto_a_venta(
        en_curso.id, "SWE-500%U", 1, actor_id=vendedor_id
    )

    # Validaciones de Subfuncion 6.14 (medios no permitidos en venta normal o importes invalidos)
    with pytest.raises(ErrorPagoInvalidoVenta, match="saldo_a_favor"):
        servicio_ventas.registrar_pago_en_venta(
            en_curso.id, "saldo_a_favor", Decimal("10000.00"), actor_id=vendedor_id
        )

    with pytest.raises(ErrorPagoInvalidoVenta, match="cuotas"):
        servicio_ventas.registrar_pago_en_venta(
            en_curso.id, MedioPago.CREDITO_CUOTAS, Decimal("30000.00"), actor_id=vendedor_id
        )

    with pytest.raises(ErrorPagoInvalidoVenta):
        servicio_ventas.registrar_pago_en_venta(
            en_curso.id, MedioPago.EFECTIVO, Decimal("0.00"), actor_id=vendedor_id
        )

    with pytest.raises(ErrorPagoInvalidoVenta):
        servicio_ventas.registrar_pago_en_venta(
            en_curso.id, MedioPago.EFECTIVO, 30000.0, actor_id=vendedor_id  # type: ignore[arg-type]
        )

    # --- Extension 6a: Los pagos no cubren el total ($20.000 < $30.000) ---
    servicio_ventas.registrar_pago_en_venta(
        en_curso.id, MedioPago.EFECTIVO, Decimal("20000.00"), actor_id=vendedor_id
    )
    with pytest.raises(ErrorPagoInsuficiente) as exc_insuf:
        servicio_ventas.confirmar_venta(en_curso.id, actor_id=vendedor_id)

    assert exc_insuf.value.total_venta == Decimal("30000.00")
    assert exc_insuf.value.total_pagado == Decimal("20000.00")
    assert exc_insuf.value.faltante == Decimal("10000.00")

    # Garantias minimas: no se confirmo la venta ni se desconto stock
    assert servicio_stock.obtener_stock_actual("SWE-500%U", actor_id=vendedor_id) == 3
    assert doble_impresion.comprobantes_impresos == []

    # --- Pagos que superan el total ($35.000 > $30.000) tampoco se admiten ---
    servicio_ventas.registrar_pago_en_venta(
        en_curso.id, MedioPago.QR, Decimal("15000.00"), actor_id=vendedor_id
    )
    with pytest.raises(ErrorPagoExcedeTotal) as exc_excede:
        servicio_ventas.confirmar_venta(en_curso.id, actor_id=vendedor_id)

    assert exc_excede.value.total_venta == Decimal("30000.00")
    assert exc_excede.value.total_pagado == Decimal("35000.00")
    assert exc_excede.value.excedente == Decimal("5000.00")
    assert servicio_stock.obtener_stock_actual("SWE-500%U", actor_id=vendedor_id) == 3

    # --- El Vendedor ajusta los pagos para cubrir exactamente los $30.000,00 y confirma ---
    servicio_ventas.reemplazar_pagos_en_venta(
        en_curso.id,
        [
            (MedioPago.EFECTIVO, Decimal("20000.00")),
            (MedioPago.QR, Decimal("10000.00")),
        ],
        actor_id=vendedor_id,
    )
    venta_confirmada = servicio_ventas.confirmar_venta(
        en_curso.id, actor_id=vendedor_id
    )
    assert venta_confirmada.total == Decimal("30000.00")
    assert servicio_stock.obtener_stock_actual("SWE-500%U", actor_id=vendedor_id) == 2

    with persistencia.sesion_lectura() as sesion:
        stk = sesion.get(Stock, "SWE-500%U")
        assert stk is not None and stk.cantidad == 2


def test_descuentos_y_edicion_de_precio_unitario_en_venta_sin_alterar_catalogo(
    entorno_ventas: tuple[
        ServicioVentas,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        DobleImpresion,
        DobleEmisionComprobantes,
        UUID,
        UUID,
    ],
) -> None:
    """Verifica que tanto Vendedor como Administrador puedan aplicar descuentos o editar precio unitario sin alterar el catalogo."""
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        _,
        _,
        _,
        admin_id,
        vendedor_id,
    ) = entorno_ventas

    servicio_catalogo.crear_producto(
        codigo="CHA-600%M",
        nombre="Chomba Pique",
        categoria="CHOMBAS",
        talle="M",
        precio_compra=Decimal("10000.00"),
        precio_venta=Decimal("25000.00"),
        actor_id=admin_id,
    )
    servicio_catalogo.crear_producto(
        codigo="BER-601%40",
        nombre="Bermuda Gabardina",
        categoria="BERMUDAS",
        talle="40",
        precio_compra=Decimal("12000.00"),
        precio_venta=Decimal("30000.00"),
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        "CHA-600%M", 10, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )
    servicio_stock.ajustar_stock(
        "BER-601%40", 10, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )
    servicio_caja.abrir_caja(actor_id=vendedor_id)

    # 1. Vendedor realiza venta con porcentaje_descuento por item (10% sobre 25.000 = 22.500)
    #    y precio_unitario editado en el segundo item (27.500 en lugar de 30.000) -> total 50.000
    venta_vendedor = servicio_ventas.realizar_venta(
        items=[
            ItemVentaEntrada(
                codigo_producto="CHA-600%M",
                cantidad=1,
                porcentaje_descuento=Decimal("10.00"),
            ),
            ItemVentaEntrada(
                codigo_producto="BER-601%40",
                cantidad=1,
                precio_unitario=Decimal("27500.00"),
            ),
        ],
        pagos=[(MedioPago.EFECTIVO, Decimal("50000.00"))],
        actor_id=vendedor_id,
    )
    assert venta_vendedor.subtotal_lista == Decimal("55000.00")
    assert venta_vendedor.descuento_total == Decimal("5000.00")
    assert venta_vendedor.subtotal == Decimal("50000.00")
    assert venta_vendedor.total == Decimal("50000.00")
    assert venta_vendedor.items[0].precio_unitario == Decimal("22500.00")
    assert venta_vendedor.items[1].precio_unitario == Decimal("27500.00")

    # 2. Administrador realiza venta aplicando descuento global por monto ($5.000 sobre $55.000 = $50.000)
    en_curso_adm = servicio_ventas.iniciar_venta(actor_id=admin_id)
    servicio_ventas.agregar_producto_a_venta(
        en_curso_adm.id,
        "CHA-600%M",
        1,
        actor_id=admin_id,
    )
    servicio_ventas.agregar_producto_a_venta(
        en_curso_adm.id,
        "BER-601%40",
        1,
        actor_id=admin_id,
    )
    en_curso_adm = servicio_ventas.aplicar_descuento_venta(
        en_curso_adm.id,
        actor_id=admin_id,
        monto_descuento=Decimal("5000.00"),
    )
    assert en_curso_adm.subtotal_lista == Decimal("55000.00")
    assert en_curso_adm.descuento_total == Decimal("5000.00")
    assert en_curso_adm.total == Decimal("50000.00")

    venta_admin = servicio_ventas.confirmar_venta(
        en_curso_adm.id,
        actor_id=admin_id,
        pagos=[(MedioPago.DEBITO, Decimal("50000.00"))],
    )
    assert venta_admin.total == Decimal("50000.00")

    # El catalogo conserva intactos sus precios originales de lista ($25.000 y $30.000)
    prod_cha = servicio_catalogo.obtener_producto("CHA-600%M", actor_id=admin_id)
    prod_ber = servicio_catalogo.obtener_producto("BER-601%40", actor_id=admin_id)
    assert prod_cha.precio_venta == Decimal("25000.00")
    assert prod_ber.precio_venta == Decimal("30000.00")

    # Validacion de descuentos invalidos (>100% o monto mayor al precio)
    with pytest.raises(ErrorDatosVentaInvalidos):
        servicio_ventas.realizar_venta(
            items=[
                ItemVentaEntrada(
                    codigo_producto="CHA-600%M",
                    cantidad=1,
                    porcentaje_descuento=Decimal("120.00"),
                )
            ],
            pagos=[(MedioPago.EFECTIVO, Decimal("1000.00"))],
            actor_id=vendedor_id,
        )
