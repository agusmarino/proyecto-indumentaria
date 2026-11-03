"""Pruebas de integracion para Catalogo e Importacion de archivos (CU 6.5, 6.6 y 6.7)."""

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
from sqlalchemy.orm import Session

from acceso_datos import (
    Producto,
    ProveedorBaseDatosLocal,
    ServicioPersistencia,
    Stock,
    ejecutar_migraciones,
    revertir_migraciones,
)
from configuracion import ModoBaseDatos
from importacion import (
    AnalizadorArchivosColeccion,
    AnalisisArchivos,
    ErrorFormatoArchivoInvalido,
)
from logica.catalogo import (
    ErrorCodigoProductoDuplicado,
    ErrorDatosProductoInvalidos,
    ErrorProductoNoEncontrado,
    GestionCatalogo,
    ServicioCatalogo,
)
from logica.stock import GestionStock
from logica.usuarios import (
    ErrorPermisoDenegado,
    RolUsuario,
    ServicioUsuarios,
)


class DobleGestionStock:
    """Doble de prueba para la interfaz GestionStock mientras Stock aun no existe."""

    def __init__(self, persistencia: ServicioPersistencia) -> None:
        self._persistencia = persistencia
        self.codigos_puestos_en_cero: list[tuple[str, UUID | None]] = []

    def poner_stock_en_cero(
        self, codigo_producto: str, *, actor_id: UUID | None = None
    ) -> None:
        """Registra la invocacion y asegura que el stock del producto quede en 0."""
        self.codigos_puestos_en_cero.append((codigo_producto, actor_id))

        def _forzar_cero(sesion: Session) -> None:
            stk = sesion.get(Stock, codigo_producto)
            if stk is not None:
                stk.cantidad = 0

        self._persistencia.ejecutar_escritura(_forzar_cero)


@pytest.fixture(scope="module")
def url_postgresql_catalogo() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de Catalogo e Importacion."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_cat_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55434",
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
            cfg_pg.write("port = 55434\n")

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

        url_admin = f"postgresql+psycopg://postgres@/postgres?host={dir_socket}&port=55434"
        motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
        with motor_admin.connect() as conn:
            conn.execute(text("CREATE DATABASE indumentaria_catalogo_test"))
        motor_admin.dispose()

        url_prueba = (
            f"postgresql+psycopg://postgres@/indumentaria_catalogo_test?host={dir_socket}&port=55434"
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
def entorno_catalogo(
    url_postgresql_catalogo: str,
) -> Iterator[
    tuple[
        ServicioCatalogo,
        ServicioUsuarios,
        DobleGestionStock,
        ServicioPersistencia,
        UUID,
        UUID,
    ]
]:
    """Prepara una base migrada con un Administrador y un Vendedor listos para operar."""
    ejecutar_migraciones(url_postgresql_catalogo, "head")
    bd_local = ProveedorBaseDatosLocal(url_postgresql_catalogo)
    persistencia = ServicioPersistencia(modo=ModoBaseDatos.LOCAL, bd_local=bd_local)
    servicio_usuarios = ServicioUsuarios(persistencia=persistencia)
    doble_stock = DobleGestionStock(persistencia=persistencia)
    analizador = AnalizadorArchivosColeccion()
    servicio_catalogo = ServicioCatalogo(
        persistencia=persistencia,
        gestion_usuarios=servicio_usuarios,
        gestion_stock=doble_stock,
        analizador_archivos=analizador,
    )

    admin = servicio_usuarios.crear_usuario(
        identificador="admin",
        nombre="Ana Administradora",
        clave="AdminPass123",
        rol=RolUsuario.ADMINISTRADOR,
    )
    vendedor = servicio_usuarios.crear_usuario(
        identificador="vendedor",
        nombre="Juan Vendedor",
        clave="VentaPass123",
        rol=RolUsuario.VENDEDOR,
        actor_id=admin.id,
    )

    try:
        yield (
            servicio_catalogo,
            servicio_usuarios,
            doble_stock,
            persistencia,
            admin.id,
            vendedor.id,
        )
    finally:
        bd_local.cerrar()
        revertir_migraciones(url_postgresql_catalogo, "base")


def test_cumplimiento_protocolos(
    entorno_catalogo: tuple[
        ServicioCatalogo,
        ServicioUsuarios,
        DobleGestionStock,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Verifica que AnalizadorArchivosColeccion, DobleGestionStock y ServicioCatalogo implementen sus protocolos."""
    servicio_catalogo, _, doble_stock, _, _, _ = entorno_catalogo
    analizador = AnalizadorArchivosColeccion()

    assert isinstance(analizador, AnalisisArchivos)
    assert isinstance(doble_stock, GestionStock)
    assert isinstance(servicio_catalogo, GestionCatalogo)


def test_gestionar_productos_alta_modificacion_desactivacion_y_extensiones(
    entorno_catalogo: tuple[
        ServicioCatalogo,
        ServicioUsuarios,
        DobleGestionStock,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.7 completo: Variantes A (alta), B (modificacion), C (desactivacion), reactivacion y extensiones."""
    servicio_catalogo, _, doble_stock, persistencia, admin_id, vendedor_id = (
        entorno_catalogo
    )

    # --- Variante A: Alta manual con stock inicial 0 ---
    creado = servicio_catalogo.crear_producto(
        codigo="TAB0301%R701",
        nombre="REMERA KID BASICA MC",
        categoria="REMERA",
        talle="01",
        precio_compra=Decimal("8634.53"),
        precio_venta=Decimal("18900.00"),
        actor_id=admin_id,
    )
    assert creado.codigo == "TAB0301%R701"
    assert creado.stock == 0
    assert creado.activo is True
    assert creado.precio_compra == Decimal("8634.53")
    assert creado.precio_venta == Decimal("18900.00")

    # Extension A2a: El codigo ya existe -> se rechaza
    with pytest.raises(ErrorCodigoProductoDuplicado):
        servicio_catalogo.crear_producto(
            codigo="TAB0301%R701",
            nombre="Otra Remera",
            categoria="REMERA",
            talle="01",
            precio_compra=Decimal("1000.00"),
            precio_venta=Decimal("2000.00"),
            actor_id=admin_id,
        )

    # Extension A2b: Datos obligatorios faltantes o precios invalidos (negativos o float)
    with pytest.raises(ErrorDatosProductoInvalidos):
        servicio_catalogo.crear_producto(
            codigo="   ",
            nombre="Invalido",
            categoria="REMERA",
            talle="01",
            precio_compra=Decimal("1000.00"),
            precio_venta=Decimal("2000.00"),
            actor_id=admin_id,
        )

    with pytest.raises(ErrorDatosProductoInvalidos):
        servicio_catalogo.crear_producto(
            codigo="NEG-01",
            nombre="Precio Negativo",
            categoria="REMERA",
            talle="01",
            precio_compra=Decimal("-10.00"),
            precio_venta=Decimal("2000.00"),
            actor_id=admin_id,
        )

    with pytest.raises(ErrorDatosProductoInvalidos):
        servicio_catalogo.crear_producto(
            codigo="FLOAT-01",
            nombre="Precio Float",
            categoria="REMERA",
            talle="01",
            precio_compra=1000.0,  # type: ignore[arg-type]
            precio_venta=Decimal("2000.00"),
            actor_id=admin_id,
        )

    # Simulamos que el producto tiene stock = 12 antes de modificarlo y desactivarlo
    def _cargar_stock_12(sesion: Session) -> None:
        stk = sesion.get(Stock, "TAB0301%R701")
        assert stk is not None
        stk.cantidad = 12

    persistencia.ejecutar_escritura(_cargar_stock_12)

    # --- Variante B: Modificacion de datos y precios (conservando el stock) ---
    modificado = servicio_catalogo.modificar_producto(
        "TAB0301%R701",
        actor_id=admin_id,
        nombre="REMERA KID BASICA MC PREMIUM",
        precio_venta=Decimal("21500.00"),
    )
    assert modificado.nombre == "REMERA KID BASICA MC PREMIUM"
    assert modificado.precio_venta == Decimal("21500.00")
    assert modificado.stock == 12

    # Extension B2a: Datos invalidos en modificacion
    with pytest.raises(ErrorDatosProductoInvalidos):
        servicio_catalogo.modificar_producto(
            "TAB0301%R701",
            actor_id=admin_id,
            precio_venta=Decimal("-5.00"),
        )

    with pytest.raises(ErrorDatosProductoInvalidos):
        servicio_catalogo.modificar_producto(
            "TAB0301%R701",
            actor_id=admin_id,
        )

    # --- Variante C: Desactivacion (desactiva, pone stock en 0 via GestionStock y conserva historial) ---
    desactivado = servicio_catalogo.desactivar_producto(
        "TAB0301%R701",
        actor_id=admin_id,
    )
    assert desactivado.activo is False
    assert desactivado.stock == 0
    assert ("TAB0301%R701", admin_id) in doble_stock.codigos_puestos_en_cero

    # El registro permanece en la base de datos con stock 0
    with persistencia.sesion_lectura() as sesion:
        prod_bd = sesion.get(Producto, "TAB0301%R701")
        stk_bd = sesion.get(Stock, "TAB0301%R701")
        assert prod_bd is not None and prod_bd.activo is False
        assert stk_bd is not None and stk_bd.cantidad == 0

    # El Vendedor ya no lo ve en la consulta ni puede obtenerlo por codigo
    assert servicio_catalogo.consultar_productos(actor_id=vendedor_id) == []
    with pytest.raises(ErrorProductoNoEncontrado):
        servicio_catalogo.obtener_producto("TAB0301%R701", actor_id=vendedor_id)

    # El Administrador puede verlo si pide incluir_desactivados=True
    incluyendo_inactivos = servicio_catalogo.consultar_productos(
        actor_id=admin_id, incluir_desactivados=True
    )
    assert len(incluyendo_inactivos) == 1
    assert incluyendo_inactivos[0].activo is False

    # --- Reactivacion manual ---
    reactivado = servicio_catalogo.reactivar_producto(
        "TAB0301%R701",
        actor_id=admin_id,
    )
    assert reactivado.activo is True
    assert reactivado.stock == 0

    # --- Consulta de Vendedor vs Administrador (CU 6.5) ---
    vista_vendedor = servicio_catalogo.obtener_producto(
        "TAB0301%R701", actor_id=vendedor_id
    )
    assert vista_vendedor.precio_compra is None
    assert vista_vendedor.precio_venta == Decimal("21500.00")

    vista_admin = servicio_catalogo.obtener_producto(
        "TAB0301%R701", actor_id=admin_id
    )
    assert vista_admin.precio_compra == Decimal("8634.53")

    # El Vendedor no tiene permiso para gestionar productos ni importar
    with pytest.raises(ErrorPermisoDenegado):
        servicio_catalogo.crear_producto(
            codigo="PROH-01",
            nombre="Prohibido",
            categoria="REMERA",
            talle="01",
            precio_compra=Decimal("100.00"),
            precio_venta=Decimal("200.00"),
            actor_id=vendedor_id,
        )


def _formatear_linea_ancho_fijo(
    codigo: str,
    descripcion: str,
    precio1: str,
    precio2: str,
    precio3: str | None = None,
    precio4: str | None = None,
    estado: str = "S",
) -> str:
    """Construye una linea de 170 caracteres con el formato exacto de aart-346.txt / aart-339.txt."""
    p3 = precio3 if precio3 is not None else precio1
    p4 = precio4 if precio4 is not None else precio1
    prefijo = f"{codigo:<19}{descripcion:<30}1  1{precio1:>12}{precio2:>12}{p3:>12}{p4:>12}{estado:1}"
    return f"{prefijo:<170}"


def test_importar_coleccion_ancho_fijo_reimportacion_y_extensiones_3a_3b(
    entorno_catalogo: tuple[
        ServicioCatalogo,
        ServicioUsuarios,
        DobleGestionStock,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
    tmp_path: Path,
) -> None:
    """Prueba CU 6.6 con el formato real de ancho fijo (aart-*.txt), salto \\x0c, reimportacion, 3a y 3b."""
    servicio_catalogo, _, _, persistencia, admin_id, _ = entorno_catalogo

    # Pre-cargamos dos productos en el catalogo:
    # 1) TAB0301%R701 activo con stock = 7 (para verificar que al reimportar actualiza precios sin tocar su stock)
    # 2) I26B0401%2C01 desactivado (para verificar Extension 3b: reactivacion al reimportar)
    # 3) PROD-AJENO%0101 que no esta en el archivo (no debe tocarse)
    servicio_catalogo.crear_producto(
        codigo="TAB0301%R701",
        nombre="REMERA KID BASICA VIEJA",
        categoria="REMERA",
        talle="01",
        precio_compra=Decimal("5000.00"),
        precio_venta=Decimal("12000.00"),
        actor_id=admin_id,
    )

    def _fijar_stock_previo(sesion: Session) -> None:
        stk = sesion.get(Stock, "TAB0301%R701")
        assert stk is not None
        stk.cantidad = 7

    persistencia.ejecutar_escritura(_fijar_stock_previo)

    servicio_catalogo.crear_producto(
        codigo="I26B0401%2C01",
        nombre="REMERA KID SKATE",
        categoria="REMERA",
        talle="01",
        precio_compra=Decimal("10000.00"),
        precio_venta=Decimal("20000.00"),
        actor_id=admin_id,
    )
    servicio_catalogo.desactivar_producto("I26B0401%2C01", actor_id=admin_id)

    servicio_catalogo.crear_producto(
        codigo="PROD-AJENO%0101",
        nombre="CAMPERA INVIERNO",
        categoria="CAMPERA",
        talle="01",
        precio_compra=Decimal("30000.00"),
        precio_venta=Decimal("60000.00"),
        actor_id=admin_id,
    )

    # Construimos un archivo de ancho fijo fiel a aart-346.txt / aart-339.txt:
    # - Fila 1: TAB0301%R701 (existente activo -> actualiza precio_venta a 18900.00 y compra a 8634.53)
    # - Fila 2 (separada por salto de pagina \x0c): I26B0401%2C01 (existente desactivado -> se reactiva y actualiza)
    # - Fila 3: TAB0301E%0102 (nuevo con precios en 000000000.00 -> valido, se crea con stock 0)
    # - Fila 4: TCZ3518$1825 (nuevo con separador '$' -> talle '25', categoria 'BOTA')
    # - Fila 5: TCZ88014238% sin variante ni descripcion (como al final de aart-346.txt -> error fila 5, Extension 3a)
    linea_1 = _formatear_linea_ancho_fijo(
        "TAB0301%R701", "REMERA KID BASICA MC", "000018900.00", "000008634.53"
    )
    linea_2 = _formatear_linea_ancho_fijo(
        "I26B0401%2C01", "REMERA KID SKATE", "000026900.00", "000012289.35"
    )
    linea_3 = _formatear_linea_ancho_fijo(
        "TAB0301E%0102", "REMERA KID BASICA MC", "000000000.00", "000000000.00"
    )
    linea_4 = _formatear_linea_ancho_fijo(
        "TCZ3518$1825", "BOTA CUELLO BASIC", "000044900.00", "000020512.71"
    )
    linea_5_invalida = _formatear_linea_ancho_fijo(
        "TCZ88014238%", "", "000000000.00", "000000000.00"
    )

    contenido_archivo = (
        f"{linea_1}\r\n{linea_2}\x0c{linea_3}\n{linea_4}\r\n{linea_5_invalida}\r\n"
    )
    archivo_coleccion = tmp_path / "aart-ejemplo.txt"
    archivo_coleccion.write_text(contenido_archivo, encoding="latin-1")

    resumen = servicio_catalogo.importar_coleccion(
        archivo_coleccion,
        actor_id=admin_id,
    )

    assert resumen.creados == 2
    assert resumen.actualizados == 2
    assert resumen.con_error == 1
    assert len(resumen.errores) == 1
    assert resumen.errores[0].numero_fila == 5
    assert resumen.errores[0].codigo_crudo == "TCZ88014238%"

    # Verificar que TAB0301%R701 actualizo nombre y precios pero conservo su stock = 7
    prod_actualizado = servicio_catalogo.obtener_producto(
        "TAB0301%R701", actor_id=admin_id
    )
    assert prod_actualizado.nombre == "REMERA KID BASICA MC"
    assert prod_actualizado.precio_venta == Decimal("18900.00")
    assert prod_actualizado.precio_compra == Decimal("8634.53")
    assert prod_actualizado.talle == "01"
    assert prod_actualizado.stock == 7

    # Verificar Extension 3b: I26B0401%2C01 estaba desactivado y fue reactivado con los nuevos precios
    prod_reactivado = servicio_catalogo.obtener_producto(
        "I26B0401%2C01", actor_id=admin_id
    )
    assert prod_reactivado.activo is True
    assert prod_reactivado.precio_venta == Decimal("26900.00")
    assert prod_reactivado.precio_compra == Decimal("12289.35")
    assert prod_reactivado.stock == 0

    # Verificar los nuevos productos creados (con stock 0 y talle/categoria extraidos)
    prod_bota = servicio_catalogo.obtener_producto("TCZ3518$1825", actor_id=admin_id)
    assert prod_bota.nombre == "BOTA CUELLO BASIC"
    assert prod_bota.categoria == "BOTA"
    assert prod_bota.talle == "25"
    assert prod_bota.precio_venta == Decimal("44900.00")
    assert prod_bota.precio_compra == Decimal("20512.71")
    assert prod_bota.stock == 0

    prod_precio_cero = servicio_catalogo.obtener_producto(
        "TAB0301E%0102", actor_id=admin_id
    )
    assert prod_precio_cero.precio_venta == Decimal("0.00")
    assert prod_precio_cero.talle == "02"

    # Verificar que el producto que no venia en el archivo no fue modificado
    prod_ajeno = servicio_catalogo.obtener_producto(
        "PROD-AJENO%0101", actor_id=admin_id
    )
    assert prod_ajeno.precio_venta == Decimal("60000.00")


def test_importar_coleccion_csv_y_extension_2a_archivo_invalido(
    entorno_catalogo: tuple[
        ServicioCatalogo,
        ServicioUsuarios,
        DobleGestionStock,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
    tmp_path: Path,
) -> None:
    """Prueba la importacion desde CSV valido y el rechazo total ante archivos invalidos (Extension 2a)."""
    servicio_catalogo, _, _, persistencia, admin_id, _ = entorno_catalogo

    # 1. Importacion desde CSV valido con una fila erronea (Extension 3a)
    archivo_csv = tmp_path / "coleccion.csv"
    archivo_csv.write_text(
        "codigo;nombre;categoria;talle;precio_compra;precio_venta\n"
        "JEAN-01%40;JEAN CLASICO;PANTALONES;40;15000.00;32000.00\n"
        "JEAN-01%42;JEAN CLASICO;PANTALONES;42;-100.00;32000.00\n",
        encoding="utf-8",
    )

    resumen_csv = servicio_catalogo.importar_coleccion(
        archivo_csv,
        actor_id=admin_id,
    )
    assert resumen_csv.creados == 1
    assert resumen_csv.actualizados == 0
    assert resumen_csv.con_error == 1

    # 2. Extension 2a: Archivo con formato invalido o columnas faltantes -> se rechaza sin modificar nada
    archivo_corrupto = tmp_path / "corrupto.txt"
    archivo_corrupto.write_text(
        "Este archivo no es ni ancho fijo de 170 chars ni CSV valido\n",
        encoding="utf-8",
    )
    with pytest.raises(ErrorFormatoArchivoInvalido):
        servicio_catalogo.importar_coleccion(archivo_corrupto, actor_id=admin_id)

    archivo_csv_incompleto = tmp_path / "incompleto.csv"
    archivo_csv_incompleto.write_text(
        "codigo,nombre,precio_venta\nJEAN-99,JEAN ROTO,10000.00\n",
        encoding="utf-8",
    )
    with pytest.raises(ErrorFormatoArchivoInvalido):
        servicio_catalogo.importar_coleccion(archivo_csv_incompleto, actor_id=admin_id)

    archivo_vacio = tmp_path / "vacio.txt"
    archivo_vacio.write_text("   \n  ", encoding="utf-8")
    with pytest.raises(ErrorFormatoArchivoInvalido):
        servicio_catalogo.importar_coleccion(archivo_vacio, actor_id=admin_id)

    with pytest.raises(ErrorFormatoArchivoInvalido):
        servicio_catalogo.importar_coleccion(
            tmp_path / "no_existe.txt", actor_id=admin_id
        )

    # Garantias minimas de 2a: el catalogo sigue teniendo exactamente el unico producto del paso 1
    with persistencia.sesion_lectura() as sesion:
        todos = list(sesion.scalars(select(Producto)).all())
        assert [p.codigo for p in todos] == ["JEAN-01%40"]


def test_importar_coleccion_txt_tabulado_y_sinonimos(
    entorno_catalogo: tuple[
        ServicioCatalogo,
        ServicioUsuarios,
        DobleGestionStock,
        ServicioPersistencia,
        UUID,
        UUID,
    ],
    tmp_path: Path,
) -> None:
    """Prueba que se acepten archivos .txt delimitados por tabulaciones (TSV) con sinonimos de columnas."""
    servicio_catalogo, _, _, persistencia, admin_id, _ = entorno_catalogo

    archivo_txt_tab = tmp_path / "catalogo_proveedor.txt"
    archivo_txt_tab.write_text(
        "Código\tDescripción\tTalla\tCosto\tPrecio\n"
        "POL-01%M\tPOLERA LANA CUELLO ALTO\tM\t12000.00\t28000.00\n"
        "POL-01%L\tPOLERA LANA CUELLO ALTO\tL\t12000.00\t28000.00\n",
        encoding="utf-8",
    )

    resumen = servicio_catalogo.importar_coleccion(
        archivo_txt_tab,
        actor_id=admin_id,
        categoria_por_defecto="Tejidos",
    )

    assert resumen.creados == 2
    assert resumen.actualizados == 0
    assert resumen.con_error == 0

    prod_m = servicio_catalogo.obtener_producto("POL-01%M", actor_id=admin_id)
    assert prod_m.nombre == "POLERA LANA CUELLO ALTO"
    assert prod_m.categoria == "Tejidos"
    assert prod_m.talle == "M"
    assert prod_m.precio_compra == Decimal("12000.00")
    assert prod_m.precio_venta == Decimal("28000.00")
