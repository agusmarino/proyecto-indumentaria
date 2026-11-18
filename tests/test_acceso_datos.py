"""Pruebas de integracion del componente Acceso a datos contra PostgreSQL en modo local y modo nube."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from acceso_datos import (
    Ajuste,
    ArqueoCaja,
    BaseDeDatosLocal,
    BaseDeDatosNube,
    ColaSincronizacion,
    Comprobante,
    ItemRecepcion,
    ItemVenta,
    JornadaCaja,
    Pago,
    Persistencia,
    Producto,
    Promocion,
    ProveedorBaseDatosLocal,
    ProveedorBaseDatosNube,
    Recepcion,
    ServicioPersistencia,
    Stock,
    Usuario,
    Venta,
    crear_proveedores_desde_configuracion,
    ejecutar_migraciones,
    revertir_migraciones,
    sincronizar_usuarios_base_nube,
)
from configuracion import Configuracion, ModoBaseDatos


@pytest.fixture(scope="module")
def urls_postgresql() -> Iterator[tuple[str, str]]:
    """Provee dos URLs de bases PostgreSQL aisladas (local y nube simulada) para las pruebas."""
    url_env_local = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    url_env_nube = os.getenv("URL_BD_NUBE_PRUEBA", "").strip()
    if url_env_local and url_env_nube:
        yield url_env_local, url_env_nube
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_ind_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55432",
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
            cfg_pg.write("port = 55432\n")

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

        url_admin = f"postgresql+psycopg://postgres@/postgres?host={dir_socket}&port=55432"
        motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
        with motor_admin.connect() as conn:
            conn.execute(text("CREATE DATABASE indumentaria_local_test"))
            conn.execute(text("CREATE DATABASE indumentaria_nube_test"))
        motor_admin.dispose()

        url_local = (
            f"postgresql+psycopg://postgres@/indumentaria_local_test?host={dir_socket}&port=55432"
        )
        url_nube = (
            f"postgresql+psycopg://postgres@/indumentaria_nube_test?host={dir_socket}&port=55432"
        )

        yield url_local, url_nube
    finally:
        if (dir_datos / "postmaster.pid").exists():
            subprocess.run(
                ["pg_ctl", "-D", str(dir_datos), "-m", "immediate", "stop"],
                check=False,
                capture_output=True,
            )
        shutil.rmtree(directorio_temporal, ignore_errors=True)


@pytest.fixture()
def bases_migradas(urls_postgresql: tuple[str, str]) -> Iterator[tuple[str, str]]:
    """Aplica las migraciones de Alembic en ambas bases antes de cada prueba y limpia al finalizar."""
    url_local, url_nube = urls_postgresql
    ejecutar_migraciones(url_local, "head")
    ejecutar_migraciones(url_nube, "head")
    yield url_local, url_nube
    revertir_migraciones(url_local, "base")
    revertir_migraciones(url_nube, "base")


def test_migraciones_crean_todas_las_tablas_del_esquema(
    bases_migradas: tuple[str, str],
) -> None:
    """Verifica que la migracion inicial cree las 14 tablas del esquema en PostgreSQL."""
    url_local, _ = bases_migradas
    proveedor = ProveedorBaseDatosLocal(url_local)
    try:
        inspector = inspect(proveedor.motor)
        tablas_creadas = set(inspector.get_table_names())
        tablas_esperadas = {
            "usuarios",
            "productos",
            "stock",
            "recepciones",
            "items_recepcion",
            "ajustes",
            "jornadas_caja",
            "arqueos_caja",
            "promociones",
            "ventas",
            "items_venta",
            "pagos",
            "comprobantes",
            "cola_sincronizacion",
        }
        assert tablas_esperadas.issubset(tablas_creadas)
    finally:
        proveedor.cerrar()


def test_protocolos_y_creacion_desde_configuracion(
    bases_migradas: tuple[str, str],
) -> None:
    """Verifica que los proveedores y ServicioPersistencia implementen los protocolos UML."""
    url_local, url_nube = bases_migradas

    cfg_local = Configuracion(
        modo_bd=ModoBaseDatos.LOCAL,
        url_bd_local=url_local,
        url_bd_nube=None,
    )
    bd_local, bd_nube = crear_proveedores_desde_configuracion(cfg_local)
    assert isinstance(bd_local, BaseDeDatosLocal)
    assert bd_nube is None

    servicio_local = ServicioPersistencia(modo=cfg_local.modo_bd, bd_local=bd_local)
    assert isinstance(servicio_local, Persistencia)
    assert servicio_local.modo == ModoBaseDatos.LOCAL
    bd_local.cerrar()

    cfg_nube = Configuracion(
        modo_bd=ModoBaseDatos.NUBE,
        url_bd_local=url_local,
        url_bd_nube=url_nube,
    )
    bd_local_2, bd_nube_2 = crear_proveedores_desde_configuracion(cfg_nube)
    assert isinstance(bd_local_2, BaseDeDatosLocal)
    assert isinstance(bd_nube_2, BaseDeDatosNube)

    servicio_nube = ServicioPersistencia(
        modo=cfg_nube.modo_bd, bd_local=bd_local_2, bd_nube=bd_nube_2
    )
    assert isinstance(servicio_nube, Persistencia)
    assert servicio_nube.modo == ModoBaseDatos.NUBE
    bd_local_2.cerrar()
    bd_nube_2.cerrar()


def test_modo_local_lee_y_escribe_solo_en_base_local(
    bases_migradas: tuple[str, str],
) -> None:
    """En modo LOCAL se lee y escribe exclusivamente en BaseDeDatosLocal."""
    url_local, url_nube = bases_migradas
    bd_local = ProveedorBaseDatosLocal(url_local)
    bd_nube = ProveedorBaseDatosNube(url_nube)
    servicio = ServicioPersistencia(modo=ModoBaseDatos.LOCAL, bd_local=bd_local)

    try:
        def _cargar_datos_completos(sesion: Session) -> None:
            admin = Usuario(
                identificador="admin1",
                nombre="Ana Administradora",
                clave_hash="hash_seguro",
                rol="administrador",
                activo=True,
            )
            prod = Producto(
                codigo="REM-NEG-M",
                nombre="Remera Basica Negra",
                categoria="Remeras",
                talle="M",
                precio_compra=Decimal("8500.50"),
                precio_venta=Decimal("17900.00"),
                activo=True,
            )
            stock_prod = Stock(
                codigo_producto="REM-NEG-M",
                cantidad=15,
            )
            sesion.add_all([admin, prod, stock_prod])
            sesion.flush()

            recepcion = Recepcion(
                proveedor="Marca Sur",
                numero_boleta="B-0001-00001234",
                fecha_boleta=date(2026, 10, 15),
                usuario_id=admin.id,
                items=[
                    ItemRecepcion(
                        codigo_producto="REM-NEG-M",
                        cantidad=10,
                    )
                ],
            )
            ajuste = Ajuste(
                codigo_producto="REM-NEG-M",
                cantidad_anterior=0,
                cantidad_nueva=5,
                motivo="Carga inicial",
                es_carga_inicial=True,
                usuario_id=admin.id,
            )
            jornada = JornadaCaja(
                monto_inicial_efectivo=Decimal("25000.00"),
                usuario_apertura_id=admin.id,
                abierta=True,
                arqueos=[
                    ArqueoCaja(
                        medio_pago="efectivo",
                        monto_esperado=Decimal("42900.00"),
                        monto_contado=Decimal("42900.00"),
                        diferencia=Decimal("0.00"),
                    )
                ],
            )
            promo = Promocion(
                nombre="3 cuotas Banco Nacion",
                medio_pago="credito_cuotas",
                cuotas=3,
                porcentaje_recargo=Decimal("15.00"),
                activa=True,
            )
            sesion.add_all([recepcion, ajuste, jornada, promo])
            sesion.flush()

            venta = Venta(
                jornada_id=jornada.id,
                usuario_id=admin.id,
                subtotal=Decimal("17900.00"),
                recargo_total=Decimal("0.00"),
                total=Decimal("17900.00"),
                estado="completada",
                items=[
                    ItemVenta(
                        codigo_producto="REM-NEG-M",
                        cantidad=1,
                        precio_unitario=Decimal("17900.00"),
                    )
                ],
                pagos=[
                    Pago(
                        medio_pago="efectivo",
                        cuotas=1,
                        importe=Decimal("17900.00"),
                    )
                ],
                comprobantes=[
                    Comprobante(
                        tipo_comprobante="factura_b",
                        punto_venta=1,
                        numero_comprobante=101,
                        cae="74123456789012",
                        vencimiento_cae=date(2026, 10, 26),
                        importe_total=Decimal("17900.00"),
                    )
                ],
            )
            sesion.add(venta)

        servicio.ejecutar_escritura(_cargar_datos_completos)

        with servicio.sesion_lectura() as sesion_lectura:
            producto_leido = sesion_lectura.get(Producto, "REM-NEG-M")
            assert producto_leido is not None
            assert producto_leido.precio_venta == Decimal("17900.00")
            assert isinstance(producto_leido.precio_venta, Decimal)
            assert producto_leido.actualizado_en.tzinfo is not None

            stock_leido = sesion_lectura.get(Stock, "REM-NEG-M")
            assert stock_leido is not None
            assert stock_leido.cantidad == 15

            ventas_leidas = list(sesion_lectura.scalars(select(Venta)).all())
            assert len(ventas_leidas) == 1
            assert ventas_leidas[0].total == Decimal("17900.00")

        # La base nube no debe haberse tocado en modo LOCAL
        with bd_nube.crear_sesion() as sesion_nube:
            assert sesion_nube.get(Producto, "REM-NEG-M") is None
    finally:
        bd_local.cerrar()
        bd_nube.cerrar()


def test_modo_nube_doble_escritura_y_lectura_desde_nube(
    bases_migradas: tuple[str, str],
) -> None:
    """En modo NUBE escribe en Supabase y en la base local, y lee desde Supabase."""
    url_local, url_nube = bases_migradas
    bd_local = ProveedorBaseDatosLocal(url_local)
    bd_nube = ProveedorBaseDatosNube(url_nube)
    servicio = ServicioPersistencia(
        modo=ModoBaseDatos.NUBE, bd_local=bd_local, bd_nube=bd_nube
    )

    try:
        vendedor = Usuario(
            identificador="vend1",
            nombre="Juan Vendedor",
            clave_hash="hash_vendedor",
            rol="vendedor",
        )
        producto = Producto(
            codigo="JEAN-AZU-42",
            nombre="Jean Clasico Azul",
            categoria="Pantalones",
            talle="42",
            precio_compra=Decimal("20000.00"),
            precio_venta=Decimal("45000.00"),
        )
        stock = Stock(codigo_producto="JEAN-AZU-42", cantidad=8)

        servicio.guardar_entidades([vendedor, producto, stock])

        # Verificar que se haya escrito en AMBAS bases con identicos datos y UUID
        with bd_nube.crear_sesion() as sesion_nube, bd_local.crear_sesion() as sesion_local:
            usr_nube = sesion_nube.scalar(
                select(Usuario).where(Usuario.identificador == "vend1")
            )
            usr_local = sesion_local.scalar(
                select(Usuario).where(Usuario.identificador == "vend1")
            )
            assert usr_nube is not None and usr_local is not None
            assert usr_nube.id == usr_local.id

            stk_nube = sesion_nube.get(Stock, "JEAN-AZU-42")
            stk_local = sesion_local.get(Stock, "JEAN-AZU-42")
            assert stk_nube is not None and stk_local is not None
            assert stk_nube.cantidad == 8
            assert stk_local.cantidad == 8

        # Verificar que en modo nube sesion_lectura() lee de BaseDeDatosNube
        with bd_nube.crear_sesion() as sesion_nube_directa:
            prod_nube = sesion_nube_directa.get(Producto, "JEAN-AZU-42")
            assert prod_nube is not None
            prod_nube.precio_venta = Decimal("49900.00")
            sesion_nube_directa.commit()

        with servicio.sesion_lectura() as sesion_lectura:
            prod_leido = sesion_lectura.get(Producto, "JEAN-AZU-42")
            assert prod_leido is not None
            assert prod_leido.precio_venta == Decimal("49900.00")
    finally:
        bd_local.cerrar()
        bd_nube.cerrar()


class _ProveedorNubeConectable:
    """Envoltorio de BaseDeDatosNube que permite simular desconexion y reconexion de internet."""

    def __init__(self, proveedor_real: ProveedorBaseDatosNube) -> None:
        self._real = proveedor_real
        self.en_linea: bool = True

    @property
    def motor(self):
        return self._real.motor

    def crear_sesion(self) -> Session:
        if not self.en_linea:
            raise OperationalError("SELECT 1", {}, Exception("Nube desconectada"))
        return self._real.crear_sesion()

    def verificar_conexion(self) -> bool:
        if not self.en_linea:
            return False
        return self._real.verificar_conexion()


def test_modo_nube_tolerancia_caida_y_sincronizacion_posterior(
    bases_migradas: tuple[str, str],
) -> None:
    """Si falla la nube, guarda en BaseDeDatosLocal, encola y sincroniza cuando vuelve la nube."""
    url_local, url_nube = bases_migradas
    bd_local = ProveedorBaseDatosLocal(url_local)
    bd_nube_real = ProveedorBaseDatosNube(url_nube)
    bd_nube_conmutable = _ProveedorNubeConectable(bd_nube_real)

    servicio = ServicioPersistencia(
        modo=ModoBaseDatos.NUBE,
        bd_local=bd_local,
        bd_nube=bd_nube_conmutable,
    )

    try:
        # 1. Simulamos caida de Supabase (sin internet)
        bd_nube_conmutable.en_linea = False

        def _alta_offline(sesion: Session) -> None:
            prod = Producto(
                codigo="CAM-BLA-L",
                nombre="Camisa Blanca",
                categoria="Camisas",
                talle="L",
                precio_compra=Decimal("15000.00"),
                precio_venta=Decimal("32000.00"),
            )
            stk = Stock(codigo_producto="CAM-BLA-L", cantidad=4)
            sesion.add_all([prod, stk])

        servicio.ejecutar_escritura(_alta_offline)

        # 2. En local ya esta guardado y encolado; en la nube todavia no existe
        with bd_local.crear_sesion() as sesion_local:
            assert sesion_local.get(Producto, "CAM-BLA-L") is not None
            pendientes = list(
                sesion_local.scalars(
                    select(ColaSincronizacion).where(
                        ColaSincronizacion.sincronizado.is_(False)
                    )
                ).all()
            )
            assert len(pendientes) == 2

        with bd_nube_real.crear_sesion() as sesion_nube:
            assert sesion_nube.get(Producto, "CAM-BLA-L") is None

        # 3. Mientras la nube sigue caida, sesion_lectura hace fallback a la base local
        with servicio.sesion_lectura() as sesion_lectura_offline:
            prod_offline = sesion_lectura_offline.get(Producto, "CAM-BLA-L")
            assert prod_offline is not None
            assert prod_offline.precio_venta == Decimal("32000.00")

        # 4. Vuelve la conexion con Supabase y sincronizamos la cola pendiente
        bd_nube_conmutable.en_linea = True
        cantidad_sincronizada = servicio.sincronizar_pendientes()
        assert cantidad_sincronizada == 2

        with bd_nube_real.crear_sesion() as sesion_nube:
            prod_sinc = sesion_nube.get(Producto, "CAM-BLA-L")
            stk_sinc = sesion_nube.get(Stock, "CAM-BLA-L")
            assert prod_sinc is not None
            assert prod_sinc.precio_venta == Decimal("32000.00")
            assert stk_sinc is not None
            assert stk_sinc.cantidad == 4

        with bd_local.crear_sesion() as sesion_local:
            pendientes_restantes = list(
                sesion_local.scalars(
                    select(ColaSincronizacion).where(
                        ColaSincronizacion.sincronizado.is_(False)
                    )
                ).all()
            )
            assert len(pendientes_restantes) == 0
    finally:
        bd_local.cerrar()
        bd_nube_real.cerrar()


def test_restricciones_integridad_esquema(bases_migradas: tuple[str, str]) -> None:
    """Verifica que las restricciones CHECK de negocio rechacen datos invalidos en PostgreSQL."""
    url_local, _ = bases_migradas
    bd_local = ProveedorBaseDatosLocal(url_local)
    servicio = ServicioPersistencia(modo=ModoBaseDatos.LOCAL, bd_local=bd_local)

    try:
        with pytest.raises(IntegrityError):
            servicio.guardar_entidades(
                [
                    Usuario(
                        identificador="invalido",
                        nombre="Rol Invalido",
                        clave_hash="123",
                        rol="cajero_inexistente",
                    )
                ]
            )

        with pytest.raises(IntegrityError):
            servicio.guardar_entidades(
                [
                    Producto(
                        codigo="PROD-NEG",
                        nombre="Precio Negativo",
                        categoria="Varios",
                        talle="U",
                        precio_compra=Decimal("100.00"),
                        precio_venta=Decimal("-1.00"),
                    )
                ]
            )
    finally:
        bd_local.cerrar()


def test_sincronizar_usuarios_nube_reasigna_id_con_referencias_fk(
    bases_migradas: tuple[str, str],
) -> None:
    """Verifica que sincronizar_usuarios_base_nube reasigne FKs locales si cambia el UUID del usuario en la nube."""
    import uuid

    url_local, url_nube = bases_migradas
    bd_local = ProveedorBaseDatosLocal(url_local)
    bd_nube = ProveedorBaseDatosNube(url_nube)

    try:
        id_local = uuid.uuid4()
        id_nube = uuid.uuid4()
        with bd_local.crear_sesion() as s_local:
            u_local = Usuario(
                id=id_local,
                identificador="usuario_colision",
                nombre="Nombre Local",
                clave_hash="hash_local",
                rol="vendedor",
                activo=True,
            )
            s_local.add(u_local)
            s_local.flush()
            jornada = JornadaCaja(
                monto_inicial_efectivo=Decimal("1000.00"),
                usuario_apertura_id=id_local,
                abierta=False,
            )
            s_local.add(jornada)
            s_local.commit()
            jornada_id = jornada.id

        with bd_nube.crear_sesion() as s_nube:
            s_nube.add(
                Usuario(
                    id=id_nube,
                    identificador="usuario_colision",
                    nombre="Nombre Nube",
                    clave_hash="hash_nube",
                    rol="administrador",
                    activo=True,
                )
            )
            s_nube.commit()

        sincronizados = sincronizar_usuarios_base_nube(bd_local, bd_nube)
        assert sincronizados == 1

        with bd_local.crear_sesion() as s_local:
            u_act = s_local.scalar(
                select(Usuario).where(Usuario.identificador == "usuario_colision")
            )
            assert u_act is not None
            assert u_act.id == id_nube
            assert u_act.nombre == "Nombre Nube"
            assert u_act.rol == "administrador"
            jornada_act = s_local.get(JornadaCaja, jornada_id)
            assert jornada_act is not None
            assert jornada_act.usuario_apertura_id == id_nube
    finally:
        bd_local.cerrar()
        bd_nube.cerrar()


def test_replica_local_fallida_se_encola_y_recupera(
    bases_migradas: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifica que si falla la replica inmediata nube->local, las instantaneas queden pendientes y se recuperen al reintentar."""
    url_local, url_nube = bases_migradas
    bd_local = ProveedorBaseDatosLocal(url_local)
    bd_nube = ProveedorBaseDatosNube(url_nube)
    servicio = ServicioPersistencia(
        modo=ModoBaseDatos.NUBE, bd_local=bd_local, bd_nube=bd_nube
    )

    try:
        original_aplicar = servicio._aplicar_lote_en_local

        def _fallar_una_vez(_lote: object) -> None:
            raise OperationalError("Fallo transitorio local", None, Exception("disk"))

        monkeypatch.setattr(servicio, "_aplicar_lote_en_local", _fallar_una_vez)

        def _crear_prod(sesion: Session) -> None:
            sesion.add(
                Producto(
                    codigo="REPL-REC-1",
                    nombre="Campera Reconciliada",
                    categoria="Abrigos",
                    talle="L",
                    precio_compra=Decimal("10000.00"),
                    precio_venta=Decimal("22000.00"),
                    activo=True,
                )
            )

        servicio.ejecutar_escritura(_crear_prod)
        assert servicio.tiene_replica_local_pendiente is True

        with bd_local.crear_sesion() as s_local:
            assert s_local.get(Producto, "REPL-REC-1") is None

        monkeypatch.setattr(servicio, "_aplicar_lote_en_local", original_aplicar)
        recuperado = servicio.reintentar_replica_local()
        assert recuperado is True
        assert servicio.tiene_replica_local_pendiente is False

        with bd_local.crear_sesion() as s_local:
            prod_local = s_local.get(Producto, "REPL-REC-1")
            assert prod_local is not None
            assert prod_local.nombre == "Campera Reconciliada"
    finally:
        bd_local.cerrar()
        bd_nube.cerrar()
