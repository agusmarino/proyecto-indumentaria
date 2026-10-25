"""Pruebas de integracion para Cambios de mercaderia (CU 6.2) y Anulaciones de ventas (CU 6.10)."""

from collections.abc import Iterator
from decimal import Decimal
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID, uuid4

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
from configuracion import ModoBaseDatos
from importacion import AnalizadorArchivosColeccion
from integracion_arca import TipoComprobanteFiscal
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
    ErrorCambioEnCursoNoEncontrado,
    ErrorCambioMenorAlSaldo,
    ErrorCancelacionCambioConNotaCreditoEmitida,
    ErrorDatosVentaInvalidos,
    ErrorEmisionFacturaARCA,
    ErrorEmisionNotaCreditoARCA,
    ErrorPagoExcedeTotal,
    ErrorPagoInsuficiente,
    ErrorPagoInvalidoVenta,
    ErrorPrendaDevueltaInvalida,
    ErrorPrendaYaDevuelta,
    ErrorProductoNoDisponibleVenta,
    ErrorStockInsuficienteVenta,
    ErrorVentaNoEncontrada,
    ErrorVentaYaAnulada,
    GestionVentas,
    ItemVentaEntrada,
    ServicioVentas,
    TipoComprobanteVenta,
)


@pytest.fixture(scope="module")
def url_postgresql_cambios_anulaciones() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de Cambios y Anulaciones."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_cya_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55439",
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
            cfg_pg.write("port = 55439\n")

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

        url_admin = f"postgresql+psycopg://postgres@/postgres?host={dir_socket}&port=55439"
        motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
        with motor_admin.connect() as conn:
            conn.execute(text("CREATE DATABASE indumentaria_cambios_anulaciones_test"))
        motor_admin.dispose()

        url_prueba = (
            f"postgresql+psycopg://postgres@/indumentaria_cambios_anulaciones_test?host={dir_socket}&port=55439"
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
def entorno_cambios_anulaciones(
    url_postgresql_cambios_anulaciones: str,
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
    ejecutar_migraciones(url_postgresql_cambios_anulaciones, "head")
    bd_local = ProveedorBaseDatosLocal(url_postgresql_cambios_anulaciones)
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
        identificador="dueno_cya",
        nombre="Dueno Cambios y Anulaciones",
        clave="ClaveSeguraAdmin123",
        rol=RolUsuario.ADMINISTRADOR,
    )
    vendedor = servicio_usuarios.crear_usuario(
        identificador="vendedor_cya",
        nombre="Vendedor Cambios y Anulaciones",
        rol=RolUsuario.VENDEDOR,
        clave="ClaveVendedor456",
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
        revertir_migraciones(url_postgresql_cambios_anulaciones, "base")


def _cargar_producto_con_stock(
    servicio_catalogo: ServicioCatalogo,
    servicio_stock: ServicioStock,
    *,
    codigo: str,
    nombre: str,
    categoria: str,
    talle: str,
    precio_compra: Decimal,
    precio_venta: Decimal,
    stock_inicial: int,
    admin_id: UUID,
) -> None:
    """Crea un producto en el catalogo y le asigna stock inicial."""
    servicio_catalogo.crear_producto(
        codigo=codigo,
        nombre=nombre,
        categoria=categoria,
        talle=talle,
        precio_compra=precio_compra,
        precio_venta=precio_venta,
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        codigo_producto=codigo,
        cantidad_nueva=stock_inicial,
        motivo="Stock inicial de prueba",
        actor_id=admin_id,
        es_carga_inicial=True,
    )


# =============================================================================
# CU 6.2 — Realizar un cambio
# =============================================================================


def test_realizar_cambio_escenario_principal_factura_b_y_aumento_de_precio(
    entorno_cambios_anulaciones: tuple[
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
    """CU 6.2 Escenario principal:
    - El saldo a favor es el precio actual de la prenda devuelta.
    - La Nota de Credito B va solo por esa prenda y por el valor de la venta original.
    - La nueva venta se factura con Factura B y la diferencia se paga con medios habituales.
    - El stock de la prenda devuelta suma 1 y el de las prendas nuevas se descuenta.
    """
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        persistencia,
        doble_impresion,
        doble_emision,
        admin_id,
        vendedor_id,
    ) = entorno_cambios_anulaciones

    assert isinstance(servicio_ventas, GestionVentas)

    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="REM-ORIG-M",
        nombre="Remera Algodon M",
        categoria="Remeras",
        talle="M",
        precio_compra=Decimal("8000.00"),
        precio_venta=Decimal("15000.00"),
        stock_inicial=5,
        admin_id=admin_id,
    )
    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="PAN-ORIG-40",
        nombre="Pantalon Gabardina 40",
        categoria="Pantalones",
        talle="40",
        precio_compra=Decimal("14000.00"),
        precio_venta=Decimal("25000.00"),
        stock_inicial=4,
        admin_id=admin_id,
    )
    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="CAM-NUEVA-L",
        nombre="Campera Abrigo L",
        categoria="Camperas",
        talle="L",
        precio_compra=Decimal("18000.00"),
        precio_venta=Decimal("28000.00"),
        stock_inicial=3,
        admin_id=admin_id,
    )

    jornada = servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("10000.00"),
    )

    # Venta original facturada con 2 prendas diferentes ($15.000 + $25.000 = $40.000)
    venta_original = servicio_ventas.realizar_venta(
        items=[("REM-ORIG-M", 1), ("PAN-ORIG-40", 1)],
        pagos=[(MedioPago.DEBITO, Decimal("40000.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
    )
    assert venta_original.total == Decimal("40000.00")
    assert venta_original.comprobante.tipo_comprobante == TipoComprobanteVenta.FACTURA_B
    assert venta_original.comprobante.cae is not None
    assert servicio_stock.obtener_stock_actual("REM-ORIG-M", actor_id=vendedor_id) == 4

    # El precio de la remera sube en el catalogo de $15.000 a $18.000 antes del cambio
    servicio_catalogo.modificar_producto(
        "REM-ORIG-M",
        precio_venta=Decimal("18000.00"),
        actor_id=admin_id,
    )

    # Paso 1 y 2: buscar la venta original con el comprobante que trae el cliente
    venta_buscada = servicio_ventas.buscar_venta_por_comprobante(
        venta_original.comprobante.numero_comprobante,
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        punto_venta=venta_original.comprobante.punto_venta,
        actor_id=vendedor_id,
    )
    assert venta_buscada.id == venta_original.id

    # Paso 1 a 5: iniciar cambio y seleccionar la prenda a devolver ("REM-ORIG-M")
    cambio = servicio_ventas.iniciar_cambio(
        actor_id=vendedor_id,
        venta_origen_id=venta_buscada.id,
    )
    # Mientras el cambio esta en curso, la caja no se puede cerrar (CU 6.4 Ext 1a)
    with pytest.raises(ErrorOperacionEnCurso):
        servicio_caja.cerrar_caja(
            {MedioPago.EFECTIVO: Decimal("10000.00")},
            actor_id=vendedor_id,
        )

    cambio = servicio_ventas.seleccionar_prenda_devuelta_en_cambio(
        cambio.id,
        "REM-ORIG-M",
        actor_id=vendedor_id,
    )
    assert cambio.prenda_devuelta is not None
    # El saldo a favor es el precio actual ($18.000), mientras que el valor de venta original fue $15.000
    assert cambio.prenda_devuelta.saldo_a_favor == Decimal("18000.00")
    assert cambio.prenda_devuelta.valor_venta_original == Decimal("15000.00")
    assert cambio.saldo_a_favor == Decimal("18000.00")
    assert cambio.requiere_nota_credito is True

    # Paso 6 y 7: agregar prenda nueva ("CAM-NUEVA-L" de $28.000) -> diferencia a pagar = $10.000
    cambio = servicio_ventas.agregar_producto_a_cambio(
        cambio.id,
        "CAM-NUEVA-L",
        1,
        actor_id=vendedor_id,
    )
    assert cambio.total == Decimal("28000.00")
    assert cambio.diferencia_a_pagar == Decimal("10000.00")
    assert cambio.saldo_pendiente == Decimal("10000.00")

    # Paso 8 y 9: elegir Factura B y registrar el pago de la diferencia ($10.000 en efectivo)
    cambio = servicio_ventas.seleccionar_comprobante_cambio(
        cambio.id,
        TipoComprobanteVenta.FACTURA_B,
        actor_id=vendedor_id,
    )
    cambio = servicio_ventas.registrar_pago_en_cambio(
        cambio.id,
        MedioPago.EFECTIVO,
        Decimal("10000.00"),
        actor_id=vendedor_id,
    )
    assert cambio.saldo_pendiente == Decimal("0.00")

    # Paso 10 a 13: confirmar cambio
    resultado_cambio = servicio_ventas.confirmar_cambio(
        cambio.id,
        actor_id=vendedor_id,
    )

    # Verificar Nota de Credito B: solo por la prenda devuelta y por el valor de la venta original ($15.000)
    assert resultado_cambio.nota_credito is not None
    assert (
        resultado_cambio.nota_credito.tipo_comprobante
        == TipoComprobanteFiscal.NOTA_CREDITO_B.value
    )
    assert resultado_cambio.nota_credito.importe_total == Decimal("15000.00")
    assert resultado_cambio.nota_credito.cae is not None
    assert (
        resultado_cambio.nota_credito.comprobante_asociado_id
        == venta_original.comprobante.id
    )

    # Verificar nueva venta y nueva Factura B por $28.000
    assert resultado_cambio.saldo_a_favor_aplicado == Decimal("18000.00")
    assert resultado_cambio.diferencia_abonada == Decimal("10000.00")
    assert resultado_cambio.venta_nueva.es_cambio is True
    assert resultado_cambio.venta_nueva.venta_origen_id == venta_original.id
    assert resultado_cambio.venta_nueva.codigo_prenda_devuelta == "REM-ORIG-M"
    assert resultado_cambio.venta_nueva.total == Decimal("28000.00")
    assert resultado_cambio.venta_nueva.jornada_id == jornada.id
    assert (
        resultado_cambio.venta_nueva.comprobante.tipo_comprobante
        == TipoComprobanteVenta.FACTURA_B
    )
    assert resultado_cambio.venta_nueva.comprobante.cae is not None
    assert resultado_cambio.venta_nueva.comprobante.importe_total == Decimal("28000.00")

    # Verificar stock: la remera volvio al stock (4 -> 5) y la campera se desconto (3 -> 2)
    assert servicio_stock.obtener_stock_actual("REM-ORIG-M", actor_id=vendedor_id) == 5
    assert servicio_stock.obtener_stock_actual("CAM-NUEVA-L", actor_id=vendedor_id) == 2

    # Verificar que se imprimio el comprobante de la nueva venta
    assert len(doble_impresion.comprobantes_impresos) == 2
    assert (
        doble_impresion.comprobantes_impresos[-1][1].id
        == resultado_cambio.venta_nueva.id
    )

    # Verificar en BD y en el arqueo de caja que solo ingreso la diferencia ($10.000 en efectivo)
    esperado_caja = servicio_caja.calcular_esperado_arqueo(actor_id=vendedor_id)
    assert esperado_caja[MedioPago.EFECTIVO] == Decimal("20000.00")  # 10000 inicial + 10000 diferencia
    assert esperado_caja[MedioPago.DEBITO] == Decimal("40000.00")


def test_realizar_cambio_venta_original_con_boleta_no_fiscal_omite_nota_credito(
    entorno_cambios_anulaciones: tuple[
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
    """CU 6.2 Extension 2b: si la venta original fue con ticket no fiscal, no se emite Nota de Credito B."""
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        _,
        _,
        doble_emision,
        admin_id,
        vendedor_id,
    ) = entorno_cambios_anulaciones

    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="BUZ-01",
        nombre="Buzo Canguro M",
        categoria="Buzos",
        talle="M",
        precio_compra=Decimal("10000.00"),
        precio_venta=Decimal("20000.00"),
        stock_inicial=2,
        admin_id=admin_id,
    )
    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="BUZ-02",
        nombre="Buzo Canguro L",
        categoria="Buzos",
        talle="L",
        precio_compra=Decimal("10000.00"),
        precio_venta=Decimal("20000.00"),
        stock_inicial=2,
        admin_id=admin_id,
    )

    servicio_caja.abrir_caja(actor_id=vendedor_id)

    venta_ticket = servicio_ventas.realizar_venta(
        items=[("BUZ-01", 1)],
        pagos=[(MedioPago.EFECTIVO, Decimal("20000.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
    )
    cantidad_emitidos_antes = len(doble_emision.comprobantes_emitidos)

    # Cambio mano a mano por otro talle del mismo valor ($20.000 -> diferencia $0.00)
    resultado = servicio_ventas.realizar_cambio(
        venta_origen_id=venta_ticket.id,
        codigo_prenda_devuelta="BUZ-01",
        items_nuevos=[("BUZ-02", 1)],
        pagos=[],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
    )

    assert resultado.nota_credito is None
    assert len(doble_emision.comprobantes_emitidos) == cantidad_emitidos_antes
    assert resultado.saldo_a_favor_aplicado == Decimal("20000.00")
    assert resultado.diferencia_abonada == Decimal("0.00")
    assert servicio_stock.obtener_stock_actual("BUZ-01", actor_id=vendedor_id) == 2
    assert servicio_stock.obtener_stock_actual("BUZ-02", actor_id=vendedor_id) == 1


def test_realizar_cambio_prenda_anterior_al_sistema_sin_comprobante(
    entorno_cambios_anulaciones: tuple[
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
    """CU 6.2 Extension 2c: prenda anterior al sistema, sin comprobante ni venta registrada.
    Solo suma el stock de la prenda devuelta, no emite Nota de Credito B, y permite usar el precio
    actual del catalogo o un valor consultado en el historial analogico.
    """
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        _,
        _,
        doble_emision,
        admin_id,
        vendedor_id,
    ) = entorno_cambios_anulaciones

    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="JEAN-ANT-38",
        nombre="Jean Clasico 38",
        categoria="Jeans",
        talle="38",
        precio_compra=Decimal("12000.00"),
        precio_venta=Decimal("22000.00"),
        stock_inicial=0,
        admin_id=admin_id,
    )
    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="JEAN-NUE-40",
        nombre="Jean Clasico 40",
        categoria="Jeans",
        talle="40",
        precio_compra=Decimal("12000.00"),
        precio_venta=Decimal("25000.00"),
        stock_inicial=3,
        admin_id=admin_id,
    )

    servicio_caja.abrir_caja(actor_id=vendedor_id)
    emitidos_antes = len(doble_emision.comprobantes_emitidos)

    # Caso 1: prenda anterior al sistema tomando el precio actual del catalogo ($22.000)
    cambio_1 = servicio_ventas.realizar_cambio(
        codigo_prenda_devuelta="JEAN-ANT-38",
        es_anterior_al_sistema=True,
        items_nuevos=[("JEAN-NUE-40", 1)],
        pagos=[(MedioPago.QR, Decimal("3000.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
    )
    assert cambio_1.venta_origen_id is None
    assert cambio_1.nota_credito is None
    assert cambio_1.prenda_devuelta.es_anterior_al_sistema is True
    assert cambio_1.saldo_a_favor_aplicado == Decimal("22000.00")
    assert cambio_1.diferencia_abonada == Decimal("3000.00")
    assert servicio_stock.obtener_stock_actual("JEAN-ANT-38", actor_id=vendedor_id) == 1
    assert servicio_stock.obtener_stock_actual("JEAN-NUE-40", actor_id=vendedor_id) == 2
    assert len(doble_emision.comprobantes_emitidos) == emitidos_antes

    # Caso 2: prenda anterior al sistema indicando un precio del historial analogico ($20.000)
    cambio_2 = servicio_ventas.realizar_cambio(
        codigo_prenda_devuelta="JEAN-ANT-38",
        es_anterior_al_sistema=True,
        saldo_a_favor_manual=Decimal("20000.00"),
        items_nuevos=[("JEAN-NUE-40", 1)],
        pagos=[(MedioPago.TRANSFERENCIA, Decimal("5000.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
    )
    assert cambio_2.saldo_a_favor_aplicado == Decimal("20000.00")
    assert cambio_2.diferencia_abonada == Decimal("5000.00")
    assert servicio_stock.obtener_stock_actual("JEAN-ANT-38", actor_id=vendedor_id) == 2
    assert servicio_stock.obtener_stock_actual("JEAN-NUE-40", actor_id=vendedor_id) == 1


def test_realizar_cambio_rechazos_extensiones_2a_6a_7a_segundo_cambio_y_producto_desactivado(
    entorno_cambios_anulaciones: tuple[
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
    """Verifica las extensiones de validacion en Realizar un cambio:
    - 2a: venta origen no encontrada (ErrorVentaNoEncontrada).
    - 6a: prenda nueva sin stock (ErrorStockInsuficienteVenta).
    - 7a: prenda nueva mas barata que el saldo a favor (ErrorCambioMenorAlSaldo).
    - Segundo cambio de la misma prenda bloqueado (ErrorPrendaYaDevuelta), y desglose cuando cantidad > 1.
    - Devolucion permitida aunque el producto devuelto haya sido desactivado en el catalogo.
    """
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
    ) = entorno_cambios_anulaciones

    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="CHOM-CARO",
        nombre="Chomba Pique Cara",
        categoria="Chombas",
        talle="M",
        precio_compra=Decimal("10000.00"),
        precio_venta=Decimal("20000.00"),
        stock_inicial=5,
        admin_id=admin_id,
    )
    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="MED-BARATA",
        nombre="Par de Medias",
        categoria="Accesorios",
        talle="U",
        precio_compra=Decimal("2000.00"),
        precio_venta=Decimal("5000.00"),
        stock_inicial=5,
        admin_id=admin_id,
    )
    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="SIN-STOCK-01",
        nombre="Sweater Agotado",
        categoria="Sweaters",
        talle="L",
        precio_compra=Decimal("15000.00"),
        precio_venta=Decimal("30000.00"),
        stock_inicial=0,
        admin_id=admin_id,
    )

    servicio_caja.abrir_caja(actor_id=vendedor_id)

    # Extension 2a: buscar venta inexistente por id o por comprobante
    with pytest.raises(ErrorVentaNoEncontrada):
        servicio_ventas.obtener_venta(uuid4(), actor_id=vendedor_id)

    with pytest.raises(ErrorVentaNoEncontrada):
        servicio_ventas.buscar_venta_por_comprobante(99999, actor_id=vendedor_id)

    # Venta con 2 unidades de "CHOM-CARO" ($20.000 c/u)
    venta = servicio_ventas.realizar_venta(
        items=[("CHOM-CARO", 2)],
        pagos=[(MedioPago.EFECTIVO, Decimal("40000.00"))],
        actor_id=vendedor_id,
    )

    # Extension 6a: prenda nueva sin stock se bloquea igual que en la venta
    with pytest.raises(ErrorStockInsuficienteVenta) as exc_stock:
        servicio_ventas.realizar_cambio(
            venta_origen_id=venta.id,
            codigo_prenda_devuelta="CHOM-CARO",
            items_nuevos=[("SIN-STOCK-01", 1)],
            pagos=[(MedioPago.EFECTIVO, Decimal("10000.00"))],
            actor_id=vendedor_id,
        )
    assert exc_stock.value.ofrece_ajuste_stock is False

    # Extension 7a: cambiar por una prenda mas barata ($5.000 < $20.000 de saldo) se rechaza
    with pytest.raises(ErrorCambioMenorAlSaldo) as exc_saldo:
        servicio_ventas.realizar_cambio(
            venta_origen_id=venta.id,
            codigo_prenda_devuelta="CHOM-CARO",
            items_nuevos=[("MED-BARATA", 1)],
            pagos=[],
            actor_id=vendedor_id,
        )
    assert exc_saldo.value.saldo_a_favor == Decimal("20000.00")
    assert exc_saldo.value.total_nuevo == Decimal("5000.00")
    assert exc_saldo.value.faltante == Decimal("15000.00")

    # Desactivar "CHOM-CARO" en el catalogo: el Vendedor igual puede recibirla en devolucion
    servicio_catalogo.desactivar_producto("CHOM-CARO", actor_id=admin_id)
    assert servicio_stock.obtener_stock_actual("CHOM-CARO", actor_id=vendedor_id) == 0

    # Primer cambio: devuelve la 1ra unidad de "CHOM-CARO" llevando 4 pares de medias ($20.000)
    servicio_ventas.realizar_cambio(
        venta_origen_id=venta.id,
        codigo_prenda_devuelta="CHOM-CARO",
        items_nuevos=[("MED-BARATA", 4)],
        pagos=[],
        actor_id=vendedor_id,
    )
    assert servicio_stock.obtener_stock_actual("CHOM-CARO", actor_id=vendedor_id) == 1

    # Segundo cambio: como la venta original tenia 2 unidades de "CHOM-CARO", queda 1 unidad disponible
    servicio_stock.ajustar_stock(
        "MED-BARATA", 10, "Reposicion medias", actor_id=admin_id
    )
    servicio_ventas.realizar_cambio(
        venta_origen_id=venta.id,
        codigo_prenda_devuelta="CHOM-CARO",
        items_nuevos=[("MED-BARATA", 4)],
        pagos=[],
        actor_id=vendedor_id,
    )
    assert servicio_stock.obtener_stock_actual("CHOM-CARO", actor_id=vendedor_id) == 2

    # Tercer intento sobre la misma venta: ambas unidades ya fueron devueltas -> ErrorPrendaYaDevuelta
    with pytest.raises(ErrorPrendaYaDevuelta):
        servicio_ventas.realizar_cambio(
            venta_origen_id=venta.id,
            codigo_prenda_devuelta="CHOM-CARO",
            items_nuevos=[("MED-BARATA", 4)],
            pagos=[],
            actor_id=vendedor_id,
        )


def test_realizar_cambio_atomicidad_fiscal_falla_nc_y_falla_nueva_factura(
    entorno_cambios_anulaciones: tuple[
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
    """CU 6.2 Extensiones 10a y 11a y regla de atomicidad fiscal:
    - 10a: si ARCA falla al emitir la Nota de Credito B, lanza ErrorEmisionNotaCreditoARCA (solo permite reintentar)
      y aun se permite cancelar si no se emitio nada.
    - 11a: si la Nota de Credito B se emite con exito pero luego falla la nueva Factura B:
      - No se permite cancelar el cambio (ErrorCancelacionCambioConNotaCreditoEmitida).
      - Al reintentar o elegir Ticket no fiscal, no se vuelve a emitir otra Nota de Credito B en ARCA.
    """
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        _,
        _,
        doble_emision,
        admin_id,
        vendedor_id,
    ) = entorno_cambios_anulaciones

    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="CAMI-01",
        nombre="Camisa Lino M",
        categoria="Camisas",
        talle="M",
        precio_compra=Decimal("10000.00"),
        precio_venta=Decimal("20000.00"),
        stock_inicial=3,
        admin_id=admin_id,
    )
    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="CAMI-02",
        nombre="Camisa Lino L",
        categoria="Camisas",
        talle="L",
        precio_compra=Decimal("12000.00"),
        precio_venta=Decimal("25000.00"),
        stock_inicial=3,
        admin_id=admin_id,
    )

    servicio_caja.abrir_caja(actor_id=vendedor_id)

    venta_original = servicio_ventas.realizar_venta(
        items=[("CAMI-01", 1)],
        pagos=[(MedioPago.DEBITO, Decimal("20000.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
    )

    cambio = servicio_ventas.iniciar_cambio(
        actor_id=vendedor_id,
        venta_origen_id=venta_original.id,
        codigo_prenda_devuelta="CAMI-01",
    )
    servicio_ventas.agregar_producto_a_cambio(
        cambio.id, "CAMI-02", 1, actor_id=vendedor_id
    )
    servicio_ventas.seleccionar_comprobante_cambio(
        cambio.id, TipoComprobanteVenta.FACTURA_B, actor_id=vendedor_id
    )
    servicio_ventas.registrar_pago_en_cambio(
        cambio.id, MedioPago.EFECTIVO, Decimal("5000.00"), actor_id=vendedor_id
    )

    # Extension 10a: ARCA falla al intentar emitir la Nota de Credito B
    doble_emision.fallar_emision = True
    with pytest.raises(ErrorEmisionNotaCreditoARCA) as exc_nc:
        servicio_ventas.confirmar_cambio(cambio.id, actor_id=vendedor_id)
    assert exc_nc.value.puede_reintentar is True
    assert exc_nc.value.puede_emitir_ticket_no_fiscal is False

    estado_tras_falla_nc = servicio_ventas.obtener_cambio_en_curso(
        cambio.id, actor_id=vendedor_id
    )
    assert estado_tras_falla_nc.nota_credito_emitida is False

    # Extension 11a: ahora hacemos que la Nota de Credito B tenga exito, pero falle la nueva Factura B
    doble_emision.fallar_emision = False
    emitir_factura_original = doble_emision.emitir_factura_b

    def _fallar_solo_factura_b(**kwargs):  # type: ignore[no-untyped-def]
        doble_emision.fallar_emision = True
        try:
            return emitir_factura_original(**kwargs)
        finally:
            doble_emision.fallar_emision = False

    doble_emision.emitir_factura_b = _fallar_solo_factura_b  # type: ignore[method-assign]
    try:
        with pytest.raises(ErrorEmisionFacturaARCA) as exc_fac:
            servicio_ventas.confirmar_cambio(cambio.id, actor_id=vendedor_id)
        assert exc_fac.value.puede_reintentar is True
        assert exc_fac.value.puede_emitir_ticket_no_fiscal is True
    finally:
        doble_emision.emitir_factura_b = emitir_factura_original  # type: ignore[method-assign]

    # La Nota de Credito B ya fue emitida y guardada en el cambio en curso
    estado_con_nc = servicio_ventas.obtener_cambio_en_curso(
        cambio.id, actor_id=vendedor_id
    )
    assert estado_con_nc.nota_credito_emitida is True
    ncs_emitidas = [
        c
        for c in doble_emision.comprobantes_emitidos
        if c.tipo_comprobante == TipoComprobanteFiscal.NOTA_CREDITO_B
    ]
    assert len(ncs_emitidas) == 1

    # No se permite cancelar el cambio ni cambiar la prenda devuelta porque la NC ya fue autorizada
    with pytest.raises(ErrorCancelacionCambioConNotaCreditoEmitida):
        servicio_ventas.cancelar_cambio(cambio.id, actor_id=vendedor_id)

    with pytest.raises(ErrorCancelacionCambioConNotaCreditoEmitida):
        servicio_ventas.seleccionar_prenda_devuelta_en_cambio(
            cambio.id, "CAMI-01", actor_id=vendedor_id
        )

    # El Vendedor decide continuar emitiendo Ticket no fiscal para la nueva venta (Extension 11a)
    resultado_final = servicio_ventas.confirmar_cambio(
        cambio.id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
        actor_id=vendedor_id,
    )
    # No se emitio una segunda Nota de Credito B: se reutilizo la ya autorizada
    ncs_emitidas_final = [
        c
        for c in doble_emision.comprobantes_emitidos
        if c.tipo_comprobante == TipoComprobanteFiscal.NOTA_CREDITO_B
    ]
    assert len(ncs_emitidas_final) == 1
    assert resultado_final.nota_credito is not None
    assert resultado_final.nota_credito.cae == ncs_emitidas_final[0].cae
    assert (
        resultado_final.venta_nueva.comprobante.tipo_comprobante
        == TipoComprobanteVenta.TICKET_NO_FISCAL
    )


# =============================================================================
# CU 6.10 — Anular una venta
# =============================================================================


def test_anular_venta_escenario_principal_permisos_arca_y_jornada_cerrada(
    entorno_cambios_anulaciones: tuple[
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
    """CU 6.10 Escenario principal y extensiones:
    - Solo el Administrador puede anular, con caja abierta.
    - Si la venta fue facturada, emite Nota de Credito B; si ARCA falla (Ext 5a), la venta no se anula.
    - Repone el stock, marca la venta como anulada y registra el negativo en la jornada actual
      aunque la venta sea de una jornada cerrada anterior.
    - En efectivo no se devuelve dinero fisico; en medios electronicos resta del arqueo actual.
    """
    (
        servicio_ventas,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        _,
        _,
        doble_emision,
        admin_id,
        vendedor_id,
    ) = entorno_cambios_anulaciones

    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="VEST-01",
        nombre="Vestido Fiesta S",
        categoria="Vestidos",
        talle="S",
        precio_compra=Decimal("20000.00"),
        precio_venta=Decimal("40000.00"),
        stock_inicial=4,
        admin_id=admin_id,
    )
    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="BLUS-01",
        nombre="Blusa Seda M",
        categoria="Blusas",
        talle="M",
        precio_compra=Decimal("10000.00"),
        precio_venta=Decimal("20000.00"),
        stock_inicial=4,
        admin_id=admin_id,
    )

    # Jornada 1: se realizan dos ventas (una con Factura B en debito y otra con Ticket en efectivo) y se cierra la caja
    jornada_1 = servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("5000.00"),
    )
    venta_facturada_j1 = servicio_ventas.realizar_venta(
        items=[("VEST-01", 1)],
        pagos=[(MedioPago.DEBITO, Decimal("40000.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
    )
    venta_efectivo_j1 = servicio_ventas.realizar_venta(
        items=[("BLUS-01", 1)],
        pagos=[(MedioPago.EFECTIVO, Decimal("20000.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
    )
    assert servicio_stock.obtener_stock_actual("VEST-01", actor_id=vendedor_id) == 3
    assert servicio_stock.obtener_stock_actual("BLUS-01", actor_id=vendedor_id) == 3

    servicio_caja.cerrar_caja(
        {
            MedioPago.EFECTIVO: Decimal("25000.00"),
            MedioPago.DEBITO: Decimal("40000.00"),
        },
        actor_id=vendedor_id,
    )

    # Precondicion: con la caja cerrada no se puede anular ni siquiera como Administrador
    with pytest.raises(ErrorCajaCerrada):
        servicio_ventas.anular_venta(venta_facturada_j1.id, actor_id=admin_id)

    # Jornada 2: se abre una nueva jornada de caja
    jornada_2 = servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("10000.00"),
    )
    # Se realiza una venta en debito en la Jornada 2 por $60.000
    servicio_ventas.realizar_venta(
        items=[("VEST-01", 1), ("BLUS-01", 1)],
        pagos=[(MedioPago.DEBITO, Decimal("60000.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
    )

    # Restriccion de rol: el Vendedor no tiene permiso para anular ventas
    with pytest.raises(ErrorPermisoDenegado):
        servicio_ventas.anular_venta(venta_facturada_j1.id, actor_id=vendedor_id)

    # Extension 2a: venta inexistente
    with pytest.raises(ErrorVentaNoEncontrada):
        servicio_ventas.anular_venta(uuid4(), actor_id=admin_id)

    # Extension 5a: si ARCA falla al emitir la Nota de Credito B, la venta no se anula y el stock no cambia
    doble_emision.fallar_emision = True
    with pytest.raises(ErrorEmisionNotaCreditoARCA) as exc_arca:
        servicio_ventas.anular_venta(venta_facturada_j1.id, actor_id=admin_id)
    assert exc_arca.value.puede_reintentar is True
    assert exc_arca.value.puede_emitir_ticket_no_fiscal is False
    assert (
        servicio_ventas.obtener_venta(venta_facturada_j1.id, actor_id=admin_id).estado
        == "completada"
    )
    assert servicio_stock.obtener_stock_actual("VEST-01", actor_id=admin_id) == 2

    # Se reintenta con ARCA operativo: se emite Nota de Credito B, repone stock y asocia a Jornada 2
    doble_emision.fallar_emision = False
    anulacion_1 = servicio_ventas.anular_venta(
        venta_facturada_j1.id,
        actor_id=admin_id,
    )
    assert anulacion_1.venta.estado == "anulada"
    assert anulacion_1.venta.anulada_por_id == admin_id
    assert anulacion_1.venta.anulada_en is not None
    assert anulacion_1.jornada_anulacion_id == jornada_2.id
    assert anulacion_1.venta.jornada_id == jornada_1.id
    assert anulacion_1.nota_credito is not None
    assert anulacion_1.nota_credito.importe_total == Decimal("40000.00")
    assert anulacion_1.nota_credito.cae is not None
    assert anulacion_1.items_stock_repuesto == (("VEST-01", 1),)
    assert servicio_stock.obtener_stock_actual("VEST-01", actor_id=admin_id) == 3

    # Extension 3a: intentar anular una venta ya anulada se rechaza
    with pytest.raises(ErrorVentaYaAnulada):
        servicio_ventas.anular_venta(venta_facturada_j1.id, actor_id=admin_id)

    # Anular la venta en efectivo de la Jornada 1: no emite NC y no resta billetes de efectivo en la Jornada 2
    anulacion_2 = servicio_ventas.anular_venta(
        venta_efectivo_j1.id,
        actor_id=admin_id,
    )
    assert anulacion_2.nota_credito is None
    assert anulacion_2.jornada_anulacion_id == jornada_2.id
    assert servicio_stock.obtener_stock_actual("BLUS-01", actor_id=admin_id) == 3

    # Verificar el impacto en la Jornada 2:
    # - Debito: $60.000 vendidos en J2 - $40.000 anulados de J1 = $20.000
    # - Efectivo: $10.000 de monto inicial (la anulacion en efectivo no devuelve billetes)
    esperado_j2 = servicio_caja.calcular_esperado_arqueo(actor_id=admin_id)
    assert esperado_j2[MedioPago.DEBITO] == Decimal("20000.00")
    assert esperado_j2[MedioPago.EFECTIVO] == Decimal("10000.00")


def test_anular_venta_que_tuvo_un_cambio_previo_repone_solo_items_no_devueltos(
    entorno_cambios_anulaciones: tuple[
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
    """Verifica que al anular una venta que ya tuvo un cambio parcial:
    - Solo se repone el stock de los items que no fueron devueltos en el cambio.
    - Si la venta fue facturada, la Nota de Credito B de anulacion se emite por el remanente no acreditado.
    """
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
    ) = entorno_cambios_anulaciones

    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="PRENDA-A",
        nombre="Prenda A",
        categoria="Varios",
        talle="M",
        precio_compra=Decimal("5000.00"),
        precio_venta=Decimal("10000.00"),
        stock_inicial=5,
        admin_id=admin_id,
    )
    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="PRENDA-B",
        nombre="Prenda B",
        categoria="Varios",
        talle="L",
        precio_compra=Decimal("7000.00"),
        precio_venta=Decimal("15000.00"),
        stock_inicial=5,
        admin_id=admin_id,
    )
    _cargar_producto_con_stock(
        servicio_catalogo,
        servicio_stock,
        codigo="PRENDA-C",
        nombre="Prenda C",
        categoria="Varios",
        talle="L",
        precio_compra=Decimal("8000.00"),
        precio_venta=Decimal("12000.00"),
        stock_inicial=5,
        admin_id=admin_id,
    )

    servicio_caja.abrir_caja(actor_id=vendedor_id)

    # Venta original con PRENDA-A ($10.000) y PRENDA-B ($15.000) -> Total Factura B = $25.000
    venta = servicio_ventas.realizar_venta(
        items=[("PRENDA-A", 1), ("PRENDA-B", 1)],
        pagos=[(MedioPago.QR, Decimal("25000.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
    )
    assert servicio_stock.obtener_stock_actual("PRENDA-A", actor_id=vendedor_id) == 4
    assert servicio_stock.obtener_stock_actual("PRENDA-B", actor_id=vendedor_id) == 4

    # Se realiza un cambio devolviendo PRENDA-A ($10.000 -> emite NC de $10.000 y repone PRENDA-A a 5)
    cambio = servicio_ventas.realizar_cambio(
        venta_origen_id=venta.id,
        codigo_prenda_devuelta="PRENDA-A",
        items_nuevos=[("PRENDA-C", 1)],
        pagos=[(MedioPago.QR, Decimal("2000.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
    )
    assert cambio.nota_credito is not None
    assert cambio.nota_credito.importe_total == Decimal("10000.00")
    assert servicio_stock.obtener_stock_actual("PRENDA-A", actor_id=vendedor_id) == 5
    assert servicio_stock.obtener_stock_actual("PRENDA-B", actor_id=vendedor_id) == 4

    # Luego el Administrador anula la venta original:
    # - Solo debe reponer PRENDA-B (1 unidad), dejando PRENDA-A en 5 (sin duplicar su reingreso).
    # - La Nota de Credito B de anulacion se emite por el remanente ($25.000 - $10.000 = $15.000).
    anulacion = servicio_ventas.anular_venta(venta.id, actor_id=admin_id)
    assert anulacion.items_stock_repuesto == (("PRENDA-B", 1),)
    assert servicio_stock.obtener_stock_actual("PRENDA-A", actor_id=admin_id) == 5
    assert servicio_stock.obtener_stock_actual("PRENDA-B", actor_id=admin_id) == 5
    assert anulacion.nota_credito is not None
    assert anulacion.nota_credito.importe_total == Decimal("15000.00")
