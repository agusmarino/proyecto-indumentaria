"""Pruebas de integracion para Etapa 14: Promociones y Ventas en Cuotas (CU 6.11, 6.1, 6.2 y 6.14)."""

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID, uuid4

import pytest
from PySide6.QtWidgets import QApplication
from sqlalchemy import create_engine, select, text

from acceso_datos import (
    Pago,
    Promocion,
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
from logica.informes import MedioPagoInforme, ServicioInformes
from logica.stock import ServicioStock
from logica.usuarios import (
    ErrorPermisoDenegado,
    Permiso,
    RolUsuario,
    ServicioUsuarios,
)
from logica.ventas import (
    CUOTAS_PROMOCION_VALIDAS,
    MEDIOS_PAGO_VENTA,
    DatosPagoVenta,
    DobleEmisionComprobantes,
    DobleImpresion,
    ErrorPagoExcedeTotal,
    ErrorPagoInsuficiente,
    ErrorPagoInvalidoVenta,
    ErrorPromocionDuplicada,
    ErrorPromocionInvalida,
    ErrorPromocionNoEncontrada,
    ErrorPromocionNoVigente,
    FormateadorComprobanteTermico,
    ServicioVentas,
    TipoComprobanteVenta,
)
from ui import (
    ContextoServiciosUI,
    PantallaGestionarPromociones,
    VentanaPrincipal,
)


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    """Provee una unica instancia de QApplication en modo offscreen para las pruebas de UI."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instancia = QApplication.instance()
    if isinstance(instancia, QApplication):
        return instancia
    return QApplication([])


@pytest.fixture(scope="module")
def url_postgresql_promociones() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de Promociones."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_prm_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55444",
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
            cfg_pg.write("port = 55444\n")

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
            detalle = (
                archivo_log.read_text(encoding="utf-8")
                if archivo_log.exists()
                else res_pg.stderr
            )
            pytest.fail(f"No se pudo iniciar PostgreSQL temporal: {detalle}")

        subprocess.run(
            ["createdb", "-h", str(dir_socket), "-p", "55444", "-U", "postgres", "indumentaria_promo_test"],
            check=True,
            capture_output=True,
            text=True,
            env=entorno_pg,
        )

        yield f"postgresql+psycopg://postgres@/indumentaria_promo_test?host={dir_socket}&port=55444"
    finally:
        if (dir_datos / "postmaster.pid").exists():
            subprocess.run(
                ["pg_ctl", "-D", str(dir_datos), "-m", "immediate", "stop"],
                check=False,
                capture_output=True,
            )
        shutil.rmtree(directorio_temporal, ignore_errors=True)


@pytest.fixture()
def entorno_promociones(
    url_postgresql_promociones: str,
) -> Iterator[
    tuple[
        ServicioPersistencia,
        ServicioUsuarios,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioVentas,
        ServicioInformes,
        DobleEmisionComprobantes,
        DobleImpresion,
        UUID,
        UUID,
    ]
]:
    """Prepara el esquema, usuarios (admin y vendedor), catalogo, stock y caja abierta."""
    ejecutar_migraciones(url_postgresql_promociones, "head")

    bd_local = ProveedorBaseDatosLocal(url_postgresql_promociones)
    persistencia = ServicioPersistencia(
        modo=ModoBaseDatos.LOCAL,
        bd_local=bd_local,
    )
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
    doble_arca = DobleEmisionComprobantes(
        punto_venta_defecto=1,
        monto_tope_sin_identificar=Decimal("10000000.00"),
    )
    doble_impresion = DobleImpresion()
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

    try:
        admin = servicio_usuarios.crear_usuario(
            identificador="admin_promo",
            nombre="Admin Promociones",
            clave="ClaveAdmin123!",
            rol=RolUsuario.ADMINISTRADOR,
        )
        vendedor = servicio_usuarios.crear_usuario(
            identificador="vendedor_promo",
            nombre="Vendedor Promociones",
            clave="ClaveVendedor123!",
            rol=RolUsuario.VENDEDOR,
            actor_id=admin.id,
        )

        servicio_catalogo.crear_producto(
            codigo="CAM-001",
            nombre="Campera Cuero",
            categoria="CAMPERAS",
            talle="L",
            precio_compra=Decimal("50000.00"),
            precio_venta=Decimal("100000.00"),
            actor_id=admin.id,
        )
        servicio_catalogo.crear_producto(
            codigo="REM-002",
            nombre="Remera Algodon",
            categoria="REMERAS",
            talle="M",
            precio_compra=Decimal("15000.00"),
            precio_venta=Decimal("30000.00"),
            actor_id=admin.id,
        )
        servicio_stock.ajustar_stock(
            "CAM-001",
            20,
            "Carga inicial",
            actor_id=admin.id,
            es_carga_inicial=True,
        )
        servicio_stock.ajustar_stock(
            "REM-002",
            30,
            "Carga inicial",
            actor_id=admin.id,
            es_carga_inicial=True,
        )

        servicio_caja.abrir_caja(
            monto_inicial_efectivo=Decimal("20000.00"),
            actor_id=vendedor.id,
        )

        yield (
            persistencia,
            servicio_usuarios,
            servicio_catalogo,
            servicio_stock,
            servicio_caja,
            servicio_ventas,
            servicio_informes,
            doble_arca,
            doble_impresion,
            admin.id,
            vendedor.id,
        )
    finally:
        bd_local.cerrar()
        revertir_migraciones(url_postgresql_promociones, "base")


def _hoy_ba() -> date:
    return datetime.now(tz=ZONA_HORARIA).date()


def test_cu_6_11_gestionar_promociones_alta_modificacion_desactivacion_y_permisos(
    entorno_promociones: tuple,
) -> None:
    """Verifica el flujo principal y extensiones 3a y 3b de CU 6.11 Gestionar promociones."""
    (
        _persistencia,
        _usuarios,
        _catalogo,
        _stock,
        _caja,
        servicio_ventas,
        _informes,
        _arca,
        _impresion,
        admin_id,
        vendedor_id,
    ) = entorno_promociones

    hoy = _hoy_ba()
    manana = hoy + timedelta(days=10)
    ayer = hoy - timedelta(days=1)

    assert CUOTAS_PROMOCION_VALIDAS == (2, 3, 4, 6)
    assert MedioPago.CREDITO_CUOTAS in MEDIOS_PAGO_VENTA

    # Vendedor no tiene permiso para crear, modificar, desactivar ni listar todas las promociones
    with pytest.raises(ErrorPermisoDenegado):
        servicio_ventas.crear_promocion(
            nombre="Promo Vendedor",
            cuotas=3,
            porcentaje_recargo=Decimal("10.00"),
            actor_id=vendedor_id,
        )
    with pytest.raises(ErrorPermisoDenegado):
        servicio_ventas.listar_promociones(
            actor_id=vendedor_id, solo_vigentes=False
        )

    # Vendedor si puede listar promociones vigentes para ofrecerlas en la venta
    assert (
        servicio_ventas.listar_promociones(
            actor_id=vendedor_id, solo_vigentes=True
        )
        == []
    )

    # Crear promocion valida como Administrador
    promo_3c = servicio_ventas.crear_promocion(
        nombre="Visa 3 cuotas",
        cuotas=3,
        porcentaje_recargo=Decimal("15.00"),
        fecha_limite=manana,
        actor_id=admin_id,
    )
    assert promo_3c.nombre == "Visa 3 cuotas"
    assert promo_3c.medio_pago == MedioPago.CREDITO_CUOTAS
    assert promo_3c.cuotas == 3
    assert promo_3c.porcentaje_recargo == Decimal("15.00")
    assert promo_3c.fecha_limite == manana
    assert promo_3c.activa is True
    assert promo_3c.vigente is True

    obtenida = servicio_ventas.obtener_promocion(
        promo_3c.id, actor_id=vendedor_id
    )
    assert obtenida.id == promo_3c.id

    # Se permite otra promocion activa con la misma cantidad de cuotas si tiene distinto nombre (otro banco/tarjeta)
    promo_master_3c = servicio_ventas.crear_promocion(
        nombre="Mastercard 3 cuotas",
        cuotas=3,
        porcentaje_recargo=Decimal("12.00"),
        actor_id=admin_id,
    )
    assert promo_master_3c.vigente is True

    # Extension 3b: rechazar promocion duplicada activa con el mismo nombre y cantidad de cuotas
    with pytest.raises(ErrorPromocionDuplicada):
        servicio_ventas.crear_promocion(
            nombre="  visa   3 cuotas ",
            cuotas=3,
            porcentaje_recargo=Decimal("20.00"),
            actor_id=admin_id,
        )

    # Extension 3a: cantidad de cuotas fuera de (2, 3, 4, 6)
    for cuotas_invalida in (1, 5, 12, 0, -3):
        with pytest.raises(ErrorPromocionInvalida):
            servicio_ventas.crear_promocion(
                nombre="Cuotas Invalidas",
                cuotas=cuotas_invalida,
                porcentaje_recargo=Decimal("10.00"),
                actor_id=admin_id,
            )

    # Extension 3a: fecha limite que ya paso
    with pytest.raises(ErrorPromocionInvalida, match="fecha limite"):
        servicio_ventas.crear_promocion(
            nombre="Promo Vencida de Entrada",
            cuotas=6,
            porcentaje_recargo=Decimal("25.00"),
            fecha_limite=ayer,
            actor_id=admin_id,
        )

    # Extension 3a: porcentaje negativo, float o nombre vacio
    with pytest.raises(ErrorPromocionInvalida):
        servicio_ventas.crear_promocion(
            nombre="Promo Negativa",
            cuotas=2,
            porcentaje_recargo=Decimal("-1.00"),
            actor_id=admin_id,
        )
    with pytest.raises(ErrorPromocionInvalida):
        servicio_ventas.crear_promocion(
            nombre="   ",
            cuotas=2,
            porcentaje_recargo=Decimal("5.00"),
            actor_id=admin_id,
        )
    with pytest.raises(ErrorPromocionInvalida):
        servicio_ventas.crear_promocion(
            nombre="Promo Efectivo",
            cuotas=2,
            porcentaje_recargo=Decimal("5.00"),
            medio_pago=MedioPago.EFECTIVO,
            actor_id=admin_id,
        )

    # Modificar promocion (cambiar recargo y limpiar fecha limite)
    modificada = servicio_ventas.modificar_promocion(
        promo_3c.id,
        actor_id=admin_id,
        porcentaje_recargo=Decimal("18.50"),
        limpiar_fecha_limite=True,
    )
    assert modificada.porcentaje_recargo == Decimal("18.50")
    assert modificada.fecha_limite is None
    assert modificada.vigente is True

    # Modificar hacia un nombre+cuotas ya existente y vigente debe lanzar ErrorPromocionDuplicada
    with pytest.raises(ErrorPromocionDuplicada):
        servicio_ventas.modificar_promocion(
            promo_master_3c.id,
            actor_id=admin_id,
            nombre="Visa 3 cuotas",
        )

    # Desactivar promocion manualmente
    desactivada = servicio_ventas.desactivar_promocion(
        promo_master_3c.id, actor_id=admin_id
    )
    assert desactivada.activa is False
    assert desactivada.vigente is False

    vigentes = servicio_ventas.listar_promociones(
        actor_id=vendedor_id, solo_vigentes=True
    )
    assert [p.id for p in vigentes] == [promo_3c.id]

    todas = servicio_ventas.listar_promociones(
        actor_id=admin_id, solo_vigentes=False
    )
    assert len(todas) == 2

    # Reactivar promocion
    reactivada = servicio_ventas.reactivar_promocion(
        promo_master_3c.id, actor_id=admin_id
    )
    assert reactivada.activa is True
    assert reactivada.vigente is True


@pytest.mark.parametrize(
    ("cuotas", "porcentaje_recargo", "recargo_esperado", "total_esperado"),
    [
        (2, Decimal("10.00"), Decimal("10000.00"), Decimal("110000.00")),
        (3, Decimal("15.00"), Decimal("15000.00"), Decimal("115000.00")),
        (4, Decimal("20.00"), Decimal("20000.00"), Decimal("120000.00")),
        (6, Decimal("30.00"), Decimal("30000.00"), Decimal("130000.00")),
    ],
)
def test_ventas_en_2_3_4_y_6_cuotas_con_recargo_y_facturacion_arca(
    entorno_promociones: tuple,
    cuotas: int,
    porcentaje_recargo: Decimal,
    recargo_esperado: Decimal,
    total_esperado: Decimal,
) -> None:
    """Verifica ventas en 2, 3, 4 y 6 cuotas tanto con Ticket no fiscal como con Factura B (ARCA)."""
    (
        persistencia,
        _usuarios,
        _catalogo,
        _stock,
        servicio_caja,
        servicio_ventas,
        servicio_informes,
        doble_arca,
        _impresion,
        admin_id,
        vendedor_id,
    ) = entorno_promociones

    promo = servicio_ventas.crear_promocion(
        nombre=f"Promo {cuotas} cuotas",
        cuotas=cuotas,
        porcentaje_recargo=porcentaje_recargo,
        actor_id=admin_id,
    )

    # 1. Venta paso a paso con Factura B (ARCA): el recargo forma parte del total facturado
    en_curso = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    en_curso = servicio_ventas.agregar_producto_a_venta(
        en_curso.id, "CAM-001", 1, actor_id=vendedor_id
    )
    assert en_curso.subtotal == Decimal("100000.00")
    assert en_curso.recargo_total == Decimal("0.00")
    assert en_curso.total == Decimal("100000.00")

    en_curso = servicio_ventas.seleccionar_comprobante_venta(
        en_curso.id, TipoComprobanteVenta.FACTURA_B, actor_id=vendedor_id
    )
    en_curso = servicio_ventas.registrar_pago_en_venta(
        en_curso.id,
        MedioPago.CREDITO_CUOTAS,
        Decimal("100000.00"),
        actor_id=vendedor_id,
        promocion_id=promo.id,
    )

    assert en_curso.recargo_total == recargo_esperado
    assert en_curso.total == total_esperado
    assert en_curso.total_pagado == total_esperado
    assert en_curso.saldo_pendiente == Decimal("0.00")
    assert len(en_curso.pagos) == 1
    pago_en_curso = en_curso.pagos[0]
    assert pago_en_curso.medio_pago == MedioPago.CREDITO_CUOTAS
    assert pago_en_curso.cuotas == cuotas
    assert pago_en_curso.recargo == recargo_esperado
    assert pago_en_curso.importe == total_esperado
    assert pago_en_curso.monto_base == Decimal("100000.00")
    assert pago_en_curso.promocion_id == promo.id

    venta = servicio_ventas.confirmar_venta(en_curso.id, actor_id=vendedor_id)
    assert venta.subtotal == Decimal("100000.00")
    assert venta.recargo_total == recargo_esperado
    assert venta.total == total_esperado
    assert venta.comprobante.tipo_comprobante == TipoComprobanteVenta.FACTURA_B
    assert venta.comprobante.cae is not None
    assert venta.comprobante.importe_total == total_esperado
    assert doble_arca.comprobantes_emitidos[-1].importe_total == total_esperado

    # Verificar persistencia en PostgreSQL
    with persistencia.sesion_lectura() as sesion:
        entidad_pago = sesion.scalar(
            select(Pago).where(Pago.venta_id == venta.id)
        )
        assert entidad_pago is not None
        assert entidad_pago.medio_pago == MedioPago.CREDITO_CUOTAS.value
        assert entidad_pago.cuotas == cuotas
        assert entidad_pago.promocion_id == promo.id
        assert entidad_pago.recargo == recargo_esperado
        assert entidad_pago.importe == total_esperado

    # Verificar impresion termica incluye Recargo y cantidad de cuotas
    formateador = FormateadorComprobanteTermico()
    impreso = formateador.formatear(venta.comprobante, venta)
    assert "Recargo:" in impreso.texto
    assert f"({cuotas} cuotas)" in impreso.texto

    # Verificar que Caja e Informes reflejan el pago en cuotas con recargo
    esperados_caja = servicio_caja.calcular_esperado_arqueo(
        actor_id=vendedor_id
    )
    assert esperados_caja[MedioPago.CREDITO_CUOTAS] == total_esperado

    informe = servicio_informes.consultar_informe_jornada(
        venta.jornada_id, actor_id=admin_id
    )
    assert informe.total_general == total_esperado
    assert len(informe.movimientos) == 1
    assert informe.movimientos[0].medios_pago[0].cuotas == cuotas
    assert informe.movimientos[0].medios_pago[0].recargo == recargo_esperado
    assert (
        informe.movimientos[0].medios_pago[0].medio_pago
        == MedioPagoInforme.CREDITO_CUOTAS
    )


def test_pagos_combinados_con_cuotas_y_conservacion_historial_al_modificar_promocion(
    entorno_promociones: tuple,
) -> None:
    """Verifica pago combinado (efectivo + credito en cuotas) y que modificar/desactivar la promocion no altera ventas previas."""
    (
        _persistencia,
        _usuarios,
        _catalogo,
        _stock,
        _caja,
        servicio_ventas,
        _informes,
        _arca,
        _impresion,
        admin_id,
        vendedor_id,
    ) = entorno_promociones

    promo_sin_interes = servicio_ventas.crear_promocion(
        nombre="3 cuotas sin interes",
        cuotas=3,
        porcentaje_recargo=Decimal("0.00"),
        actor_id=admin_id,
    )
    promo_con_recargo = servicio_ventas.crear_promocion(
        nombre="6 cuotas con 20%",
        cuotas=6,
        porcentaje_recargo=Decimal("20.00"),
        actor_id=admin_id,
    )

    # Venta con pago combinado: total base $100.000 -> $40.000 en efectivo + $60.000 en 6 cuotas (+20% = $12.000 recargo -> $72.000)
    venta = servicio_ventas.realizar_venta(
        items=[("CAM-001", 1)],
        pagos=[
            (MedioPago.EFECTIVO, Decimal("40000.00")),
            (MedioPago.CREDITO_CUOTAS, Decimal("60000.00"), promo_con_recargo.id),
        ],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
    )
    assert venta.subtotal == Decimal("100000.00")
    assert venta.recargo_total == Decimal("12000.00")
    assert venta.total == Decimal("112000.00")
    assert len(venta.pagos) == 2
    assert venta.pagos[1].cuotas == 6
    assert venta.pagos[1].recargo == Decimal("12000.00")
    assert venta.pagos[1].importe == Decimal("72000.00")
    assert venta.pagos[1].promocion_id == promo_con_recargo.id

    # Modificar y desactivar la promocion no altera la venta ya registrada
    servicio_ventas.modificar_promocion(
        promo_con_recargo.id,
        actor_id=admin_id,
        porcentaje_recargo=Decimal("50.00"),
    )
    servicio_ventas.desactivar_promocion(
        promo_con_recargo.id, actor_id=admin_id
    )

    venta_historica = servicio_ventas.obtener_venta(
        venta.id, actor_id=vendedor_id
    )
    assert venta_historica.recargo_total == Decimal("12000.00")
    assert venta_historica.total == Decimal("112000.00")
    assert venta_historica.pagos[1].recargo == Decimal("12000.00")
    assert venta_historica.pagos[1].importe == Decimal("72000.00")
    assert venta_historica.pagos[1].promocion_id == promo_con_recargo.id

    # Venta con promocion 0% recargo
    venta_0 = servicio_ventas.realizar_venta(
        items=[("REM-002", 1)],
        pagos=[
            DatosPagoVenta(
                medio_pago=MedioPago.CREDITO_CUOTAS,
                importe=Decimal("30000.00"),
                cuotas=3,
                recargo=Decimal("0.00"),
                promocion_id=promo_sin_interes.id,
            )
        ],
        actor_id=vendedor_id,
    )
    assert venta_0.recargo_total == Decimal("0.00")
    assert venta_0.total == Decimal("30000.00")
    assert venta_0.pagos[0].cuotas == 3


def test_promociones_vencidas_y_desactivadas_no_se_ofrecen_y_se_rechazan_en_ventas(
    entorno_promociones: tuple,
) -> None:
    """Verifica que las promociones cuya fecha limite paso o fueron desactivadas no se ofrecen y se rechazan al pagar o confirmar."""
    (
        persistencia,
        _usuarios,
        _catalogo,
        _stock,
        _caja,
        servicio_ventas,
        _informes,
        _arca,
        _impresion,
        admin_id,
        vendedor_id,
    ) = entorno_promociones

    hoy = _hoy_ba()
    ayer = hoy - timedelta(days=1)

    promo_vigente = servicio_ventas.crear_promocion(
        nombre="Promo Vigente 2 cuotas",
        cuotas=2,
        porcentaje_recargo=Decimal("8.00"),
        fecha_limite=hoy,
        actor_id=admin_id,
    )
    promo_a_vencer = servicio_ventas.crear_promocion(
        nombre="Promo Que Vence",
        cuotas=4,
        porcentaje_recargo=Decimal("18.00"),
        fecha_limite=hoy + timedelta(days=2),
        actor_id=admin_id,
    )
    promo_desactivada = servicio_ventas.crear_promocion(
        nombre="Promo Desactivada Manual",
        cuotas=6,
        porcentaje_recargo=Decimal("25.00"),
        actor_id=admin_id,
    )
    servicio_ventas.desactivar_promocion(
        promo_desactivada.id, actor_id=admin_id
    )

    # Simular que promo_a_vencer vencio ayer en la base de datos
    def _envejecer_promocion(sesion) -> None:
        entidad = sesion.get(Promocion, promo_a_vencer.id)
        assert entidad is not None
        entidad.fecha_limite = ayer
        sesion.flush()

    persistencia.ejecutar_escritura(_envejecer_promocion)

    # 1. Al listar solo_vigentes=True solo aparece promo_vigente
    vigentes = servicio_ventas.listar_promociones(
        actor_id=vendedor_id, solo_vigentes=True
    )
    assert [p.id for p in vigentes] == [promo_vigente.id]

    # 2. Al listar todas como Administrador, la vencida figura con vigente=False
    todas = {
        p.id: p
        for p in servicio_ventas.listar_promociones(
            actor_id=admin_id, solo_vigentes=False
        )
    }
    assert todas[promo_vigente.id].vigente is True
    assert todas[promo_a_vencer.id].activa is True
    assert todas[promo_a_vencer.id].vigente is False
    assert todas[promo_desactivada.id].activa is False
    assert todas[promo_desactivada.id].vigente is False

    # 3. Intentar pagar con una promocion vencida lanza ErrorPromocionNoVigente (subclase de ErrorPagoInvalidoVenta)
    en_curso = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    servicio_ventas.agregar_producto_a_venta(
        en_curso.id, "REM-002", 1, actor_id=vendedor_id
    )
    with pytest.raises(ErrorPromocionNoVigente, match="vencio"):
        servicio_ventas.registrar_pago_en_venta(
            en_curso.id,
            MedioPago.CREDITO_CUOTAS,
            Decimal("30000.00"),
            actor_id=vendedor_id,
            promocion_id=promo_a_vencer.id,
        )

    # 4. Intentar pagar con una promocion desactivada lanza ErrorPromocionNoVigente
    with pytest.raises(ErrorPromocionNoVigente, match="desactivada"):
        servicio_ventas.registrar_pago_en_venta(
            en_curso.id,
            MedioPago.CREDITO_CUOTAS,
            Decimal("30000.00"),
            actor_id=vendedor_id,
            promocion_id=promo_desactivada.id,
        )

    # 5. Intentar pagar con promocion inexistente o sin promocion_id
    with pytest.raises(ErrorPromocionNoEncontrada):
        servicio_ventas.registrar_pago_en_venta(
            en_curso.id,
            MedioPago.CREDITO_CUOTAS,
            Decimal("30000.00"),
            actor_id=vendedor_id,
            promocion_id=uuid4(),
        )
    with pytest.raises(ErrorPagoInvalidoVenta, match="cuotas"):
        servicio_ventas.registrar_pago_en_venta(
            en_curso.id,
            MedioPago.CREDITO_CUOTAS,
            Decimal("30000.00"),
            actor_id=vendedor_id,
        )

    # 6. Si la promocion se desactiva entre registrar_pago_en_venta y confirmar_venta, confirmar_venta lo rechaza
    servicio_ventas.registrar_pago_en_venta(
        en_curso.id,
        MedioPago.CREDITO_CUOTAS,
        Decimal("30000.00"),
        actor_id=vendedor_id,
        promocion_id=promo_vigente.id,
    )
    servicio_ventas.desactivar_promocion(promo_vigente.id, actor_id=admin_id)
    with pytest.raises(ErrorPromocionNoVigente):
        servicio_ventas.confirmar_venta(en_curso.id, actor_id=vendedor_id)

    servicio_ventas.cancelar_venta(en_curso.id, actor_id=vendedor_id)


def test_cambio_de_mercaderia_abonando_diferencia_en_cuotas_con_promocion(
    entorno_promociones: tuple,
) -> None:
    """Verifica que en CU 6.2 Realizar un cambio la diferencia a pagar puede abonarse en cuotas con promocion."""
    (
        _persistencia,
        _usuarios,
        _catalogo,
        _stock,
        _caja,
        servicio_ventas,
        _informes,
        _arca,
        _impresion,
        admin_id,
        vendedor_id,
    ) = entorno_promociones

    promo_4c = servicio_ventas.crear_promocion(
        nombre="Promo Cambio 4 cuotas",
        cuotas=4,
        porcentaje_recargo=Decimal("10.00"),
        actor_id=admin_id,
    )

    venta_origen = servicio_ventas.realizar_venta(
        items=[("REM-002", 1)],
        pagos=[(MedioPago.EFECTIVO, Decimal("30000.00"))],
        actor_id=vendedor_id,
    )

    # Devolver REM-002 ($30.000 saldo a favor) y llevar CAM-001 ($100.000) -> diferencia base $70.000
    # Pagando los $70.000 en 4 cuotas con 10% de recargo -> recargo $7.000, pago total $77.000, nuevo total $107.000
    cambio = servicio_ventas.realizar_cambio(
        codigo_prenda_devuelta="REM-002",
        items_nuevos=[("CAM-001", 1)],
        pagos=[(MedioPago.CREDITO_CUOTAS, Decimal("70000.00"), promo_4c.id)],
        venta_origen_id=venta_origen.id,
        actor_id=vendedor_id,
    )
    assert cambio.saldo_a_favor_aplicado == Decimal("30000.00")
    assert cambio.venta_nueva.subtotal == Decimal("100000.00")
    assert cambio.venta_nueva.recargo_total == Decimal("7000.00")
    assert cambio.venta_nueva.total == Decimal("107000.00")
    assert cambio.diferencia_abonada == Decimal("77000.00")
    assert cambio.venta_nueva.pagos[0].cuotas == 4
    assert cambio.venta_nueva.pagos[0].recargo == Decimal("7000.00")
    assert cambio.venta_nueva.pagos[0].promocion_id == promo_4c.id


def test_interfaz_pyside6_gestionar_promociones_y_venta_en_cuotas(
    qapp: QApplication,
    entorno_promociones: tuple,
) -> None:
    """Verifica la pantalla PySide6 de Gestionar promociones (CU 6.11) y su integracion con PantallaRealizarVenta."""
    (
        _persistencia,
        servicio_usuarios,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        servicio_ventas,
        servicio_informes,
        _arca,
        _impresion,
        admin_id,
        vendedor_id,
    ) = entorno_promociones

    contexto = ContextoServiciosUI(
        gestion_usuarios=servicio_usuarios,
        gestion_catalogo=servicio_catalogo,
        gestion_stock=servicio_stock,
        gestion_caja=servicio_caja,
        gestion_ventas=servicio_ventas,
        consulta_informes=servicio_informes,
    )
    admin = servicio_usuarios.obtener_usuario_autenticado(admin_id)
    vendedor = servicio_usuarios.obtener_usuario_autenticado(vendedor_id)

    ventana = VentanaPrincipal(contexto, admin)
    assert Permiso.GESTIONAR_PROMOCIONES in ventana.permisos_visibles
    assert ventana.ir_a_caso_de_uso(Permiso.GESTIONAR_PROMOCIONES) is True

    p_promo: PantallaGestionarPromociones = (
        ventana.pantalla_gestionar_promociones
    )
    p_promo.campo_nombre.setText("Promo UI 3 Cuotas")
    idx_3c = p_promo.combo_cuotas.findData(3)
    p_promo.combo_cuotas.setCurrentIndex(idx_3c)
    p_promo.campo_porcentaje_recargo.setText("15.00")
    creada = p_promo.ejecutar_alta_promocion()
    assert creada is not None
    assert creada.cuotas == 3
    assert creada.porcentaje_recargo == Decimal("15.00")
    assert p_promo.tabla_promociones.rowCount() == 1

    # Cambiar a sesion de Vendedor: Gestionar promociones queda oculto, pero la promocion esta disponible en Realizar venta
    ventana.cambiar_usuario(vendedor)
    assert Permiso.GESTIONAR_PROMOCIONES not in ventana.permisos_visibles
    assert ventana.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA) is True

    p_venta = ventana.pantalla_venta
    p_venta.iniciar_nueva_venta()
    p_venta.campo_codigo_producto.setText("REM-002")
    p_venta.agregar_producto_desde_campo()
    assert p_venta.venta_en_curso is not None
    assert p_venta.venta_en_curso.total == Decimal("30000.00")

    # Seleccionar Credito en cuotas y la promocion creada
    idx_medio = p_venta.combo_medio_pago.findData(
        MedioPago.CREDITO_CUOTAS.value
    )
    p_venta.combo_medio_pago.setCurrentIndex(idx_medio)
    assert p_venta.combo_promocion.isEnabled() is True
    idx_promo = p_venta.combo_promocion.findData(str(creada.id))
    assert idx_promo >= 0
    p_venta.combo_promocion.setCurrentIndex(idx_promo)

    # Registrar pago dejando el importe vacio para cubrir el saldo pendiente ($30.000 + 15% = $34.500)
    p_venta.campo_importe_pago.clear()
    p_venta.agregar_pago_desde_campo()
    assert p_venta.venta_en_curso.recargo_total == Decimal("4500.00")
    assert p_venta.venta_en_curso.total == Decimal("34500.00")
    assert p_venta.venta_en_curso.saldo_pendiente == Decimal("0.00")
    assert "Recargo:" in p_venta.etiqueta_resumen_totales.text()

    venta_confirmada = p_venta.confirmar_venta_actual()
    assert venta_confirmada is not None
    assert venta_confirmada.total == Decimal("34500.00")
    assert venta_confirmada.recargo_total == Decimal("4500.00")
    assert venta_confirmada.pagos[0].cuotas == 3
