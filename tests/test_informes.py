"""Pruebas de integracion para Informes de ventas (CU 6.12 Consultar informes de ventas)."""

from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, text

from acceso_datos import (
    Comprobante,
    JornadaCaja,
    ProveedorBaseDatosLocal,
    ServicioPersistencia,
    Venta,
    ejecutar_migraciones,
    revertir_migraciones,
)
from configuracion import ModoBaseDatos, ZONA_HORARIA
from importacion import AnalizadorArchivosColeccion
from logica.caja import MedioPago, ServicioCaja
from logica.catalogo import ServicioCatalogo
from logica.informes import (
    ConsultaInformes,
    ErrorDatosInformeInvalidos,
    ErrorJornadaInformeNoEncontrada,
    MedioPagoInforme,
    ServicioInformes,
    TipoMovimientoInforme,
    TipoPeriodoInforme,
)
from logica.stock import ServicioStock
from logica.usuarios import (
    ErrorAutenticacion,
    ErrorPermisoDenegado,
    ErrorUsuarioNoEncontrado,
    RolUsuario,
    ServicioUsuarios,
)
from logica.ventas import (
    DobleEmisionComprobantes,
    DobleImpresion,
    ItemVentaEntrada,
    ServicioVentas,
    TipoComprobanteVenta,
)


@pytest.fixture(scope="module")
def url_postgresql_informes() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de Informes."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_inf_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55440",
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
            cfg_pg.write("port = 55440\n")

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

        url_admin = (
            f"postgresql+psycopg://postgres@/postgres?host={dir_socket}&port=55440"
        )
        motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
        with motor_admin.connect() as conn:
            conn.execute(text("CREATE DATABASE indumentaria_informes_test"))
        motor_admin.dispose()

        url_prueba = (
            f"postgresql+psycopg://postgres@/indumentaria_informes_test?host={dir_socket}&port=55440"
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
def entorno_informes(
    url_postgresql_informes: str,
) -> Iterator[
    tuple[
        ServicioInformes,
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
    """Prepara la base migrada con Informes, Ventas, Catalogo, Stock, Caja y Usuarios."""
    ejecutar_migraciones(url_postgresql_informes, "head")
    bd_local = ProveedorBaseDatosLocal(url_postgresql_informes)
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
    doble_arca = DobleEmisionComprobantes()
    servicio_ventas = ServicioVentas(
        persistencia=persistencia,
        gestion_usuarios=servicio_usuarios,
        gestion_catalogo=servicio_catalogo,
        gestion_stock=servicio_stock,
        gestion_caja=servicio_caja,
        impresion=doble_impresion,
        emision_comprobantes=doble_arca,
    )

    servicio_informes = ServicioInformes(
        persistencia=persistencia,
        gestion_usuarios=servicio_usuarios,
    )

    admin = servicio_usuarios.crear_usuario(
        identificador="admin_inf",
        nombre="Admin Informes",
        clave="ClaveSegura123!",
        rol=RolUsuario.ADMINISTRADOR,
    )
    vendedor = servicio_usuarios.crear_usuario(
        identificador="vendedor_inf",
        nombre="Vendedor Informes",
        clave="ClaveVendedor123!",
        rol=RolUsuario.VENDEDOR,
        actor_id=admin.id,
    )

    productos = [
        (
            "REM-001-S",
            "Remera Basica",
            "Remeras",
            "S",
            Decimal("5000.00"),
            Decimal("10000.00"),
        ),
        (
            "BUZ-002-M",
            "Buzo Canguro",
            "Buzos",
            "M",
            Decimal("12000.00"),
            Decimal("25000.00"),
        ),
        (
            "CAM-003-L",
            "Campera Abrigo",
            "Camperas",
            "L",
            Decimal("20000.00"),
            Decimal("40000.00"),
        ),
    ]
    for codigo, nombre, categoria, talle, precio_c, precio_v in productos:
        servicio_catalogo.crear_producto(
            codigo=codigo,
            nombre=nombre,
            categoria=categoria,
            talle=talle,
            precio_compra=precio_c,
            precio_venta=precio_v,
            actor_id=admin.id,
        )
        servicio_stock.ajustar_stock(
            codigo_producto=codigo,
            cantidad_nueva=20,
            motivo="Stock inicial de prueba",
            actor_id=admin.id,
            es_carga_inicial=True,
        )

    try:
        yield (
            servicio_informes,
            servicio_ventas,
            servicio_catalogo,
            servicio_stock,
            servicio_caja,
            servicio_usuarios,
            persistencia,
            doble_impresion,
            doble_arca,
            admin.id,
            vendedor.id,
        )
    finally:
        bd_local.cerrar()
        revertir_migraciones(url_postgresql_informes, "base")


def _fijar_fechas_venta(
    persistencia: ServicioPersistencia,
    venta_id: UUID,
    *,
    fecha_hora: datetime | None = None,
    anulada_en: datetime | None = None,
    fecha_nc: datetime | None = None,
) -> None:
    """Auxiliar de prueba para ubicar movimientos en semanas o meses especificos."""

    def _op(sesion) -> None:
        venta = sesion.get(Venta, venta_id)
        assert venta is not None
        if fecha_hora is not None:
            venta.fecha_hora = fecha_hora
            for comp in venta.comprobantes:
                if comp.tipo_comprobante in ("factura_b", "ticket_no_fiscal"):
                    comp.emitido_en = fecha_hora
        if anulada_en is not None:
            venta.anulada_en = anulada_en
        if fecha_nc is not None:
            for comp in venta.comprobantes:
                if comp.tipo_comprobante == "nota_credito_b":
                    comp.emitido_en = fecha_nc

    persistencia.ejecutar_escritura(_op)


# =============================================================================
# 1. Protocolo, permisos y precondiciones
# =============================================================================


def test_servicio_informes_implementa_protocolo_y_restringe_a_administrador(
    entorno_informes,
) -> None:
    """Verifica que ServicioInformes implemente ConsultaInformes y rechace a Vendedor o usuarios invalidos."""
    (
        servicio_informes,
        _ventas,
        _catalogo,
        _stock,
        servicio_caja,
        servicio_usuarios,
        _persistencia,
        _impresion,
        _arca,
        admin_id,
        vendedor_id,
    ) = entorno_informes

    assert isinstance(servicio_informes, ConsultaInformes)

    jornada = servicio_caja.abrir_caja(
        actor_id=vendedor_id, monto_inicial_efectivo=Decimal("10000.00")
    )

    # El Vendedor no tiene Permiso.CONSULTAR_INFORMES
    with pytest.raises(ErrorPermisoDenegado):
        servicio_informes.consultar_informe_jornada(
            jornada.id, actor_id=vendedor_id
        )

    with pytest.raises(ErrorPermisoDenegado):
        servicio_informes.consultar_informe_semanal(
            date(2026, 10, 21), actor_id=vendedor_id
        )

    with pytest.raises(ErrorPermisoDenegado):
        servicio_informes.consultar_informe_mensual(
            2026, 10, actor_id=vendedor_id
        )

    with pytest.raises(ErrorPermisoDenegado):
        servicio_informes.consultar_informe(
            TipoPeriodoInforme.JORNADA,
            jornada_id=jornada.id,
            actor_id=vendedor_id,
        )

    # Usuario inexistente
    with pytest.raises(ErrorAutenticacion):
        servicio_informes.consultar_informe_jornada(
            jornada.id, actor_id=uuid4()
        )

    # Segundo administrador luego desactivado
    admin_2 = servicio_usuarios.crear_usuario(
        identificador="admin_2_inf",
        nombre="Segundo Admin",
        clave="ClaveAdmin2!",
        rol=RolUsuario.ADMINISTRADOR,
        actor_id=admin_id,
    )
    servicio_usuarios.desactivar_usuario(admin_2.id, actor_id=admin_id)

    with pytest.raises((ErrorPermisoDenegado, ErrorAutenticacion)):
        servicio_informes.consultar_informe_jornada(
            jornada.id, actor_id=admin_2.id
        )


# =============================================================================
# 2. Informe por jornada de caja (escenario principal, Ext 3a y Ext 3b)
# =============================================================================


def test_informe_jornada_sin_movimientos_y_parcial_abierta(
    entorno_informes,
) -> None:
    """Verifica Extension 3a (sin movimientos) y Extension 3b (jornada aun abierta -> es_parcial) en jornada."""
    (
        servicio_informes,
        _ventas,
        _catalogo,
        _stock,
        servicio_caja,
        _usuarios,
        _persistencia,
        _impresion,
        _arca,
        admin_id,
        vendedor_id,
    ) = entorno_informes

    # Jornada inexistente
    with pytest.raises(ErrorJornadaInformeNoEncontrada):
        servicio_informes.consultar_informe_jornada(uuid4(), actor_id=admin_id)

    jornada = servicio_caja.abrir_caja(
        actor_id=vendedor_id, monto_inicial_efectivo=Decimal("5000.00")
    )

    # Jornada abierta y sin movimientos (Extensiones 3a y 3b)
    informe_abierta = servicio_informes.consultar_informe_jornada(
        jornada.id, actor_id=admin_id
    )
    assert informe_abierta.tipo_periodo == TipoPeriodoInforme.JORNADA
    assert informe_abierta.jornada_id == jornada.id
    assert informe_abierta.sin_movimientos is True
    assert informe_abierta.es_parcial is True
    assert informe_abierta.jornada_abierta is True
    assert informe_abierta.movimientos == ()
    assert informe_abierta.total_general == Decimal("0.00")
    assert informe_abierta.total_saldo_a_favor_aplicado == Decimal("0.00")
    assert informe_abierta.total_notas_credito == Decimal("0.00")
    assert informe_abierta.totales_por_medio_dict[MedioPagoInforme.EFECTIVO] == Decimal(
        "0.00"
    )

    # Cerrar la jornada sin movimientos: deja de ser parcial pero sigue sin movimientos
    servicio_caja.cerrar_caja(
        {MedioPago.EFECTIVO: Decimal("5000.00")},
        actor_id=vendedor_id,
    )
    informe_cerrada = servicio_informes.consultar_informe(
        "jornada", jornada_id=jornada.id, actor_id=admin_id
    )
    assert informe_cerrada.sin_movimientos is True
    assert informe_cerrada.es_parcial is False
    assert informe_cerrada.jornada_abierta is False
    assert informe_cerrada.total_general == Decimal("0.00")


def test_informe_jornada_con_ventas_cambios_notas_credito_y_anulaciones(
    entorno_informes,
) -> None:
    """Verifica que el informe por jornada muestre ventas, cambios, notas de credito y anulaciones con sus totales exactos."""
    (
        servicio_informes,
        servicio_ventas,
        _catalogo,
        _stock,
        servicio_caja,
        _usuarios,
        _persistencia,
        _impresion,
        _arca,
        admin_id,
        vendedor_id,
    ) = entorno_informes

    # --- JORNADA 1 ---
    jornada_1 = servicio_caja.abrir_caja(
        actor_id=vendedor_id, monto_inicial_efectivo=Decimal("10000.00")
    )

    # Venta 1 (Jornada 1): 1 REM-001-S ($10000) con Factura B en efectivo
    # (Sera cambiada en Jornada 2)
    venta_1 = servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="REM-001-S", cantidad=1)],
        pagos=[(MedioPago.EFECTIVO, Decimal("10000.00"))],
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        actor_id=vendedor_id,
    )

    # Venta 2 (Jornada 1): 1 BUZ-002-M ($25000) con Factura B pagada en efectivo ($15000) + QR ($10000)
    # (Sera anulada en Jornada 2)
    venta_2 = servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="BUZ-002-M", cantidad=1)],
        pagos=[
            (MedioPago.EFECTIVO, Decimal("15000.00")),
            (MedioPago.QR, Decimal("10000.00")),
        ],
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        actor_id=vendedor_id,
    )

    servicio_caja.cerrar_caja(
        {
            MedioPago.EFECTIVO: Decimal("35000.00"),
            MedioPago.QR: Decimal("10000.00"),
        },
        actor_id=vendedor_id,
    )

    # Verificar informe de Jornada 1 cerrada
    inf_j1 = servicio_informes.consultar_informe_jornada(
        jornada_1.id, actor_id=admin_id
    )
    assert inf_j1.es_parcial is False
    assert inf_j1.sin_movimientos is False
    assert len(inf_j1.movimientos) == 2
    assert [m.tipo for m in inf_j1.movimientos] == [
        TipoMovimientoInforme.VENTA,
        TipoMovimientoInforme.VENTA,
    ]
    assert inf_j1.totales_por_medio_dict[MedioPagoInforme.EFECTIVO] == Decimal(
        "25000.00"
    )
    assert inf_j1.totales_por_medio_dict[MedioPagoInforme.QR] == Decimal("10000.00")
    assert inf_j1.total_general == Decimal("35000.00")

    # --- JORNADA 2 ---
    jornada_2 = servicio_caja.abrir_caja(
        actor_id=vendedor_id, monto_inicial_efectivo=Decimal("10000.00")
    )

    # 1) Venta 3 en Jornada 2: 1 CAM-003-L ($40000) con ticket no fiscal en transferencia
    venta_3 = servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="CAM-003-L", cantidad=1)],
        pagos=[(MedioPago.TRANSFERENCIA, Decimal("40000.00"))],
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
        actor_id=vendedor_id,
    )

    # 2) Cambio en Jornada 2 sobre Venta 1 (facturada):
    # Devuelve REM-001-S (saldo a favor $10000, emite NC B por $10000) y lleva BUZ-002-M ($25000).
    # Diferencia a pagar: $15000 en debito, emite Factura B por $25000.
    cambio = servicio_ventas.realizar_cambio(
        venta_origen_id=venta_1.id,
        codigo_prenda_devuelta="REM-001-S",
        items_nuevos=[ItemVentaEntrada(codigo_producto="BUZ-002-M", cantidad=1)],
        pagos=[(MedioPago.DEBITO, Decimal("15000.00"))],
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        actor_id=vendedor_id,
    )
    assert cambio.nota_credito is not None

    # 3) Anulacion en Jornada 2 de Venta 2 (originada en Jornada 1, $15000 efectivo + $10000 QR, facturada $25000):
    # Emite NC B por $25000 y refleja negativo en Jornada 2 (-$15000 efectivo y -$10000 QR).
    anulacion = servicio_ventas.anular_venta(venta_2.id, actor_id=admin_id)
    assert anulacion.nota_credito is not None

    # Consultar informe de Jornada 2 mientras sigue abierta (es_parcial=True)
    inf_j2 = servicio_informes.consultar_informe_jornada(
        jornada_2.id, actor_id=admin_id
    )
    assert inf_j2.es_parcial is True
    assert inf_j2.sin_movimientos is False

    # Movimientos en Jornada 2:
    # - VENTA (venta_3: $40000 transferencia)
    # - NOTA_CREDITO (del cambio sobre venta_1: $10000)
    # - CAMBIO (cambio.venta_nueva: total $25000, saldo_a_favor $10000, diferencia $15000 debito)
    # - NOTA_CREDITO (de la anulacion de venta_2: $25000)
    # - ANULACION (de venta_2: total -$25000, -$15000 efectivo, -$10000 QR)
    tipos_j2 = [m.tipo for m in inf_j2.movimientos]
    assert tipos_j2.count(TipoMovimientoInforme.VENTA) == 1
    assert tipos_j2.count(TipoMovimientoInforme.CAMBIO) == 1
    assert tipos_j2.count(TipoMovimientoInforme.ANULACION) == 1
    assert tipos_j2.count(TipoMovimientoInforme.NOTA_CREDITO) == 2
    assert len(inf_j2.movimientos) == 5

    mov_cambio = next(
        m for m in inf_j2.movimientos if m.tipo == TipoMovimientoInforme.CAMBIO
    )
    assert mov_cambio.venta_id == cambio.venta_nueva.id
    assert mov_cambio.total == Decimal("25000.00")
    assert mov_cambio.saldo_a_favor_aplicado == Decimal("10000.00")
    assert mov_cambio.diferencia_abonada == Decimal("15000.00")
    assert mov_cambio.codigo_prenda_devuelta == "REM-001-S"
    assert len(mov_cambio.medios_pago) == 1
    assert mov_cambio.medios_pago[0].medio_pago == MedioPagoInforme.DEBITO
    assert mov_cambio.medios_pago[0].importe == Decimal("15000.00")

    mov_anulacion = next(
        m for m in inf_j2.movimientos if m.tipo == TipoMovimientoInforme.ANULACION
    )
    assert mov_anulacion.venta_id == venta_2.id
    assert mov_anulacion.total == Decimal("-25000.00")
    pagos_anul_dict = {p.medio_pago: p.importe for p in mov_anulacion.medios_pago}
    assert pagos_anul_dict[MedioPagoInforme.EFECTIVO] == Decimal("-15000.00")
    assert pagos_anul_dict[MedioPagoInforme.QR] == Decimal("-10000.00")

    # Totales por medio de pago en Jornada 2:
    # - EFECTIVO: -15000.00 (por la anulacion de venta_2; en el informe SI resta efectivo)
    # - DEBITO: +15000.00 (diferencia abonada del cambio)
    # - QR: -10000.00 (por la anulacion de venta_2)
    # - TRANSFERENCIA: +40000.00 (venta_3)
    # - CREDITO_1_PAGO: 0.00
    # Total general neto: -15000 + 15000 - 10000 + 40000 = 30000.00
    totales_j2 = inf_j2.totales_por_medio_dict
    assert totales_j2[MedioPagoInforme.EFECTIVO] == Decimal("-15000.00")
    assert totales_j2[MedioPagoInforme.DEBITO] == Decimal("15000.00")
    assert totales_j2[MedioPagoInforme.QR] == Decimal("-10000.00")
    assert totales_j2[MedioPagoInforme.TRANSFERENCIA] == Decimal("40000.00")
    assert totales_j2[MedioPagoInforme.CREDITO_1_PAGO] == Decimal("0.00")
    assert inf_j2.total_general == Decimal("30000.00")
    assert inf_j2.total_saldo_a_favor_aplicado == Decimal("10000.00")
    assert inf_j2.total_notas_credito == Decimal("35000.00")

    # Además, la Jornada 1 conserva la venta_2 original en su historial sin el negativo de la anulacion
    inf_j1_post = servicio_informes.consultar_informe_jornada(
        jornada_1.id, actor_id=admin_id
    )
    assert len(inf_j1_post.movimientos) == 2
    assert inf_j1_post.total_general == Decimal("35000.00")
    assert venta_3.id != venta_1.id


# =============================================================================
# 3. Informes semanal y mensual (con y sin movimientos)
# =============================================================================


def test_informe_semanal_lunes_a_domingo_y_semana_sin_movimientos(
    entorno_informes,
) -> None:
    """Verifica que el informe semanal tome de lunes a domingo en Buenos Aires y maneje semanas sin movimientos."""
    (
        servicio_informes,
        servicio_ventas,
        _catalogo,
        _stock,
        servicio_caja,
        _usuarios,
        persistencia,
        _impresion,
        _arca,
        admin_id,
        vendedor_id,
    ) = entorno_informes

    servicio_caja.abrir_caja(
        actor_id=vendedor_id, monto_inicial_efectivo=Decimal("10000.00")
    )

    # Semana objetivo: lunes 2026-10-19 a domingo 2026-10-25
    # 1) Venta el domingo previo (2026-10-18 23:30 BA) -> FUERA de la semana
    v_previa = servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="REM-001-S", cantidad=1)],
        pagos=[(MedioPago.EFECTIVO, Decimal("10000.00"))],
        actor_id=vendedor_id,
    )
    _fijar_fechas_venta(
        persistencia,
        v_previa.id,
        fecha_hora=datetime(2026, 10, 18, 23, 30, tzinfo=ZONA_HORARIA),
    )

    # 2) Venta el lunes (2026-10-19 09:15 BA) -> DENTRO de la semana
    v_lunes = servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="BUZ-002-M", cantidad=1)],
        pagos=[(MedioPago.DEBITO, Decimal("25000.00"))],
        actor_id=vendedor_id,
    )
    _fijar_fechas_venta(
        persistencia,
        v_lunes.id,
        fecha_hora=datetime(2026, 10, 19, 9, 15, tzinfo=ZONA_HORARIA),
    )

    # 3) Venta el domingo (2026-10-25 20:45 BA) -> DENTRO de la semana
    v_domingo = servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="CAM-003-L", cantidad=1)],
        pagos=[(MedioPago.CREDITO_1_PAGO, Decimal("40000.00"))],
        actor_id=vendedor_id,
    )
    _fijar_fechas_venta(
        persistencia,
        v_domingo.id,
        fecha_hora=datetime(2026, 10, 25, 20, 45, tzinfo=ZONA_HORARIA),
    )

    # 4) Venta el lunes siguiente (2026-10-26 00:05 BA) -> FUERA de la semana
    v_siguiente = servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="REM-001-S", cantidad=1)],
        pagos=[(MedioPago.QR, Decimal("10000.00"))],
        actor_id=vendedor_id,
    )
    _fijar_fechas_venta(
        persistencia,
        v_siguiente.id,
        fecha_hora=datetime(2026, 10, 26, 0, 5, tzinfo=ZONA_HORARIA),
    )

    # Consultar pasando un miercoles (2026-10-21) de esa semana
    inf_semana = servicio_informes.consultar_informe(
        TipoPeriodoInforme.SEMANAL,
        fecha_referencia=date(2026, 10, 21),
        actor_id=admin_id,
    )
    assert inf_semana.tipo_periodo == TipoPeriodoInforme.SEMANAL
    assert inf_semana.fecha_desde == date(2026, 10, 19)
    assert inf_semana.fecha_hasta == date(2026, 10, 25)
    assert inf_semana.sin_movimientos is False
    assert [m.venta_id for m in inf_semana.movimientos] == [
        v_lunes.id,
        v_domingo.id,
    ]
    assert inf_semana.totales_por_medio_dict[MedioPagoInforme.DEBITO] == Decimal(
        "25000.00"
    )
    assert inf_semana.totales_por_medio_dict[
        MedioPagoInforme.CREDITO_1_PAGO
    ] == Decimal("40000.00")
    assert inf_semana.totales_por_medio_dict[MedioPagoInforme.EFECTIVO] == Decimal(
        "0.00"
    )
    assert inf_semana.total_general == Decimal("65000.00")

    # Semana sin movimientos (Extension 3a): primera semana de enero 2026
    inf_semana_vacia = servicio_informes.consultar_informe_semanal(
        date(2026, 1, 7), actor_id=admin_id
    )
    assert inf_semana_vacia.sin_movimientos is True
    assert inf_semana_vacia.movimientos == ()
    assert inf_semana_vacia.total_general == Decimal("0.00")
    assert inf_semana_vacia.fecha_desde == date(2026, 1, 5)
    assert inf_semana_vacia.fecha_hasta == date(2026, 1, 11)


def test_informe_mensual_y_mes_sin_movimientos(
    entorno_informes,
) -> None:
    """Verifica el informe mensual para todo el mes calendario y el caso de mes sin movimientos."""
    (
        servicio_informes,
        servicio_ventas,
        _catalogo,
        _stock,
        servicio_caja,
        _usuarios,
        persistencia,
        _impresion,
        _arca,
        admin_id,
        vendedor_id,
    ) = entorno_informes

    servicio_caja.abrir_caja(
        actor_id=vendedor_id, monto_inicial_efectivo=Decimal("10000.00")
    )

    # 1) Venta en septiembre 2026 (2026-09-30 22:00 BA) -> septiembre
    v_sep = servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="REM-001-S", cantidad=1)],
        pagos=[(MedioPago.EFECTIVO, Decimal("10000.00"))],
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        actor_id=vendedor_id,
    )
    _fijar_fechas_venta(
        persistencia,
        v_sep.id,
        fecha_hora=datetime(2026, 9, 30, 22, 0, tzinfo=ZONA_HORARIA),
    )

    # 2) Venta en octubre 2026 (2026-10-01 10:00 BA) -> octubre
    v_oct = servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="BUZ-002-M", cantidad=1)],
        pagos=[(MedioPago.TRANSFERENCIA, Decimal("25000.00"))],
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
        actor_id=vendedor_id,
    )
    _fijar_fechas_venta(
        persistencia,
        v_oct.id,
        fecha_hora=datetime(2026, 10, 1, 10, 0, tzinfo=ZONA_HORARIA),
    )

    # 3) Anulacion en octubre 2026 (2026-10-31 18:00 BA) de la venta de septiembre (v_sep)
    servicio_ventas.anular_venta(v_sep.id, actor_id=admin_id)
    _fijar_fechas_venta(
        persistencia,
        v_sep.id,
        anulada_en=datetime(2026, 10, 31, 18, 0, tzinfo=ZONA_HORARIA),
        fecha_nc=datetime(2026, 10, 31, 18, 0, tzinfo=ZONA_HORARIA),
    )

    # Consultar septiembre 2026: tiene la venta original v_sep (+10000 efectivo)
    inf_sep = servicio_informes.consultar_informe_mensual(
        2026, 9, actor_id=admin_id
    )
    assert inf_sep.anio == 2026
    assert inf_sep.mes == 9
    assert inf_sep.fecha_desde == date(2026, 9, 1)
    assert inf_sep.fecha_hasta == date(2026, 9, 30)
    assert len(inf_sep.movimientos) == 1
    assert inf_sep.movimientos[0].tipo == TipoMovimientoInforme.VENTA
    assert inf_sep.total_general == Decimal("10000.00")

    # Consultar octubre 2026: tiene v_oct (+25000 transferencia), la NC de v_sep ($10000) y la anulacion de v_sep (-10000 efectivo)
    inf_oct = servicio_informes.consultar_informe(
        TipoPeriodoInforme.MENSUAL,
        anio=2026,
        mes=10,
        actor_id=admin_id,
    )
    assert inf_oct.fecha_desde == date(2026, 10, 1)
    assert inf_oct.fecha_hasta == date(2026, 10, 31)
    assert len(inf_oct.movimientos) == 3
    assert inf_oct.totales_por_medio_dict[
        MedioPagoInforme.TRANSFERENCIA
    ] == Decimal("25000.00")
    assert inf_oct.totales_por_medio_dict[MedioPagoInforme.EFECTIVO] == Decimal(
        "-10000.00"
    )
    assert inf_oct.total_general == Decimal("15000.00")
    assert inf_oct.total_notas_credito == Decimal("10000.00")

    # Mes sin movimientos (Extension 3a): febrero 2026
    inf_feb = servicio_informes.consultar_informe_mensual(
        2026, 2, actor_id=admin_id
    )
    assert inf_feb.sin_movimientos is True
    assert inf_feb.movimientos == ()
    assert inf_feb.total_general == Decimal("0.00")
    assert inf_feb.fecha_desde == date(2026, 2, 1)
    assert inf_feb.fecha_hasta == date(2026, 2, 28)


# =============================================================================
# 4. Filtros opcionales (medio_pago y tipo_movimiento), validaciones y solo lectura
# =============================================================================


def test_filtros_opcionales_y_garantia_solo_lectura(
    entorno_informes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifica el filtrado por medio_pago y tipo_movimiento, las validaciones y que nunca se escriba en la base."""
    (
        servicio_informes,
        servicio_ventas,
        _catalogo,
        _stock,
        servicio_caja,
        _usuarios,
        persistencia,
        _impresion,
        _arca,
        admin_id,
        vendedor_id,
    ) = entorno_informes

    jornada = servicio_caja.abrir_caja(
        actor_id=vendedor_id, monto_inicial_efectivo=Decimal("5000.00")
    )

    # Venta con pagos multiples: $6000 efectivo + $4000 QR
    servicio_ventas.realizar_venta(
        items=[ItemVentaEntrada(codigo_producto="REM-001-S", cantidad=1)],
        pagos=[
            (MedioPago.EFECTIVO, Decimal("6000.00")),
            (MedioPago.QR, Decimal("4000.00")),
        ],
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        actor_id=vendedor_id,
    )

    # Cambio sin diferencia (prenda anterior al sistema con saldo manual $10000 por REM-001-S $10000)
    servicio_ventas.realizar_cambio(
        es_anterior_al_sistema=True,
        codigo_prenda_devuelta="REM-001-S",
        saldo_a_favor_manual=Decimal("10000.00"),
        items_nuevos=[ItemVentaEntrada(codigo_producto="REM-001-S", cantidad=1)],
        pagos=[],
        actor_id=vendedor_id,
    )

    # Garantizar que consultar informes sea estrictamente de solo lectura
    def _prohibir_escritura(*_args, **_kwargs):
        raise AssertionError(
            "ConsultaInformes no debe invocar ejecutar_escritura"
        )

    monkeypatch.setattr(
        persistencia, "ejecutar_escritura", _prohibir_escritura
    )

    # Filtro por medio_pago = EFECTIVO: incluye la venta y contabiliza solo los $6000 de efectivo
    inf_efectivo = servicio_informes.consultar_informe_jornada(
        jornada.id,
        actor_id=admin_id,
        medio_pago=MedioPago.EFECTIVO,
    )
    assert inf_efectivo.filtro_medio_pago == MedioPagoInforme.EFECTIVO
    assert len(inf_efectivo.movimientos) == 1
    assert inf_efectivo.totales_por_medio_dict[
        MedioPagoInforme.EFECTIVO
    ] == Decimal("6000.00")
    assert inf_efectivo.totales_por_medio_dict[MedioPagoInforme.QR] == Decimal(
        "0.00"
    )
    assert inf_efectivo.total_general == Decimal("6000.00")

    # Filtro por tipo_movimiento = CAMBIO
    inf_cambios = servicio_informes.consultar_informe_jornada(
        jornada.id,
        actor_id=admin_id,
        tipo_movimiento="cambio",
    )
    assert inf_cambios.filtro_tipo_movimiento == TipoMovimientoInforme.CAMBIO
    assert len(inf_cambios.movimientos) == 1
    assert inf_cambios.movimientos[0].tipo == TipoMovimientoInforme.CAMBIO
    assert inf_cambios.total_saldo_a_favor_aplicado == Decimal("10000.00")
    assert inf_cambios.total_general == Decimal("0.00")

    # Validaciones de parametros invalidos
    with pytest.raises(ErrorDatosInformeInvalidos):
        servicio_informes.consultar_informe("anual", actor_id=admin_id)

    with pytest.raises(ErrorDatosInformeInvalidos):
        servicio_informes.consultar_informe(
            TipoPeriodoInforme.JORNADA, actor_id=admin_id
        )

    with pytest.raises(ErrorDatosInformeInvalidos):
        servicio_informes.consultar_informe(
            TipoPeriodoInforme.SEMANAL, actor_id=admin_id
        )

    with pytest.raises(ErrorDatosInformeInvalidos):
        servicio_informes.consultar_informe(
            TipoPeriodoInforme.MENSUAL, anio=2026, actor_id=admin_id
        )

    with pytest.raises(ErrorDatosInformeInvalidos):
        servicio_informes.consultar_informe_mensual(
            2026, 13, actor_id=admin_id
        )

    with pytest.raises(ErrorDatosInformeInvalidos):
        servicio_informes.consultar_informe_semanal(
            datetime.now(tz=ZONA_HORARIA),  # type: ignore[arg-type]
            actor_id=admin_id,
        )

    with pytest.raises(ErrorDatosInformeInvalidos):
        servicio_informes.consultar_informe_jornada(
            jornada.id,
            actor_id=admin_id,
            medio_pago="cheque",
        )

    with pytest.raises(ErrorDatosInformeInvalidos):
        servicio_informes.consultar_informe_jornada(
            jornada.id,
            actor_id=admin_id,
            tipo_movimiento="presupuesto",
        )
