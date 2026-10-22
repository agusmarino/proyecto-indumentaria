"""Pruebas de integracion para Caja: apertura, cierre y arqueo por medio de pago (CU 6.3 y 6.4)."""

from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from acceso_datos import (
    ArqueoCaja,
    ItemVenta,
    JornadaCaja,
    Pago,
    Producto,
    Promocion,
    ProveedorBaseDatosLocal,
    ServicioPersistencia,
    Venta,
    ejecutar_migraciones,
    revertir_migraciones,
)
from configuracion import ModoBaseDatos, ZONA_HORARIA
from logica.caja import (
    ErrorCajaCerrada,
    ErrorCajaYaAbierta,
    ErrorDatosCajaInvalidos,
    ErrorOperacionEnCurso,
    GestionCaja,
    MedioPago,
    ServicioCaja,
)
from logica.usuarios import (
    ErrorAutenticacion,
    RolUsuario,
    ServicioUsuarios,
)


@pytest.fixture(scope="module")
def url_postgresql_caja() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de Caja."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_caj_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55436",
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
            cfg_pg.write("port = 55436\n")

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

        url_admin = f"postgresql+psycopg://postgres@/postgres?host={dir_socket}&port=55436"
        motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
        with motor_admin.connect() as conn:
            conn.execute(text("CREATE DATABASE indumentaria_caja_test"))
        motor_admin.dispose()

        url_prueba = (
            f"postgresql+psycopg://postgres@/indumentaria_caja_test?host={dir_socket}&port=55436"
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
def entorno_caja(
    url_postgresql_caja: str,
) -> Iterator[
    tuple[
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ]
]:
    """Prepara una base migrada con ServicioCaja, ServicioUsuarios, un Administrador y un Vendedor."""
    ejecutar_migraciones(url_postgresql_caja, "head")
    bd_local = ProveedorBaseDatosLocal(url_postgresql_caja)
    persistencia = ServicioPersistencia(modo=ModoBaseDatos.LOCAL, bd_local=bd_local)
    servicio_usuarios = ServicioUsuarios(persistencia=persistencia)
    servicio_caja = ServicioCaja(
        persistencia=persistencia,
        gestion_usuarios=servicio_usuarios,
    )

    admin = servicio_usuarios.crear_usuario(
        identificador="admin_caja",
        nombre="Laura Administradora",
        clave="AdminPass123",
        rol=RolUsuario.ADMINISTRADOR,
    )
    vendedor = servicio_usuarios.crear_usuario(
        identificador="vendedor_caja",
        nombre="Tomas Vendedor",
        clave="VentaPass123",
        rol=RolUsuario.VENDEDOR,
        actor_id=admin.id,
    )

    try:
        yield (
            servicio_caja,
            servicio_usuarios,
            persistencia,
            admin.id,
            vendedor.id,
        )
    finally:
        bd_local.cerrar()
        revertir_migraciones(url_postgresql_caja, "base")


def _registrar_venta_prueba(
    persistencia: ServicioPersistencia,
    *,
    jornada_id: UUID,
    usuario_id: UUID,
    codigo_producto: str,
    pagos: list[tuple[str, Decimal]],
    estado: str = "completada",
    es_cambio: bool = False,
    saldo_a_favor: Decimal = Decimal("0.00"),
    jornada_anulacion_id: UUID | None = None,
    anulada_por_id: UUID | None = None,
) -> UUID:
    """Inserta una venta de prueba con sus pagos para verificar el arqueo de caja."""
    total_pagos = sum((importe for _, importe in pagos), Decimal("0.00"))
    subtotal = total_pagos + saldo_a_favor

    def _insertar(sesion: Session) -> UUID:
        prod = sesion.get(Producto, codigo_producto)
        if prod is None:
            prod = Producto(
                codigo=codigo_producto,
                nombre=f"Prenda {codigo_producto}",
                categoria="REMERAS",
                talle="M",
                precio_compra=Decimal("5000.00"),
                precio_venta=subtotal if subtotal > Decimal("0.00") else Decimal("10000.00"),
                activo=True,
            )
            sesion.add(prod)
            sesion.flush()

        promo_id: UUID | None = None
        if any(m == "credito_cuotas" for m, _ in pagos):
            promo = Promocion(
                nombre="3 cuotas",
                medio_pago="credito_cuotas",
                cuotas=3,
                porcentaje_recargo=Decimal("10.00"),
                activa=True,
            )
            sesion.add(promo)
            sesion.flush()
            promo_id = promo.id

        ahora = datetime.now(tz=ZONA_HORARIA)
        venta = Venta(
            jornada_id=jornada_id,
            usuario_id=usuario_id,
            fecha_hora=ahora,
            subtotal=subtotal,
            recargo_total=Decimal("0.00"),
            total=subtotal,
            estado=estado,
            es_cambio=es_cambio,
            saldo_a_favor_aplicado=saldo_a_favor,
            anulada_en=ahora if estado == "anulada" else None,
            anulada_por_id=anulada_por_id if estado == "anulada" else None,
            jornada_anulacion_id=jornada_anulacion_id if estado == "anulada" else None,
            items=[
                ItemVenta(
                    codigo_producto=codigo_producto,
                    cantidad=1,
                    precio_unitario=subtotal if subtotal > Decimal("0.00") else Decimal("10000.00"),
                )
            ],
            pagos=[
                Pago(
                    medio_pago=medio,
                    cuotas=3 if medio == "credito_cuotas" else 1,
                    promocion_id=promo_id if medio == "credito_cuotas" else None,
                    recargo=Decimal("0.00"),
                    importe=importe,
                )
                for medio, importe in pagos
            ],
        )
        sesion.add(venta)
        sesion.flush()
        return venta.id

    return persistencia.ejecutar_escritura(_insertar)


def test_cumplimiento_protocolo_caja(
    entorno_caja: tuple[
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Verifica que ServicioCaja cumpla el protocolo GestionCaja en tiempo de ejecucion."""
    servicio_caja, _, _, _, _ = entorno_caja
    assert isinstance(servicio_caja, GestionCaja)


def test_abrir_caja_con_y_sin_monto_inicial_y_extensiones_2a_3a(
    entorno_caja: tuple[
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.3 completo: escenario principal, sin monto inicial (3a), caja ya abierta (2a), validaciones y permisos."""
    servicio_caja, servicio_usuarios, persistencia, admin_id, vendedor_id = (
        entorno_caja
    )

    # Inicialmente no hay caja abierta
    assert servicio_caja.obtener_jornada_abierta(actor_id=vendedor_id) is None
    with pytest.raises(ErrorCajaCerrada):
        servicio_caja.exigir_caja_abierta(actor_id=vendedor_id)

    # Validaciones de datos invalidos al abrir (Garantia minima: no queda caja abierta a medias)
    with pytest.raises(ErrorDatosCajaInvalidos):
        servicio_caja.abrir_caja(
            actor_id=vendedor_id,
            monto_inicial_efectivo=Decimal("-100.00"),
        )
    with pytest.raises(ErrorDatosCajaInvalidos):
        servicio_caja.abrir_caja(
            actor_id=vendedor_id,
            monto_inicial_efectivo=15000.0,  # type: ignore[arg-type]
        )
    assert servicio_caja.obtener_jornada_abierta() is None

    # --- Escenario principal (CU 6.3 pasos 1 a 4): Vendedor abre caja con monto inicial ---
    jornada_1 = servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("25000.00"),
    )
    assert jornada_1.abierta is True
    assert jornada_1.monto_inicial_efectivo == Decimal("25000.00")
    assert jornada_1.usuario_apertura_id == vendedor_id
    assert jornada_1.usuario_cierre_id is None
    assert jornada_1.fecha_apertura.tzinfo == ZONA_HORARIA
    assert jornada_1.fecha_cierre is None
    assert jornada_1.arqueos == ()

    # exigir_caja_abierta devuelve la jornada activa
    vigente = servicio_caja.exigir_caja_abierta(actor_id=vendedor_id)
    assert vigente.id == jornada_1.id

    # --- Extension 2a: Ya hay una caja abierta (o la jornada anterior quedo sin cerrar) ---
    with pytest.raises(ErrorCajaYaAbierta):
        servicio_caja.abrir_caja(
            actor_id=admin_id,
            monto_inicial_efectivo=Decimal("10000.00"),
        )

    with persistencia.sesion_lectura() as sesion:
        jornadas_bd = list(sesion.scalars(select(JornadaCaja)).all())
        assert len(jornadas_bd) == 1

    # Cerramos la primera jornada para probar luego la Extension 3a
    servicio_caja.cerrar_caja(
        {MedioPago.EFECTIVO: Decimal("25000.00")},
        actor_id=vendedor_id,
    )
    assert servicio_caja.obtener_jornada_abierta() is None

    # --- Extension 3a: No se ingresa monto inicial -> queda en Decimal('0.00') ---
    jornada_2 = servicio_caja.abrir_caja(actor_id=admin_id)
    assert jornada_2.abierta is True
    assert jornada_2.monto_inicial_efectivo == Decimal("0.00")
    assert jornada_2.usuario_apertura_id == admin_id

    # Cerramos la segunda jornada y verificamos que un usuario desactivado no puede abrir caja
    servicio_caja.cerrar_caja({}, actor_id=admin_id)
    servicio_usuarios.desactivar_usuario(vendedor_id, actor_id=admin_id)

    with pytest.raises(ErrorAutenticacion):
        servicio_caja.abrir_caja(actor_id=vendedor_id)


def test_cerrar_caja_sin_diferencias_y_con_diferencias_extension_4a(
    entorno_caja: tuple[
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.4: calculo esperado por medio de pago, cierre exacto y cierre con diferencias (Extension 4a)."""
    servicio_caja, _, persistencia, admin_id, vendedor_id = entorno_caja

    # 1. Apertura con $30.000,00 de monto inicial en efectivo
    jornada_1 = servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("30000.00"),
    )

    # Registramos dos ventas y un cambio con distintos medios de pago:
    # Venta 1: $15.000 en efectivo + $20.000 en debito
    _registrar_venta_prueba(
        persistencia,
        jornada_id=jornada_1.id,
        usuario_id=vendedor_id,
        codigo_producto="REM-001%M",
        pagos=[
            ("efectivo", Decimal("15000.00")),
            ("debito", Decimal("20000.00")),
        ],
    )
    # Venta 2: $40.000 en credito_1_pago + $12.500 en qr
    _registrar_venta_prueba(
        persistencia,
        jornada_id=jornada_1.id,
        usuario_id=vendedor_id,
        codigo_producto="PAN-002%40",
        pagos=[
            ("credito_1_pago", Decimal("40000.00")),
            ("qr", Decimal("12500.00")),
        ],
    )
    # Cambio: prenda devuelta con saldo a favor $15.000 y diferencia pagada $8.000 por transferencia + $33.000 en credito_cuotas
    _registrar_venta_prueba(
        persistencia,
        jornada_id=jornada_1.id,
        usuario_id=vendedor_id,
        codigo_producto="CAM-003%L",
        pagos=[
            ("transferencia", Decimal("8000.00")),
            ("credito_cuotas", Decimal("33000.00")),
        ],
        es_cambio=True,
        saldo_a_favor=Decimal("15000.00"),
    )

    # Paso 2: El sistema calcula, por medio de pago, el total esperado de la jornada
    esperados = servicio_caja.calcular_esperado_arqueo(actor_id=vendedor_id)
    assert esperados == {
        MedioPago.EFECTIVO: Decimal("45000.00"),  # 30000 inicial + 15000 venta 1
        MedioPago.DEBITO: Decimal("20000.00"),
        MedioPago.CREDITO_1_PAGO: Decimal("40000.00"),
        MedioPago.CREDITO_CUOTAS: Decimal("33000.00"),
        MedioPago.QR: Decimal("12500.00"),
        MedioPago.TRANSFERENCIA: Decimal("8000.00"),
    }

    # Pasos 3 y 4: El usuario ingresa lo contado y el sistema muestra las diferencias (sin diferencias)
    contados_exactos = {
        MedioPago.EFECTIVO: Decimal("45000.00"),
        MedioPago.DEBITO: Decimal("20000.00"),
        MedioPago.CREDITO_1_PAGO: Decimal("40000.00"),
        MedioPago.CREDITO_CUOTAS: Decimal("33000.00"),
        MedioPago.QR: Decimal("12500.00"),
        MedioPago.TRANSFERENCIA: Decimal("8000.00"),
    }
    previsualizacion = servicio_caja.previsualizar_arqueo(
        contados_exactos,
        actor_id=vendedor_id,
    )
    assert previsualizacion.jornada_id == jornada_1.id
    assert previsualizacion.tiene_diferencias is False
    assert previsualizacion.total_esperado == Decimal("158500.00")
    assert previsualizacion.total_contado == Decimal("158500.00")
    assert previsualizacion.diferencia_total == Decimal("0.00")
    # La previsualizacion no cierra la caja
    assert servicio_caja.obtener_jornada_abierta() is not None

    # Pasos 5 y 6: El usuario confirma el cierre y el sistema cierra la jornada y registra el arqueo
    jornada_1_cerrada = servicio_caja.cerrar_caja(
        contados_exactos,
        actor_id=vendedor_id,
    )
    assert jornada_1_cerrada.abierta is False
    assert jornada_1_cerrada.usuario_cierre_id == vendedor_id
    assert jornada_1_cerrada.fecha_cierre is not None
    assert jornada_1_cerrada.fecha_cierre.tzinfo == ZONA_HORARIA
    assert jornada_1_cerrada.tiene_diferencias is False
    assert len(jornada_1_cerrada.arqueos) == 6
    assert all(a.diferencia == Decimal("0.00") for a in jornada_1_cerrada.arqueos)

    # No se admiten operaciones que exijan caja abierta hasta una nueva apertura
    with pytest.raises(ErrorCajaCerrada):
        servicio_caja.exigir_caja_abierta()
    with pytest.raises(ErrorCajaCerrada):
        servicio_caja.cerrar_caja(contados_exactos, actor_id=vendedor_id)

    # --- Extension 4a: Cierre con diferencias (faltante en efectivo y sobrante en QR) ---
    jornada_2 = servicio_caja.abrir_caja(
        actor_id=admin_id,
        monto_inicial_efectivo=Decimal("20000.00"),
    )
    _registrar_venta_prueba(
        persistencia,
        jornada_id=jornada_2.id,
        usuario_id=admin_id,
        codigo_producto="REM-001%M",
        pagos=[
            ("efectivo", Decimal("10000.00")),
            ("qr", Decimal("8000.00")),
        ],
    )

    contados_con_diferencia = {
        "efectivo": Decimal("29500.00"),  # Esperado 30000.00 -> diferencia -500.00
        "qr": Decimal("8200.00"),  # Esperado 8000.00 -> diferencia +200.00
    }
    prev_dif = servicio_caja.previsualizar_arqueo(
        contados_con_diferencia,
        actor_id=admin_id,
    )
    assert prev_dif.tiene_diferencias is True
    assert prev_dif.diferencia_total == Decimal("-300.00")

    jornada_2_cerrada = servicio_caja.cerrar_caja(
        contados_con_diferencia,
        actor_id=admin_id,
    )
    assert jornada_2_cerrada.abierta is False
    assert jornada_2_cerrada.tiene_diferencias is True

    arqueos_por_medio = {
        a.medio_pago: a for a in jornada_2_cerrada.arqueos
    }
    assert arqueos_por_medio[MedioPago.EFECTIVO].monto_esperado == Decimal("30000.00")
    assert arqueos_por_medio[MedioPago.EFECTIVO].monto_contado == Decimal("29500.00")
    assert arqueos_por_medio[MedioPago.EFECTIVO].diferencia == Decimal("-500.00")

    assert arqueos_por_medio[MedioPago.QR].monto_esperado == Decimal("8000.00")
    assert arqueos_por_medio[MedioPago.QR].monto_contado == Decimal("8200.00")
    assert arqueos_por_medio[MedioPago.QR].diferencia == Decimal("200.00")

    assert arqueos_por_medio[MedioPago.DEBITO].monto_esperado == Decimal("0.00")
    assert arqueos_por_medio[MedioPago.DEBITO].monto_contado == Decimal("0.00")
    assert arqueos_por_medio[MedioPago.DEBITO].diferencia == Decimal("0.00")

    # Verificar que los registros de ArqueoCaja quedaron persistidos en PostgreSQL
    with persistencia.sesion_lectura() as sesion:
        arqueos_bd = list(
            sesion.scalars(
                select(ArqueoCaja).where(ArqueoCaja.jornada_id == jornada_2.id)
            ).all()
        )
        assert len(arqueos_bd) == 5


def test_arqueo_con_anulaciones_en_efectivo_y_medios_electronicos(
    entorno_caja: tuple[
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Verifica el tratamiento de anulaciones en efectivo (no se devuelve efectivo) y en medios electronicos."""
    servicio_caja, _, persistencia, admin_id, vendedor_id = entorno_caja

    # --- Jornada 1 (anterior): se venden $18.000 en efectivo y $24.000 en debito, y se cierra ---
    jornada_anterior = servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("10000.00"),
    )
    venta_ant_efectivo_id = _registrar_venta_prueba(
        persistencia,
        jornada_id=jornada_anterior.id,
        usuario_id=vendedor_id,
        codigo_producto="BUZ-10%L",
        pagos=[("efectivo", Decimal("18000.00"))],
    )
    venta_ant_debito_id = _registrar_venta_prueba(
        persistencia,
        jornada_id=jornada_anterior.id,
        usuario_id=vendedor_id,
        codigo_producto="BUZ-11%M",
        pagos=[("debito", Decimal("24000.00"))],
    )
    servicio_caja.cerrar_caja(
        {
            MedioPago.EFECTIVO: Decimal("28000.00"),
            MedioPago.DEBITO: Decimal("24000.00"),
        },
        actor_id=vendedor_id,
    )

    # --- Jornada 2 (actual): se abre con $15.000 de monto inicial ---
    jornada_actual = servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("15000.00"),
    )

    # 1) Venta completada en efectivo ($12.000) y debito ($50.000)
    _registrar_venta_prueba(
        persistencia,
        jornada_id=jornada_actual.id,
        usuario_id=vendedor_id,
        codigo_producto="REM-20%S",
        pagos=[
            ("efectivo", Decimal("12000.00")),
            ("debito", Decimal("50000.00")),
        ],
    )

    # 2) Venta de la MISMA jornada en efectivo ($9.000) que luego se anula en esta misma jornada:
    #    Como no se devuelve efectivo (CU 6.10), los $9.000 siguen en la caja fisica y se esperan en el arqueo.
    _registrar_venta_prueba(
        persistencia,
        jornada_id=jornada_actual.id,
        usuario_id=vendedor_id,
        codigo_producto="REM-21%M",
        pagos=[("efectivo", Decimal("9000.00"))],
        estado="anulada",
        jornada_anulacion_id=jornada_actual.id,
        anulada_por_id=admin_id,
    )

    # 3) Venta de la MISMA jornada en QR ($14.000) que luego se anula en esta misma jornada:
    #    Suma +14.000 y resta -14.000 -> neto $0.00 esperado en QR.
    _registrar_venta_prueba(
        persistencia,
        jornada_id=jornada_actual.id,
        usuario_id=vendedor_id,
        codigo_producto="REM-22%L",
        pagos=[("qr", Decimal("14000.00"))],
        estado="anulada",
        jornada_anulacion_id=jornada_actual.id,
        anulada_por_id=admin_id,
    )

    # 4) Anulacion en la jornada actual de las dos ventas de la jornada anterior cerrada:
    #    - La de efectivo ($18.000) NO resta efectivo fisico en el arqueo.
    #    - La de debito ($24.000) SI resta de lo esperado en debito en la jornada actual (50000 - 24000 = 26000).
    def _anular_ventas_jornada_anterior(sesion: Session) -> None:
        ahora = datetime.now(tz=ZONA_HORARIA)
        for v_id in (venta_ant_efectivo_id, venta_ant_debito_id):
            v = sesion.get(Venta, v_id)
            assert v is not None
            v.estado = "anulada"
            v.anulada_en = ahora
            v.anulada_por_id = admin_id
            v.jornada_anulacion_id = jornada_actual.id
        sesion.flush()

    persistencia.ejecutar_escritura(_anular_ventas_jornada_anterior)

    esperados = servicio_caja.calcular_esperado_arqueo(actor_id=admin_id)

    # Efectivo esperado: 15000 (inicial) + 12000 (venta completada) + 9000 (venta de hoy anulada sin devolver billetes) = 36000.00
    assert esperados[MedioPago.EFECTIVO] == Decimal("36000.00")
    # Debito esperado: 50000 (venta de hoy) - 24000 (anulacion en hoy de venta de jornada anterior) = 26000.00
    assert esperados[MedioPago.DEBITO] == Decimal("26000.00")
    # QR esperado: 14000 (venta de hoy) - 14000 (anulada hoy) = 0.00
    assert esperados[MedioPago.QR] == Decimal("0.00")


def test_extension_1a_bloqueo_cierre_por_operacion_en_curso_y_garantias_minimas(
    entorno_caja: tuple[
        ServicioCaja,
        ServicioUsuarios,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.4 Extension 1a (venta o cambio en curso bloquea el cierre) y garantias minimas ante errores."""
    servicio_caja, _, _, _, vendedor_id = entorno_caja

    jornada = servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("10000.00"),
    )

    # 1. Bloqueo mediante registrar_inicio_operacion / registrar_fin_operacion
    servicio_caja.registrar_inicio_operacion()
    assert servicio_caja.hay_operacion_en_curso is True

    with pytest.raises(ErrorOperacionEnCurso):
        servicio_caja.previsualizar_arqueo(
            {MedioPago.EFECTIVO: Decimal("10000.00")},
            actor_id=vendedor_id,
        )

    with pytest.raises(ErrorOperacionEnCurso):
        servicio_caja.cerrar_caja(
            {MedioPago.EFECTIVO: Decimal("10000.00")},
            actor_id=vendedor_id,
        )

    # La caja sigue abierta
    assert servicio_caja.obtener_jornada_abierta() is not None

    servicio_caja.registrar_fin_operacion()
    assert servicio_caja.hay_operacion_en_curso is False

    # 2. Bloqueo mediante verificador_operacion_en_curso externo
    venta_activa = True
    servicio_caja.configurar_verificador_operacion_en_curso(lambda: venta_activa)
    assert servicio_caja.hay_operacion_en_curso is True

    with pytest.raises(ErrorOperacionEnCurso):
        servicio_caja.cerrar_caja(
            {MedioPago.EFECTIVO: Decimal("10000.00")},
            actor_id=vendedor_id,
        )

    venta_activa = False
    servicio_caja.configurar_verificador_operacion_en_curso(None)

    # 3. Bloqueo mediante parametro explicito operacion_en_curso=True
    with pytest.raises(ErrorOperacionEnCurso):
        servicio_caja.cerrar_caja(
            {MedioPago.EFECTIVO: Decimal("10000.00")},
            actor_id=vendedor_id,
            operacion_en_curso=True,
        )

    # 4. Garantias minimas ante montos contados o medios de pago invalidos: la caja sigue abierta
    with pytest.raises(ErrorDatosCajaInvalidos):
        servicio_caja.cerrar_caja(
            {MedioPago.EFECTIVO: Decimal("-1.00")},
            actor_id=vendedor_id,
        )

    with pytest.raises(ErrorDatosCajaInvalidos):
        servicio_caja.cerrar_caja(
            {MedioPago.EFECTIVO: 10000.0},  # type: ignore[dict-item]
            actor_id=vendedor_id,
        )

    with pytest.raises(ErrorDatosCajaInvalidos):
        servicio_caja.cerrar_caja(
            {"criptomoneda": Decimal("1000.00")},
            actor_id=vendedor_id,
        )

    with pytest.raises(ErrorDatosCajaInvalidos):
        servicio_caja.cerrar_caja(
            {
                "efectivo": Decimal("10000.00"),
                "EFECTIVO": Decimal("10000.00"),
            },
            actor_id=vendedor_id,
        )

    vigente = servicio_caja.exigir_caja_abierta(actor_id=vendedor_id)
    assert vigente.id == jornada.id
    assert vigente.abierta is True

    # Finalmente, al terminar la operacion y pasar datos validos, la caja cierra correctamente
    cerrada = servicio_caja.cerrar_caja(
        {MedioPago.EFECTIVO: Decimal("10000.00")},
        actor_id=vendedor_id,
    )
    assert cerrada.abierta is False
