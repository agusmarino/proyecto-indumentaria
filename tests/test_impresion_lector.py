"""Pruebas de integracion para la Etapa 12: Impresion termica (ESC/POS 80 mm) y Lector de codigos de barras (HID)."""

from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
from uuid import uuid4

from PySide6.QtWidgets import QApplication
import pytest
from sqlalchemy import create_engine, text

from acceso_datos import (
    ProveedorBaseDatosLocal,
    ServicioPersistencia,
    ejecutar_migraciones,
    revertir_migraciones,
)
from configuracion import (
    ModoBaseDatos,
    ModoImpresion,
    ZONA_HORARIA,
    cargar_configuracion,
)
from importacion import AnalizadorArchivosColeccion
from integracion_arca import TipoComprobanteFiscal
from logica.caja import MedioPago, ServicioCaja
from logica.catalogo import ServicioCatalogo
from logica.informes import ServicioInformes
from logica.stock import ServicioStock
from logica.usuarios import RolUsuario, ServicioUsuarios
from logica.ventas import (
    ANCHO_TERMICO_80MM,
    DatosComercioImpresion,
    DatosComprobanteVenta,
    DatosItemVenta,
    DatosPagoVenta,
    DatosVenta,
    DispositivoEscpos,
    DobleEmisionComprobantes,
    DobleImpresion,
    ErrorImpresionComprobante,
    FormateadorComprobanteTermico,
    ImpresoraTermicaEscpos,
    Impresion,
    ServicioVentas,
    TipoComprobanteVenta,
    crear_dispositivo_red_escpos,
    crear_dispositivo_usb_escpos,
    crear_proveedor_impresion_desde_configuracion,
)
from ui import (
    ContextoServiciosUI,
    PantallaAjustarStock,
    PantallaAnularVenta,
    PantallaConsultarCatalogo,
    PantallaRealizarCambio,
    PantallaRealizarVenta,
    PantallaRegistrarRecepcion,
    normalizar_codigo_lector,
)


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Inicializa QApplication en modo headless (offscreen) para pruebas de lector HID en UI."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instancia = QApplication.instance()
    if isinstance(instancia, QApplication):
        return instancia
    return QApplication([])


class DispositivoEscposMemoria:
    """Dispositivo ESC/POS en memoria que registra los bloques de texto y cortes enviados."""

    def __init__(self) -> None:
        self.textos_enviados: list[str] = []
        self.cortes_realizados: int = 0
        self.cerrado_veces: int = 0
        self.fallar_al_escribir: bool = False

    def text(self, txt: str) -> None:
        if self.fallar_al_escribir:
            raise OSError("Error USB simulado al enviar bytes ESC/POS")
        self.textos_enviados.append(txt)

    def cut(self) -> None:
        if self.fallar_al_escribir:
            raise OSError("Error USB simulado al cortar papel")
        self.cortes_realizados += 1

    def close(self) -> None:
        self.cerrado_veces += 1


@pytest.fixture(scope="module")
def url_postgresql_impresion() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de Impresion y Lector."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_prn_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55442",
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
            cfg_pg.write("port = 55442\n")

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
            f"postgresql+psycopg://postgres@/postgres?host={dir_socket}&port=55442"
        )
        motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
        with motor_admin.connect() as conn:
            conn.execute(text("CREATE DATABASE indumentaria_impresion_test"))
        motor_admin.dispose()

        url_prueba = (
            f"postgresql+psycopg://postgres@/indumentaria_impresion_test?host={dir_socket}&port=55442"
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


# =============================================================================
# 1. Configuracion, protocolos y adaptador python-escpos
# =============================================================================


def test_configuracion_datos_comercio_e_impresora_usb(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verifica la lectura de los datos del comercio y parametros USB en Configuracion."""
    env_vacio = tmp_path / ".env.prn"
    env_vacio.write_text("", encoding="utf-8")

    monkeypatch.setenv("MODO_BD", "local")
    monkeypatch.setenv("URL_BD_LOCAL", "postgresql+psycopg://localhost/indumentaria")
    monkeypatch.setenv("COMERCIO_NOMBRE", "MODA SUR")
    monkeypatch.setenv("COMERCIO_RAZON_SOCIAL", "Moda Sur S.A.")
    monkeypatch.setenv("COMERCIO_CUIT", "30-71234567-9")
    monkeypatch.setenv("COMERCIO_DOMICILIO", "Av. Santa Fe 1234, CABA")
    monkeypatch.setenv("COMERCIO_CONDICION_IVA", "IVA Responsable Inscripto")
    monkeypatch.setenv("COMERCIO_LEYENDA_PIE", "Cambios dentro de los 30 dias")
    monkeypatch.setenv("IMPRESORA_USB_ID_VENDOR", "0x04b8")
    monkeypatch.setenv("IMPRESORA_USB_ID_PRODUCT", "0x0e15")
    monkeypatch.setenv("IMPRESORA_USB_IN_EP", "0x81")
    monkeypatch.setenv("IMPRESORA_USB_OUT_EP", "0x02")
    monkeypatch.setenv("IMPRESORA_ANCHO_COLUMNAS", "48")

    cfg = cargar_configuracion(ruta_env=env_vacio)
    assert cfg.comercio_nombre == "MODA SUR"
    assert cfg.comercio_razon_social == "Moda Sur S.A."
    assert cfg.comercio_cuit == "30-71234567-9"
    assert cfg.comercio_domicilio == "Av. Santa Fe 1234, CABA"
    assert cfg.comercio_condicion_iva == "IVA Responsable Inscripto"
    assert cfg.comercio_leyenda_pie == "Cambios dentro de los 30 dias"
    assert cfg.impresora_usb_id_vendor == 0x04B8
    assert cfg.impresora_usb_id_product == 0x0E15
    assert cfg.impresora_usb_in_ep == 0x81
    assert cfg.impresora_usb_out_ep == 0x02
    assert cfg.impresora_ancho_columnas == 48

    datos_comercio = DatosComercioImpresion.desde_configuracion(cfg)
    assert datos_comercio.nombre_comercio == "MODA SUR"
    assert datos_comercio.cuit == "30-71234567-9"
    assert datos_comercio.ancho_columnas == 48

    # Validacion de errores ante valores invalidos
    monkeypatch.setenv("IMPRESORA_USB_ID_VENDOR", "no_es_hex")
    with pytest.raises(ValueError, match="IMPRESORA_USB_ID_VENDOR"):
        cargar_configuracion(ruta_env=env_vacio)

    monkeypatch.setenv("IMPRESORA_USB_ID_VENDOR", "0x04b8")
    monkeypatch.setenv("IMPRESORA_ANCHO_COLUMNAS", "16")
    with pytest.raises(ValueError, match="IMPRESORA_ANCHO_COLUMNAS"):
        cargar_configuracion(ruta_env=env_vacio)


def test_adaptador_crear_dispositivo_usb_escpos_y_protocolos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifica el cumplimiento de protocolos y el adaptador perezoso hacia escpos.printer.Usb."""
    disp_memoria = DispositivoEscposMemoria()
    assert isinstance(disp_memoria, DispositivoEscpos)

    impresora = ImpresoraTermicaEscpos(fabrica_dispositivo=lambda: disp_memoria)
    doble = DobleImpresion()
    assert isinstance(impresora, Impresion)
    assert isinstance(doble, Impresion)

    # Si no se configuran id_vendor o id_product, lanza ErrorImpresionComprobante
    with pytest.raises(
        ErrorImpresionComprobante, match="IMPRESORA_USB_ID_VENDOR"
    ):
        crear_dispositivo_usb_escpos(id_vendor=None, id_product=0x0E15)

    # Simular escpos.printer.Usb para verificar que se pasan los parametros USB correctamente
    llamadas_usb: list[dict[str, object]] = []
    backend_falso = object()

    class UsbFalso:
        def __init__(
            self,
            idVendor: int,
            idProduct: int,
            in_ep: int = 0x82,
            out_ep: int = 0x01,
            usb_args: dict[str, object] | None = None,
        ) -> None:
            llamadas_usb.append(
                {
                    "idVendor": idVendor,
                    "idProduct": idProduct,
                    "in_ep": in_ep,
                    "out_ep": out_ep,
                    "usb_args": usb_args,
                }
            )

        def text(self, txt: str) -> None:
            pass

        def cut(self) -> None:
            pass

        def close(self) -> None:
            pass

    modulo_falso = types.ModuleType("escpos.printer")
    modulo_falso.Usb = UsbFalso
    monkeypatch.setitem(sys.modules, "escpos.printer", modulo_falso)
    monkeypatch.setattr(
        "logica.ventas.impresion._obtener_backend_usb_libusb1",
        lambda: backend_falso,
    )

    dispositivo = crear_dispositivo_usb_escpos(
        id_vendor=0x04B8,
        id_product=0x0E15,
        in_ep=0x82,
        out_ep=0x01,
    )
    assert isinstance(dispositivo, DispositivoEscpos)
    assert llamadas_usb == [
        {
            "idVendor": 0x04B8,
            "idProduct": 0x0E15,
            "in_ep": 0x82,
            "out_ep": 0x01,
            "usb_args": {"backend": backend_falso},
        }
    ]

    # Mensaje claro cuando pyusb informa "No backend available"
    class UsbSinBackend(UsbFalso):
        def __init__(self, **_kwargs: object) -> None:
            raise RuntimeError("No backend available")

    modulo_sin_backend = types.ModuleType("escpos.printer")
    modulo_sin_backend.Usb = UsbSinBackend
    monkeypatch.setitem(sys.modules, "escpos.printer", modulo_sin_backend)
    with pytest.raises(ErrorImpresionComprobante, match="libusb-1.0.dll"):
        crear_dispositivo_usb_escpos(id_vendor=0x0483, id_product=0x5720)


def test_configuracion_y_adaptador_impresora_red(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verifica la carga de impresora de red, el adaptador Network y la seleccion de modo."""
    env_vacio = tmp_path / ".env.red"
    env_vacio.write_text("", encoding="utf-8")

    monkeypatch.setenv("MODO_BD", "local")
    monkeypatch.setenv("URL_BD_LOCAL", "postgresql+psycopg://localhost/indumentaria")
    monkeypatch.setenv("IMPRESORA_MODO", "red")
    monkeypatch.setenv("IMPRESORA_RED_HOST", "192.168.1.55")
    monkeypatch.setenv("IMPRESORA_RED_PUERTO", "9100")
    monkeypatch.setenv("IMPRESORA_RED_TIMEOUT", "3.5")
    monkeypatch.setenv("IMPRESORA_USB_ID_VENDOR", "0x04b8")
    monkeypatch.setenv("IMPRESORA_USB_ID_PRODUCT", "0x0e15")

    cfg_red = cargar_configuracion(ruta_env=env_vacio)
    assert cfg_red.impresora_modo == ModoImpresion.RED
    assert cfg_red.impresora_red_host == "192.168.1.55"
    assert cfg_red.impresora_red_puerto == 9100
    assert cfg_red.impresora_red_timeout == 3.5

    proveedor_red = crear_proveedor_impresion_desde_configuracion(cfg_red)
    assert isinstance(proveedor_red, ImpresoraTermicaEscpos)

    # Si IMPRESORA_MODO es simulacion, aunque existan datos USB o red devuelve DobleImpresion
    monkeypatch.setenv("IMPRESORA_MODO", "simulacion")
    cfg_sim = cargar_configuracion(ruta_env=env_vacio)
    assert cfg_sim.impresora_modo == ModoImpresion.SIMULACION
    assert isinstance(
        crear_proveedor_impresion_desde_configuracion(cfg_sim), DobleImpresion
    )

    # Validacion de errores en configuracion de red
    monkeypatch.setenv("IMPRESORA_MODO", "invalido")
    with pytest.raises(ValueError, match="IMPRESORA_MODO|Modo de impresion"):
        cargar_configuracion(ruta_env=env_vacio)

    monkeypatch.setenv("IMPRESORA_MODO", "red")
    monkeypatch.setenv("IMPRESORA_RED_PUERTO", "70000")
    with pytest.raises(ValueError, match="IMPRESORA_RED_PUERTO"):
        cargar_configuracion(ruta_env=env_vacio)

    monkeypatch.setenv("IMPRESORA_RED_PUERTO", "9100")

    # Validacion de errores en crear_dispositivo_red_escpos
    with pytest.raises(ErrorImpresionComprobante, match="IMPRESORA_RED_HOST"):
        crear_dispositivo_red_escpos(host="")

    with pytest.raises(ErrorImpresionComprobante, match="Puerto"):
        crear_dispositivo_red_escpos(host="192.168.1.55", port=0)

    # Simular escpos.printer.Network
    llamadas_red: list[dict[str, object]] = []

    class NetworkFalso:
        def __init__(
            self,
            host: str = "",
            port: int = 9100,
            timeout: float = 60,
        ) -> None:
            llamadas_red.append({"host": host, "port": port, "timeout": timeout})

        def open(self) -> None:
            pass

        def text(self, txt: str) -> None:
            pass

        def cut(self) -> None:
            pass

        def close(self) -> None:
            pass

    modulo_falso = types.ModuleType("escpos.printer")
    modulo_falso.Network = NetworkFalso  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "escpos.printer", modulo_falso)

    dispositivo = crear_dispositivo_red_escpos(
        host="192.168.1.55",
        port=9100,
        timeout=3.5,
    )
    assert isinstance(dispositivo, DispositivoEscpos)
    assert llamadas_red == [
        {"host": "192.168.1.55", "port": 9100, "timeout": 3.5}
    ]


# =============================================================================
# 2. Formateo de comprobantes termicos en 80 mm (48 columnas)
# =============================================================================


def test_formateador_termico_80mm_ticket_factura_b_y_nota_credito_b() -> None:
    """Verifica el formato de 48 columnas para Ticket no fiscal, Factura B y Nota de Credito B."""
    import base64
    import json
    from logica.ventas.impresion import URL_QR_ARCA, generar_url_qr_arca

    datos_comercio = DatosComercioImpresion(
        nombre_comercio="BOUTIQUE PALERMO",
        razon_social="Boutique Palermo S.R.L.",
        cuit="30-70999888-7",
        domicilio="Honduras 4800, CABA",
        condicion_iva="IVA Responsable Inscripto",
        leyenda_pie="Gracias por elegirnos - Cambios dentro de los 15 dias con etiqueta",
        ancho_columnas=ANCHO_TERMICO_80MM,
        ingresos_brutos="901-709998-8",
        inicio_actividades="01/03/2020",
    )
    formateador = FormateadorComprobanteTermico(datos_comercio)
    assert formateador.ancho_columnas == 48

    instante = datetime(2026, 10, 25, 19, 30, 0, tzinfo=ZONA_HORARIA)
    venta_id = uuid4()
    jornada_id = uuid4()
    usuario_id = uuid4()

    item_1 = DatosItemVenta(
        id=uuid4(),
        codigo_producto="REM-BAS-M",
        nombre="Remera Basica Algodon Peinado",
        talle="M",
        cantidad=2,
        precio_lista=Decimal("15000.00"),
        precio_unitario=Decimal("13500.00"),
        subtotal=Decimal("27000.00"),
    )
    pago_1 = DatosPagoVenta(
        id=uuid4(),
        medio_pago=MedioPago.EFECTIVO,
        importe=Decimal("17000.00"),
    )
    pago_2 = DatosPagoVenta(
        id=uuid4(),
        medio_pago=MedioPago.QR,
        importe=Decimal("10000.00"),
    )

    # 1. Ticket no fiscal
    comp_ticket = DatosComprobanteVenta(
        id=uuid4(),
        venta_id=venta_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
        punto_venta=None,
        numero_comprobante=42,
        cae=None,
        vencimiento_cae=None,
        importe_total=Decimal("27000.00"),
        emitido_en=instante,
    )
    venta_ticket = DatosVenta(
        id=venta_id,
        jornada_id=jornada_id,
        usuario_id=usuario_id,
        fecha_hora=instante,
        subtotal_lista=Decimal("30000.00"),
        descuento_total=Decimal("3000.00"),
        subtotal=Decimal("27000.00"),
        recargo_total=Decimal("0.00"),
        total=Decimal("27000.00"),
        estado="completada",
        items=(item_1,),
        pagos=(pago_1, pago_2),
        comprobante=comp_ticket,
    )

    impreso_ticket = formateador.formatear(comp_ticket, venta_ticket)
    assert impreso_ticket.tipo_comprobante == "ticket_no_fiscal"
    assert all(len(linea) <= 48 for linea in impreso_ticket.lineas)
    assert "BOUTIQUE PALERMO" in impreso_ticket.texto
    assert "TICKET NO FISCAL" in impreso_ticket.texto
    assert "DOCUMENTO NO VALIDO COMO FACTURA" in impreso_ticket.texto
    assert "00000042" in impreso_ticket.texto
    assert "REM-BAS-M" in impreso_ticket.texto
    assert "$27000.00" in impreso_ticket.texto
    assert "-$3000.00" in impreso_ticket.texto
    assert "Efectivo" in impreso_ticket.texto
    assert "QR" in impreso_ticket.texto
    assert impreso_ticket.qr_url is None
    assert "Ley 27.743" not in impreso_ticket.texto

    # 2. Factura B (con receptor DNI identificado, IIBB, Inicio Actividades, Ley 27.743 y QR RG 4892)
    comp_factura = DatosComprobanteVenta(
        id=uuid4(),
        venta_id=venta_id,
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        punto_venta=1,
        numero_comprobante=105,
        cae="74399001234567",
        vencimiento_cae=date(2026, 11, 4),
        importe_total=Decimal("27000.00"),
        emitido_en=instante,
        doc_tipo_receptor=96,
        doc_nro_receptor=35123456,
    )
    impreso_factura = formateador.formatear(comp_factura, venta_ticket)
    assert impreso_factura.tipo_comprobante == "factura_b"
    assert all(len(linea) <= 48 for linea in impreso_factura.lineas)
    assert "FACTURA B - COD. 006" in impreso_factura.texto
    assert "Boutique Palermo S.R.L." in impreso_factura.texto
    assert "30-70999888-7" in impreso_factura.texto
    assert "Ing. Brutos:" in impreso_factura.texto
    assert "901-709998-8" in impreso_factura.texto
    assert "INICIO DE ACTIVIDADES:" in impreso_factura.texto
    assert "01/03/2020" in impreso_factura.texto
    assert "IVA Responsable Inscripto" in impreso_factura.texto
    assert "00001-00000105" in impreso_factura.texto
    assert "A CONSUMIDOR FINAL" in impreso_factura.texto
    assert "DNI:" in impreso_factura.texto
    assert "35123456" in impreso_factura.texto
    assert "Régimen de Transparencia Fiscal al Consumidor" in impreso_factura.texto
    assert "(Ley 27.743)" in impreso_factura.texto
    assert "IVA Contenido:" in impreso_factura.texto
    assert "$4685.95" in impreso_factura.texto
    assert "Otros Impuestos Nacionales Indirectos:" in impreso_factura.texto
    assert "$0.00" in impreso_factura.texto
    assert "74399001234567" in impreso_factura.texto
    assert "04/11/2026" in impreso_factura.texto
    assert impreso_factura.qr_url is not None
    assert impreso_factura.qr_url.startswith(f"{URL_QR_ARCA}?p=")
    payload_b64 = impreso_factura.qr_url.split("?p=", 1)[1]
    payload_qr = json.loads(base64.b64decode(payload_b64).decode("utf-8"))
    assert payload_qr == {
        "ver": 1,
        "fecha": "2026-10-25",
        "cuit": 30709998887,
        "ptoVta": 1,
        "tipoCmp": 6,
        "nroCmp": 105,
        "importe": 27000.0,
        "moneda": "PES",
        "ctz": 1,
        "tipoDocRec": 96,
        "nroDocRec": 35123456,
        "tipoCodAut": "E",
        "codAut": 74399001234567,
    }

    # 3. Nota de Credito B (Consumidor Final sin identificar)
    comp_nc = DatosComprobanteVenta(
        id=uuid4(),
        venta_id=venta_id,
        tipo_comprobante=TipoComprobanteFiscal.NOTA_CREDITO_B.value,
        punto_venta=1,
        numero_comprobante=12,
        cae="74399007654321",
        vencimiento_cae=date(2026, 11, 4),
        importe_total=Decimal("13500.00"),
        emitido_en=instante,
        comprobante_asociado_id=comp_factura.id,
    )
    impreso_nc = formateador.formatear(comp_nc, venta_ticket)
    assert impreso_nc.tipo_comprobante == "nota_credito_b"
    assert all(len(linea) <= 48 for linea in impreso_nc.lineas)
    assert "NOTA DE CREDITO B - COD. 008" in impreso_nc.texto
    assert "00001-00000012" in impreso_nc.texto
    assert "Ing. Brutos:" in impreso_nc.texto
    assert "INICIO DE ACTIVIDADES:" in impreso_nc.texto
    assert "A CONSUMIDOR FINAL" in impreso_nc.texto
    assert "Ley 27.743" in impreso_nc.texto
    assert "$2342.98" in impreso_nc.texto
    assert "74399007654321" in impreso_nc.texto
    assert "$13500.00" in impreso_nc.texto
    assert impreso_nc.qr_url is not None
    nc_b64 = impreso_nc.qr_url.split("?p=", 1)[1]
    nc_qr = json.loads(base64.b64decode(nc_b64).decode("utf-8"))
    assert nc_qr["tipoCmp"] == 8
    assert nc_qr["nroCmp"] == 12
    assert nc_qr["tipoDocRec"] == 99
    assert nc_qr["nroDocRec"] == 0
    assert nc_qr["codAut"] == 74399007654321

    # Sin CUIT valido o sin CAE no se genera URL de QR
    assert generar_url_qr_arca(DatosComercioImpresion(cuit="invalido"), comp_factura) is None
    assert generar_url_qr_arca(datos_comercio, comp_ticket) is None


# =============================================================================
# 3. Cableado en ServicioVentas: Ticket no fiscal, Factura B, Nota de Credito B,
#    tolerancia a fallas de impresora y reimpresion
# =============================================================================


def test_impresion_comprobantes_en_venta_cambio_anulacion_y_reimpresion(
    url_postgresql_impresion: str,
) -> None:
    """Verifica criterios de aceptacion en Ventas:
    - Comprobantes impresos para Ticket no fiscal, Factura B y Nota de Credito B (en cambio y en anulacion).
    - Si la impresora falla al confirmar venta/cambio/anulacion, no se revierte la operacion ni el CAE.
    - Permite reimprimir el comprobante principal o la Nota de Credito B posteriormente.
    """
    ejecutar_migraciones(url_postgresql_impresion, "head")
    bd_local = ProveedorBaseDatosLocal(url_postgresql_impresion)
    persistencia = ServicioPersistencia(
        modo=ModoBaseDatos.LOCAL, bd_local=bd_local
    )

    try:
        servicio_usuarios = ServicioUsuarios(persistencia=persistencia)
        servicio_stock = ServicioStock(
            persistencia=persistencia,
            gestion_usuarios=servicio_usuarios,
        )
        servicio_catalogo = ServicioCatalogo(
            persistencia=persistencia,
            gestion_usuarios=servicio_usuarios,
            gestion_stock=servicio_stock,
            analizador_archivos=AnalizadorArchivosColeccion(),
        )
        servicio_stock.configurar_catalogo(servicio_catalogo)
        servicio_caja = ServicioCaja(
            persistencia=persistencia,
            gestion_usuarios=servicio_usuarios,
        )

        dispositivo_escpos = DispositivoEscposMemoria()
        impresora_termica = ImpresoraTermicaEscpos(
            datos_comercio=DatosComercioImpresion(
                nombre_comercio="TIENDA CENTRAL",
                cuit="30-71112223-4",
            ),
            fabrica_dispositivo=lambda: dispositivo_escpos,
        )
        doble_arca = DobleEmisionComprobantes()

        servicio_ventas = ServicioVentas(
            persistencia=persistencia,
            gestion_usuarios=servicio_usuarios,
            gestion_catalogo=servicio_catalogo,
            gestion_stock=servicio_stock,
            gestion_caja=servicio_caja,
            impresion=impresora_termica,
            emision_comprobantes=doble_arca,
        )

        admin = servicio_usuarios.crear_usuario(
            identificador="admin_prn",
            nombre="Admin Impresion",
            clave="AdminPass123",
            rol=RolUsuario.ADMINISTRADOR,
        )
        vendedor = servicio_usuarios.crear_usuario(
            identificador="vendedor_prn",
            nombre="Vendedor Impresion",
            clave="VentaPass123",
            rol=RolUsuario.VENDEDOR,
            actor_id=admin.id,
        )

        for codigo, nombre, precio in (
            ("PRN-REM-S", "Remera Estampada S", Decimal("18000.00")),
            ("PRN-PAN-M", "Pantalon Cargo M", Decimal("32000.00")),
            ("PRN-CAM-L", "Campera Denim L", Decimal("45000.00")),
        ):
            servicio_catalogo.crear_producto(
                codigo=codigo,
                nombre=nombre,
                categoria="Indumentaria",
                talle="U",
                precio_compra=Decimal("10000.00"),
                precio_venta=precio,
                actor_id=admin.id,
            )
            servicio_stock.ajustar_stock(
                codigo_producto=codigo,
                cantidad_nueva=10,
                motivo="Carga inicial impresion",
                actor_id=admin.id,
                es_carga_inicial=True,
            )

        servicio_caja.abrir_caja(
            actor_id=vendedor.id,
            monto_inicial_efectivo=Decimal("10000.00"),
        )

        # Caso 1: Venta con Ticket no fiscal -> se imprime en la impresora termica y corta papel
        servicio_ventas.realizar_venta(
            items=[("PRN-REM-S", 1)],
            pagos=[(MedioPago.EFECTIVO, Decimal("18000.00"))],
            actor_id=vendedor.id,
            tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
        )
        assert len(dispositivo_escpos.textos_enviados) == 1
        assert dispositivo_escpos.cortes_realizados == 1
        assert "TICKET NO FISCAL" in dispositivo_escpos.textos_enviados[-1]
        assert "PRN-REM-S" in dispositivo_escpos.textos_enviados[-1]
        assert "$18000.00" in dispositivo_escpos.textos_enviados[-1]

        # Caso 2: Venta con Factura B -> se imprime Factura B con CAE y corta papel
        venta_factura = servicio_ventas.realizar_venta(
            items=[("PRN-PAN-M", 1)],
            pagos=[(MedioPago.DEBITO, Decimal("32000.00"))],
            actor_id=vendedor.id,
            tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        )
        assert len(dispositivo_escpos.textos_enviados) == 2
        assert dispositivo_escpos.cortes_realizados == 2
        texto_factura = dispositivo_escpos.textos_enviados[-1]
        assert "FACTURA B - COD. 006" in texto_factura
        assert venta_factura.comprobante.cae is not None
        assert venta_factura.comprobante.cae in texto_factura
        assert "$32000.00" in texto_factura

        # Caso 3: Cambio sobre venta facturada -> imprime Nota de Credito B + nuevo comprobante
        cambio = servicio_ventas.realizar_cambio(
            venta_origen_id=venta_factura.id,
            codigo_prenda_devuelta="PRN-PAN-M",
            items_nuevos=[("PRN-CAM-L", 1)],
            pagos=[(MedioPago.EFECTIVO, Decimal("13000.00"))],
            actor_id=vendedor.id,
            tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        )
        assert cambio.nota_credito is not None
        assert len(dispositivo_escpos.textos_enviados) == 4
        assert dispositivo_escpos.cortes_realizados == 4
        texto_nc_cambio = dispositivo_escpos.textos_enviados[-2]
        texto_nueva_fac = dispositivo_escpos.textos_enviados[-1]
        assert "NOTA DE CREDITO B - COD. 008" in texto_nc_cambio
        assert "DEVOLUCION POR CAMBIO" in texto_nc_cambio
        assert cambio.nota_credito.cae is not None
        assert cambio.nota_credito.cae in texto_nc_cambio
        assert "$32000.00" in texto_nc_cambio
        assert "FACTURA B - COD. 006" in texto_nueva_fac
        assert "Saldo a favor:" in texto_nueva_fac
        assert "-$32000.00" in texto_nueva_fac
        assert "$13000.00" in texto_nueva_fac

        # Caso 4: Anulacion de venta facturada -> imprime Nota de Credito B de anulacion
        venta_cambio_id = cambio.venta_nueva.id
        anulacion = servicio_ventas.anular_venta(
            venta_cambio_id,
            actor_id=admin.id,
        )
        assert anulacion.nota_credito is not None
        assert len(dispositivo_escpos.textos_enviados) == 5
        assert dispositivo_escpos.cortes_realizados == 5
        texto_nc_anulacion = dispositivo_escpos.textos_enviados[-1]
        assert "NOTA DE CREDITO B - COD. 008" in texto_nc_anulacion
        assert "ANULACION DE VENTA" in texto_nc_anulacion
        assert anulacion.nota_credito.cae is not None
        assert anulacion.nota_credito.cae in texto_nc_anulacion
        assert "$45000.00" in texto_nc_anulacion

        # Caso 5: Falla fisica de la impresora al confirmar una venta con Factura B:
        # No debe revertir la venta ni el descuento de stock ni perder el CAE
        dispositivo_escpos.fallar_al_escribir = True
        stock_antes = servicio_stock.obtener_stock_actual(
            "PRN-REM-S", actor_id=vendedor.id
        )
        venta_con_falla_prn = servicio_ventas.realizar_venta(
            items=[("PRN-REM-S", 1)],
            pagos=[(MedioPago.QR, Decimal("18000.00"))],
            actor_id=vendedor.id,
            tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        )
        assert venta_con_falla_prn.comprobante.cae is not None
        assert (
            servicio_stock.obtener_stock_actual("PRN-REM-S", actor_id=vendedor.id)
            == stock_antes - 1
        )
        # Mientras la impresora sigue fallando, reimprimir lanza ErrorImpresionComprobante
        with pytest.raises(ErrorImpresionComprobante):
            servicio_ventas.reimprimir_comprobante(
                venta_con_falla_prn.id,
                actor_id=vendedor.id,
            )

        # Cuando la impresora vuelve a estar en linea, se puede reimprimir el comprobante y una NC
        dispositivo_escpos.fallar_al_escribir = False
        reimpreso = servicio_ventas.reimprimir_comprobante(
            venta_con_falla_prn.id,
            actor_id=vendedor.id,
        )
        assert reimpreso.id == venta_con_falla_prn.comprobante.id
        assert len(dispositivo_escpos.textos_enviados) == 6
        assert venta_con_falla_prn.comprobante.cae in dispositivo_escpos.textos_enviados[-1]

        reimpreso_nc = servicio_ventas.reimprimir_comprobante(
            venta_cambio_id,
            actor_id=admin.id,
            tipo_comprobante="nota_credito_b",
        )
        assert reimpreso_nc.id == anulacion.nota_credito.id
        assert len(dispositivo_escpos.textos_enviados) == 7
        assert "NOTA DE CREDITO B - COD. 008" in dispositivo_escpos.textos_enviados[-1]
    finally:
        bd_local.cerrar()
        revertir_migraciones(url_postgresql_impresion, "base")


# =============================================================================
# 4. Lector de codigos de barras USB (HID) y reimpresion en pantallas PySide6
# =============================================================================


def test_lector_codigos_hid_normalizacion_y_pantallas_ui(
    qapp: QApplication,
    url_postgresql_impresion: str,
) -> None:
    """Verifica el flujo de escaneo por lector de codigos de barras USB (emulacion HID)
    y los botones de reimpresion en las pantallas PySide6."""
    assert normalizar_codigo_lector("  \x02REM-HID-01\x03\r\n ") == "REM-HID-01"
    assert normalizar_codigo_lector("\tJEAN-42\n") == "JEAN-42"

    ejecutar_migraciones(url_postgresql_impresion, "head")
    bd_local = ProveedorBaseDatosLocal(url_postgresql_impresion)
    persistencia = ServicioPersistencia(
        modo=ModoBaseDatos.LOCAL, bd_local=bd_local
    )

    try:
        servicio_usuarios = ServicioUsuarios(persistencia=persistencia)
        servicio_stock = ServicioStock(
            persistencia=persistencia,
            gestion_usuarios=servicio_usuarios,
        )
        servicio_catalogo = ServicioCatalogo(
            persistencia=persistencia,
            gestion_usuarios=servicio_usuarios,
            gestion_stock=servicio_stock,
            analizador_archivos=AnalizadorArchivosColeccion(),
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
            identificador="admin_hid",
            nombre="Admin HID",
            clave="AdminPass123",
            rol=RolUsuario.ADMINISTRADOR,
        )
        servicio_catalogo.crear_producto(
            codigo="BAR-001",
            nombre="Buzo Escaneado M",
            categoria="Buzos",
            talle="M",
            precio_compra=Decimal("10000.00"),
            precio_venta=Decimal("20000.00"),
            actor_id=admin.id,
        )
        servicio_catalogo.crear_producto(
            codigo="BAR-002",
            nombre="Buzo Escaneado L",
            categoria="Buzos",
            talle="L",
            precio_compra=Decimal("12000.00"),
            precio_venta=Decimal("25000.00"),
            actor_id=admin.id,
        )

        contexto = ContextoServiciosUI(
            gestion_usuarios=servicio_usuarios,
            gestion_catalogo=servicio_catalogo,
            gestion_stock=servicio_stock,
            gestion_caja=servicio_caja,
            gestion_ventas=servicio_ventas,
            consulta_informes=servicio_informes,
        )

        # 1. Escaneo en Ajustar Stock
        pantalla_stock = PantallaAjustarStock(contexto, admin)
        pantalla_stock.campo_codigo.setText("\x02BAR-001\x03\r\n")
        pantalla_stock.campo_codigo.returnPressed.emit()
        assert pantalla_stock.campo_codigo.text() == "BAR-001"
        assert pantalla_stock.stock_actual_consultado == 0
        pantalla_stock.campo_cantidad_nueva.setText("5")
        pantalla_stock.campo_motivo.setText("Carga con lector")
        pantalla_stock.confirmar_ajuste_individual()

        # 2. Escaneo en Recepcion de mercaderia
        pantalla_recepcion = PantallaRegistrarRecepcion(contexto, admin)
        pantalla_recepcion.campo_proveedor.setText("Marca Sur")
        pantalla_recepcion.campo_numero_boleta.setText("REM-900")
        pantalla_recepcion.campo_codigo_item.setText("\x02BAR-002\x03\r\n")
        pantalla_recepcion.campo_cantidad_item.setValue(4)
        pantalla_recepcion.campo_codigo_item.returnPressed.emit()
        assert len(pantalla_recepcion.items_pendientes) == 1
        assert pantalla_recepcion.items_pendientes[0].codigo_producto == "BAR-002"
        pantalla_recepcion.confirmar_recepcion()

        # 3. Escaneo en Consultar catalogo
        pantalla_consulta = PantallaConsultarCatalogo(contexto, admin)
        pantalla_consulta.campo_criterio.setText("\x02BAR-001\x03\n")
        pantalla_consulta.campo_criterio.returnPressed.emit()
        assert len(pantalla_consulta.productos_mostrados) == 1
        assert pantalla_consulta.productos_mostrados[0].codigo == "BAR-001"

        # 4. Escaneo en Realizar una venta + reimpresion desde UI
        servicio_caja.abrir_caja(actor_id=admin.id)
        pantalla_venta = PantallaRealizarVenta(contexto, admin)
        pantalla_venta.campo_codigo_producto.setText("\x02BAR-001\x03\r\n")
        pantalla_venta.campo_codigo_producto.returnPressed.emit()
        assert pantalla_venta.venta_en_curso is not None
        assert len(pantalla_venta.venta_en_curso.items) == 1
        assert pantalla_venta.venta_en_curso.items[0].codigo_producto == "BAR-001"
        assert pantalla_venta.campo_codigo_producto.text() == ""

        pantalla_venta.activar_atajo_factura_b()
        pantalla_venta.activar_atajo_foco_pago()
        pantalla_venta.agregar_pago_desde_campo()
        venta_conf = pantalla_venta.confirmar_venta_actual()
        assert venta_conf is not None
        assert len(doble_impresion.tickets_formateados) == 1
        assert doble_impresion.tickets_formateados[-1].tipo_comprobante == "factura_b"

        comp_reimpreso = pantalla_venta.reimprimir_ultimo_comprobante()
        assert comp_reimpreso is not None
        assert len(doble_impresion.tickets_formateados) == 2

        # 5. Escaneo en Realizar un cambio + reimpresion desde UI
        pantalla_cambio = PantallaRealizarCambio(contexto, admin)
        pantalla_cambio.campo_nro_comprobante.setText(
            str(venta_conf.comprobante.numero_comprobante)
        )
        pantalla_cambio.buscar_venta_original()
        pantalla_cambio.campo_codigo_prenda_devuelta.setText("\x02BAR-001\x03\r")
        pantalla_cambio.campo_codigo_prenda_devuelta.returnPressed.emit()
        assert pantalla_cambio.cambio_en_curso is not None

        pantalla_cambio.campo_codigo_nuevo.setText("\x02BAR-002\x03\r\n")
        pantalla_cambio.campo_codigo_nuevo.returnPressed.emit()
        assert len(pantalla_cambio.cambio_en_curso.items_nuevos) == 1
        pantalla_cambio.agregar_pago_diferencia()
        cambio_conf = pantalla_cambio.confirmar_cambio_actual()
        assert cambio_conf is not None
        # Se imprimieron la Nota de Credito B y el Ticket no fiscal del cambio
        tipos_tickets = [t.tipo_comprobante for t in doble_impresion.tickets_formateados]
        assert "nota_credito_b" in tipos_tickets
        assert "ticket_no_fiscal" in tipos_tickets

        comp_cambio_reimp = pantalla_cambio.reimprimir_ultimo_comprobante_cambio()
        assert comp_cambio_reimp is not None

        # 6. Reimpresion de Nota de Credito B en PantallaAnularVenta
        venta_para_anular = servicio_ventas.realizar_venta(
            items=[("BAR-001", 1)],
            pagos=[(MedioPago.DEBITO, Decimal("20000.00"))],
            actor_id=admin.id,
            tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
        )
        pantalla_anular = PantallaAnularVenta(contexto, admin)
        pantalla_anular.campo_id_venta.setText(str(venta_para_anular.id))
        pantalla_anular.buscar_venta()
        res_anulacion = pantalla_anular.confirmar_anulacion()
        assert res_anulacion is not None
        assert res_anulacion.nota_credito is not None

        nc_reimpresa = pantalla_anular.reimprimir_nota_credito_anulacion()
        assert nc_reimpresa is not None
        assert nc_reimpresa.id == res_anulacion.nota_credito.id
    finally:
        bd_local.cerrar()
        revertir_migraciones(url_postgresql_impresion, "base")


def test_advertencia_impresion_visible_en_ui_cuando_falla_impresora(
    qapp: QApplication,
) -> None:
    """Verifica que una falla fisica de impresora se propague como advertencia visible en Venta, Cambio y Anulacion."""
    _ = qapp
    from uuid import uuid4
    from configuracion import ZONA_HORARIA
    from logica.usuarios import DatosUsuario, RolUsuario
    from logica.ventas.modelos import (
        DatosAnulacionVenta,
        DatosCambio,
        DatosPrendaDevuelta,
    )
    from ui.contexto import ContextoServiciosUI
    from ui.estilos import ESTILO_MENSAJE_ADVERTENCIA
    from ui.pantalla_anular_venta import PantallaAnularVenta
    from ui.pantalla_cambio import PantallaRealizarCambio
    from ui.pantalla_venta import PantallaRealizarVenta

    doble_imp = DobleImpresion()
    doble_imp.fallar_impresion = True
    doble_imp.mensaje_falla = "Impresora sin papel"

    servicio_minimo = ServicioVentas(
        persistencia=None,  # type: ignore[arg-type]
        gestion_usuarios=None,  # type: ignore[arg-type]
        gestion_catalogo=None,  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        impresion=doble_imp,
    )

    ahora = datetime.now(tz=ZONA_HORARIA)
    venta_id = uuid4()
    comp_id = uuid4()
    comprobante = DatosComprobanteVenta(
        id=comp_id,
        venta_id=venta_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
        punto_venta=None,
        numero_comprobante=42,
        cae=None,
        vencimiento_cae=None,
        importe_total=Decimal("10000.00"),
        emitido_en=ahora,
    )
    venta = DatosVenta(
        id=venta_id,
        jornada_id=uuid4(),
        usuario_id=uuid4(),
        fecha_hora=ahora,
        subtotal_lista=Decimal("10000.00"),
        descuento_total=Decimal("0.00"),
        subtotal=Decimal("10000.00"),
        recargo_total=Decimal("0.00"),
        total=Decimal("10000.00"),
        estado="completada",
        items=(
            DatosItemVenta(
                codigo_producto="REM-1",
                nombre="Remera",
                talle="M",
                cantidad=1,
                precio_lista=Decimal("10000.00"),
                precio_unitario=Decimal("10000.00"),
                subtotal=Decimal("10000.00"),
            ),
        ),
        pagos=(DatosPagoVenta(medio_pago=MedioPago.EFECTIVO, importe=Decimal("10000.00")),),
        comprobante=comprobante,
    )

    aviso = servicio_minimo._imprimir_comprobante_seguro(comprobante, venta)
    assert aviso is not None
    assert "Impresora sin papel" in aviso
    assert "#42" in aviso

    class _DobleCatalogoVacio:
        def consultar_productos(self, **_kwargs: object) -> list[object]:
            return []

    class _DobleVentasVacio:
        def listar_promociones(self, **_kwargs: object) -> list[object]:
            return []

    contexto = ContextoServiciosUI(
        gestion_usuarios=None,  # type: ignore[arg-type]
        gestion_catalogo=_DobleCatalogoVacio(),  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        gestion_ventas=_DobleVentasVacio(),  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
    )
    usuario = DatosUsuario(
        id=uuid4(),
        identificador="vendedor",
        nombre="Vendedor",
        rol=RolUsuario.VENDEDOR,
        activo=True,
        creado_en=ahora,
    )

    from dataclasses import replace

    venta_con_aviso = replace(venta, advertencia_impresion=aviso)
    pantalla_venta = PantallaRealizarVenta(contexto, usuario)
    pantalla_venta._procesar_exito_confirmacion_venta(venta_con_aviso)
    assert "Impresora sin papel" in pantalla_venta.ultimo_mensaje
    assert pantalla_venta.etiqueta_estado.styleSheet() == ESTILO_MENSAJE_ADVERTENCIA

    cambio_con_aviso = DatosCambio(
        venta_nueva=venta_con_aviso,
        venta_origen_id=None,
        prenda_devuelta=DatosPrendaDevuelta(
            codigo_producto="REM-1",
            nombre="Remera",
            talle="M",
            saldo_a_favor=Decimal("5000.00"),
        ),
        saldo_a_favor_aplicado=Decimal("5000.00"),
        diferencia_abonada=Decimal("5000.00"),
        advertencia_impresion=aviso,
    )
    pantalla_cambio = PantallaRealizarCambio(contexto, usuario)
    pantalla_cambio._procesar_exito_confirmacion_cambio(cambio_con_aviso)
    assert "Impresora sin papel" in pantalla_cambio.ultimo_mensaje
    assert pantalla_cambio.etiqueta_estado.styleSheet() == ESTILO_MENSAJE_ADVERTENCIA

    anulacion_con_aviso = DatosAnulacionVenta(
        venta=venta_con_aviso,
        jornada_anulacion_id=uuid4(),
        nota_credito=None,
        items_stock_repuesto=(("REM-1", 1),),
        advertencia_impresion=aviso,
    )
    pantalla_anular = PantallaAnularVenta(contexto, usuario)
    pantalla_anular._procesar_exito_anulacion(anulacion_con_aviso)
    assert "Impresora sin papel" in pantalla_anular.ultimo_mensaje
    assert pantalla_anular.etiqueta_estado.styleSheet() == ESTILO_MENSAJE_ADVERTENCIA


def test_dispositivo_windows_raw_y_configuracion_modo_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifica el transporte Spooler RAW (ESC @ + CP850 + corte) y la carga de IMPRESORA_MODO=windows."""
    from configuracion import ModoImpresion, cargar_configuracion
    from logica.ventas.impresion import (
        DispositivoWindowsRaw,
        _enriquecer_detalle_error_usb,
        crear_proveedor_impresion_desde_configuracion,
    )

    enviados: list[tuple[str, bytes, str]] = []
    disp = DispositivoWindowsRaw(
        "SPRT SP-POS88",
        enviador_raw=lambda nombre, payload, doc: enviados.append((nombre, payload, doc)),
    )
    disp.open()
    disp.text("TIENDA INDUMENTARIA\nAño ñ áéíóú\n")
    disp.qr("https://www.arca.gob.ar/fe/qr/?p=e30=", size=4, native=True)
    disp.cut()
    disp.close()

    assert len(enviados) == 1
    nombre_env, datos_env, _doc = enviados[0]
    assert nombre_env == "SPRT SP-POS88"
    assert datos_env.startswith(b"\x1b@\x1bt\x02")
    assert datos_env.endswith(b"\n\n\n\x1dV\x42\x00")
    assert "Año ñ áéíóú".encode("cp850") in datos_env
    assert b"\x1ba\x01\x1d(k\x04\x00\x31\x41\x32\x00" in datos_env
    assert b"https://www.arca.gob.ar/fe/qr/?p=e30=" in datos_env
    assert b"\x1d(k\x03\x00\x31\x51\x30\n\x1ba\x00" in datos_env

    # Error libusb en Windows cuando usa driver estandar se enriquece con recomendacion accionable
    detalle_enriq = _enriquecer_detalle_error_usb(
        "Operation not supported or unimplemented on this platform"
    )
    assert "Spooler RAW" in detalle_enriq
    assert "sin instalar Zadig" in detalle_enriq

    # Carga de configuracion con IMPRESORA_MODO=windows
    monkeypatch.setenv("IMPRESORA_MODO", "windows")
    monkeypatch.setenv("IMPRESORA_WINDOWS_NOMBRE", "SPRT SP-POS88")
    monkeypatch.delenv("IMPRESORA_RED_HOST", raising=False)
    monkeypatch.delenv("IMPRESORA_USB_ID_VENDOR", raising=False)
    monkeypatch.delenv("IMPRESORA_USB_ID_PRODUCT", raising=False)
    cfg = cargar_configuracion()
    assert cfg.impresora_modo == ModoImpresion.WINDOWS
    assert cfg.impresora_windows_nombre == "SPRT SP-POS88"
    proveedor = crear_proveedor_impresion_desde_configuracion(cfg)
    assert isinstance(proveedor, ImpresoraTermicaEscpos)

    # Autodeteccion prioriza IMPRESORA_WINDOWS_NOMBRE si IMPRESORA_MODO no esta definido
    monkeypatch.delenv("IMPRESORA_MODO", raising=False)
    cfg_auto = cargar_configuracion()
    assert cfg_auto.impresora_modo == ModoImpresion.WINDOWS


def test_servicio_ventas_imprimir_ticket_prueba_windows_usb_y_red(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifica que ServicioVentas.imprimir_ticket_prueba envie texto y corte al transporte seleccionado."""
    import logica.ventas.impresion as modulo_imp

    class _DobleDispositivo:
        def __init__(self) -> None:
            self.textos: list[str] = []
            self.cortes: int = 0
            self.cerrado: bool = False

        def text(self, txt: str) -> None:
            self.textos.append(txt)

        def cut(self) -> None:
            self.cortes += 1

        def close(self) -> None:
            self.cerrado = True

    disp_win = _DobleDispositivo()
    disp_usb = _DobleDispositivo()
    disp_red = _DobleDispositivo()
    monkeypatch.setattr(
        modulo_imp,
        "crear_dispositivo_windows_escpos",
        lambda **_kw: disp_win,
    )
    monkeypatch.setattr(
        modulo_imp,
        "crear_dispositivo_usb_escpos",
        lambda **_kw: disp_usb,
    )
    monkeypatch.setattr(
        modulo_imp,
        "crear_dispositivo_red_escpos",
        lambda **_kw: disp_red,
    )

    servicio = ServicioVentas(
        persistencia=None,  # type: ignore[arg-type]
        gestion_usuarios=None,  # type: ignore[arg-type]
        gestion_catalogo=None,  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
    )
    comunes = {
        "nombre_comercio": "TIENDA TEST",
        "razon_social": "Tienda Test S.R.L.",
        "cuit": "30-11223344-5",
        "domicilio": "Av. Prueba 123",
        "condicion_iva": "IVA Responsable Inscripto",
        "leyenda_pie": "Gracias",
        "ancho_columnas": 48,
    }

    ok_w, msg_w = servicio.imprimir_ticket_prueba(
        modo="windows", windows_nombre="POS-80", **comunes
    )
    assert ok_w is True
    assert "POS-80" in msg_w
    assert disp_win.cortes == 1 and disp_win.cerrado is True
    assert "TIENDA TEST" in disp_win.textos[0]

    ok_u, _ = servicio.imprimir_ticket_prueba(
        modo="usb", id_vendor=0x0483, id_product=0x5720, **comunes
    )
    assert ok_u is True
    assert disp_usb.cortes == 1 and disp_usb.cerrado is True

    ok_r, _ = servicio.imprimir_ticket_prueba(
        modo="red", red_host="192.168.1.50", red_puerto=9100, **comunes
    )
    assert ok_r is True
    assert disp_red.cortes == 1 and disp_red.cerrado is True

    ok_sim, _ = servicio.imprimir_ticket_prueba(modo="simulacion", **comunes)
    assert ok_sim is False
