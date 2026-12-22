"""Pruebas de integracion para ARCA en homologacion y cableado en Ventas (CU 6.1 y Subfuncion 6.14)."""

from collections.abc import Iterator
from datetime import datetime, timedelta
from decimal import Decimal
import logging
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID
import xml.etree.ElementTree as ET

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import pytest
from sqlalchemy import create_engine, select, text

from acceso_datos import (
    Comprobante,
    ItemVenta,
    Pago,
    ProveedorBaseDatosLocal,
    ServicioPersistencia,
    Venta,
    ejecutar_migraciones,
    revertir_migraciones,
)
from configuracion import (
    ENTORNO_ARCA_HOMOLOGACION,
    ModoBaseDatos,
    ZONA_HORARIA,
    cargar_configuracion,
)
from importacion import AnalizadorArchivosColeccion
from integracion_arca import (
    CODIGO_FACTURA_B_ARCA,
    CODIGO_NOTA_CREDITO_B_ARCA,
    DOC_TIPO_CONSUMIDOR_FINAL,
    DOC_TIPO_DNI,
    ClienteServiciosWebARCA,
    ComprobanteAsociadoARCA,
    EmisionComprobantes,
    ErrorComprobanteRechazadoARCA,
    ErrorConfiguracionARCA,
    ErrorDatosComprobanteARCA,
    ErrorIdentificacionCompradorRequeridaARCA,
    ServicioEmisionComprobantes,
    ServiciosWebARCA,
    SimuladorServiciosWebARCA,
    TipoComprobanteFiscal,
    calcular_importes_comprobante_b,
    construir_xml_tra,
    firmar_tra_cms,
)
from logica.caja import MedioPago, ServicioCaja
from logica.catalogo import ServicioCatalogo
from logica.stock import ServicioStock
from logica.usuarios import RolUsuario, ServicioUsuarios
from logica.ventas import (
    DobleEmisionComprobantes,
    DobleImpresion,
    ErrorDatosVentaInvalidos,
    ErrorEmisionFacturaARCA,
    ErrorEmisionNotaCreditoARCA,
    ServicioVentas,
    TipoComprobanteVenta,
)


def _generar_certificado_y_clave_prueba(
    directorio: Path,
) -> tuple[Path, Path]:
    """Genera un par de clave privada RSA y certificado X.509 temporal para pruebas de firma CMS."""
    clave_privada = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )
    ahora = datetime.now(tz=ZONA_HORARIA)
    sujeto = emisor = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "AR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Tienda Indumentaria Homologacion"),
            x509.NameAttribute(NameOID.COMMON_NAME, "homologacion-test"),
        ]
    )
    certificado = (
        x509.CertificateBuilder()
        .subject_name(sujeto)
        .issuer_name(emisor)
        .public_key(clave_privada.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(ahora - timedelta(days=1))
        .not_valid_after(ahora + timedelta(days=30))
        .sign(clave_privada, hashes.SHA256())
    )

    ruta_cert = directorio / "homologacion_test.crt"
    ruta_key = directorio / "homologacion_test.key"

    ruta_cert.write_bytes(certificado.public_bytes(serialization.Encoding.PEM))
    ruta_key.write_bytes(
        clave_privada.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return ruta_cert, ruta_key


@pytest.fixture(scope="module")
def url_postgresql_arca() -> Iterator[str]:
    """Provee una instancia PostgreSQL aislada para las pruebas de integracion de ARCA y Ventas."""
    url_env = os.getenv("URL_BD_LOCAL_PRUEBA", "").strip()
    if url_env:
        yield url_env
        return

    directorio_temporal = Path(tempfile.mkdtemp(prefix="pg_arca_", dir="/tmp"))
    dir_datos = directorio_temporal / "data"
    dir_socket = directorio_temporal / "sock"
    dir_socket.mkdir(parents=True, exist_ok=True)
    archivo_log = directorio_temporal / "postgres.log"

    try:
        entorno_pg = {
            **os.environ,
            "PGHOST": str(dir_socket),
            "PGPORT": "55438",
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
            cfg_pg.write("port = 55438\n")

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

        url_admin = f"postgresql+psycopg://postgres@/postgres?host={dir_socket}&port=55438"
        motor_admin = create_engine(url_admin, isolation_level="AUTOCOMMIT")
        with motor_admin.connect() as conn:
            conn.execute(text("CREATE DATABASE indumentaria_arca_test"))
        motor_admin.dispose()

        url_prueba = (
            f"postgresql+psycopg://postgres@/indumentaria_arca_test?host={dir_socket}&port=55438"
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
def entorno_ventas_arca(
    url_postgresql_arca: str,
) -> Iterator[
    tuple[
        ServicioVentas,
        ServicioEmisionComprobantes,
        SimuladorServiciosWebARCA,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioPersistencia,
        DobleImpresion,
        UUID,
        UUID,
    ]
]:
    """Prepara la base migrada con ServicioVentas cableado a ServicioEmisionComprobantes y SimuladorServiciosWebARCA."""
    ejecutar_migraciones(url_postgresql_arca, "head")
    bd_local = ProveedorBaseDatosLocal(url_postgresql_arca)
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

    simulador_arca = SimuladorServiciosWebARCA(cuit="20304050609")
    servicio_emision = ServicioEmisionComprobantes(
        servicios_web=simulador_arca,
        punto_venta_defecto=3,
    )
    doble_impresion = DobleImpresion()

    servicio_ventas = ServicioVentas(
        persistencia=persistencia,
        gestion_usuarios=servicio_usuarios,
        gestion_catalogo=servicio_catalogo,
        gestion_stock=servicio_stock,
        gestion_caja=servicio_caja,
        impresion=doble_impresion,
        emision_comprobantes=servicio_emision,
    )

    admin = servicio_usuarios.crear_usuario(
        identificador="admin_arca",
        nombre="Lucia Administradora",
        clave="AdminPass123",
        rol=RolUsuario.ADMINISTRADOR,
    )
    vendedor = servicio_usuarios.crear_usuario(
        identificador="vendedor_arca",
        nombre="Tomas Vendedor",
        clave="VentaPass123",
        rol=RolUsuario.VENDEDOR,
        actor_id=admin.id,
    )

    try:
        yield (
            servicio_ventas,
            servicio_emision,
            simulador_arca,
            servicio_catalogo,
            servicio_stock,
            servicio_caja,
            persistencia,
            doble_impresion,
            admin.id,
            vendedor.id,
        )
    finally:
        bd_local.cerrar()
        revertir_migraciones(url_postgresql_arca, "base")


def test_cumplimiento_protocolos_integracion_arca(tmp_path: Path) -> None:
    """Verifica que las implementaciones y simuladores cumplan EmisionComprobantes y ServiciosWebARCA."""
    ruta_cert, ruta_key = _generar_certificado_y_clave_prueba(tmp_path)

    simulador_ws = SimuladorServiciosWebARCA()
    cliente_ws = ClienteServiciosWebARCA(
        cuit="20304050609",
        ruta_certificado=ruta_cert,
        ruta_clave_privada=ruta_key,
    )
    servicio_emision = ServicioEmisionComprobantes(servicios_web=simulador_ws)
    doble_emision = DobleEmisionComprobantes()

    assert isinstance(simulador_ws, ServiciosWebARCA)
    assert isinstance(cliente_ws, ServiciosWebARCA)
    assert isinstance(servicio_emision, EmisionComprobantes)
    assert isinstance(doble_emision, EmisionComprobantes)


def test_configuracion_arca_y_restriccion_solo_homologacion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verifica la carga de parametros de ARCA desde entorno y el rechazo de entornos distintos a homologacion."""
    env_vacio = tmp_path / ".env.arca"
    env_vacio.write_text("", encoding="utf-8")

    monkeypatch.setenv("MODO_BD", "local")
    monkeypatch.setenv("URL_BD_LOCAL", "postgresql+psycopg://localhost/local_db")
    monkeypatch.setenv("ARCA_CUIT", "20304050609")
    monkeypatch.setenv("ARCA_PUNTO_VENTA", "4")
    monkeypatch.setenv("ARCA_RUTA_CERTIFICADO", str(tmp_path / "cert.crt"))
    monkeypatch.setenv("ARCA_RUTA_CLAVE_PRIVADA", str(tmp_path / "clave.key"))
    monkeypatch.setenv("ARCA_ENTORNO", "homologacion")
    monkeypatch.setenv("ARCA_MONTO_TOPE_SIN_IDENTIFICAR", "344488.00")

    cfg = cargar_configuracion(ruta_env=env_vacio)
    assert cfg.arca_cuit == "20304050609"
    assert cfg.arca_punto_venta == 4
    assert cfg.arca_ruta_certificado == tmp_path / "cert.crt"
    assert cfg.arca_ruta_clave_privada == tmp_path / "clave.key"
    assert cfg.arca_entorno == ENTORNO_ARCA_HOMOLOGACION
    assert cfg.arca_monto_tope_sin_identificar == Decimal("344488.00")

    # Prohibido configurar entorno de produccion
    monkeypatch.setenv("ARCA_ENTORNO", "produccion")
    with pytest.raises(ValueError, match="homologacion"):
        cargar_configuracion(ruta_env=env_vacio)

    with pytest.raises(ErrorConfiguracionARCA, match="homologacion"):
        ClienteServiciosWebARCA(
            cuit="20304050609",
            ruta_certificado=tmp_path / "cert.crt",
            ruta_clave_privada=tmp_path / "clave.key",
            entorno="produccion",
        )

    # Prohibido usar URLs de produccion que no sean de homologacion
    with pytest.raises(ErrorConfiguracionARCA, match="homologacion"):
        ClienteServiciosWebARCA(
            cuit="20304050609",
            ruta_certificado=tmp_path / "cert.crt",
            ruta_clave_privada=tmp_path / "clave.key",
            url_wsaa="https://wsaa.afip.gov.ar/ws/services/LoginCms",
        )


def test_firma_tra_cms_y_cliente_soap_wsaa_y_wsfev1(tmp_path: Path) -> None:
    """Verifica la construccion del TRA, la firma CMS (PKCS#7) con cryptography y el protocolo SOAP de WSAA y WSFEv1."""
    ruta_cert, ruta_key = _generar_certificado_y_clave_prueba(tmp_path)
    ruta_cache_ta = tmp_path / "cache" / "ta_homo.json"

    xml_tra = construir_xml_tra(servicio="wsfe")
    raiz_tra = ET.fromstring(xml_tra)
    assert raiz_tra.tag == "loginTicketRequest"
    assert raiz_tra.findtext("service") == "wsfe"

    cms_b64 = firmar_tra_cms(
        xml_tra,
        ruta_certificado=ruta_cert,
        ruta_clave_privada=ruta_key,
    )
    assert isinstance(cms_b64, str) and len(cms_b64) > 100

    llamadas_soap: list[tuple[str, str, str]] = []

    def transporte_falso(
        url: str, soap_action: str, cuerpo_xml: bytes, timeout: float
    ) -> bytes:
        texto_xml = cuerpo_xml.decode("utf-8")
        llamadas_soap.append((url, soap_action, texto_xml))
        ahora = datetime.now(tz=ZONA_HORARIA)

        if "loginCms" in texto_xml:
            gen_iso = (ahora - timedelta(minutes=1)).isoformat(timespec="seconds")
            exp_iso = (ahora + timedelta(hours=12)).isoformat(timespec="seconds")
            ta_interno = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<loginTicketResponse version="1.0">'
                "<header>"
                f"<generationTime>{gen_iso}</generationTime>"
                f"<expirationTime>{exp_iso}</expirationTime>"
                "</header>"
                "<credentials>"
                "<token>TOKEN_PRUEBA_SOAP_123</token>"
                "<sign>SIGN_PRUEBA_SOAP_456</sign>"
                "</credentials>"
                "</loginTicketResponse>"
            )
            ta_escapado = (
                ta_interno.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            return (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">'
                "<soapenv:Body>"
                "<loginCmsResponse>"
                f"<loginCmsReturn>{ta_escapado}</loginCmsReturn>"
                "</loginCmsResponse>"
                "</soapenv:Body>"
                "</soapenv:Envelope>"
            ).encode()

        if "FECompUltimoAutorizado" in soap_action:
            return (
                b'<?xml version="1.0" encoding="UTF-8"?>'
                b'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
                b"<soap:Body>"
                b'<FECompUltimoAutorizadoResponse xmlns="http://ar.gov.afip.dif.FEV1/">'
                b"<FECompUltimoAutorizadoResult>"
                b"<PtoVta>2</PtoVta>"
                b"<CbteTipo>6</CbteTipo>"
                b"<CbteNro>14</CbteNro>"
                b"</FECompUltimoAutorizadoResult>"
                b"</FECompUltimoAutorizadoResponse>"
                b"</soap:Body>"
                b"</soap:Envelope>"
            )

        if "FECAESolicitar" in soap_action:
            vto_str = (ahora.date() + timedelta(days=10)).strftime("%Y%m%d")
            return (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
                "<soap:Body>"
                '<FECAESolicitarResponse xmlns="http://ar.gov.afip.dif.FEV1/">'
                "<FECAESolicitarResult>"
                "<FeCabResp><Resultado>A</Resultado></FeCabResp>"
                "<FeDetResp>"
                "<FECAEDetResponse>"
                "<Concepto>1</Concepto>"
                "<CbteDesde>15</CbteDesde>"
                "<CbteHasta>15</CbteHasta>"
                "<Resultado>A</Resultado>"
                "<CAE>74123456789012</CAE>"
                f"<CAEFchVto>{vto_str}</CAEFchVto>"
                "</FECAEDetResponse>"
                "</FeDetResp>"
                "</FECAESolicitarResult>"
                "</FECAESolicitarResponse>"
                "</soap:Body>"
                "</soap:Envelope>"
            ).encode()

        raise AssertionError(f"Accion SOAP no esperada: {soap_action}")

    cliente = ClienteServiciosWebARCA(
        cuit="20-30405060-9",
        ruta_certificado=ruta_cert,
        ruta_clave_privada=ruta_key,
        ruta_cache_ta=ruta_cache_ta,
        transporte_soap=transporte_falso,
    )
    servicio = ServicioEmisionComprobantes(
        servicios_web=cliente,
        punto_venta_defecto=2,
    )

    # Emitimos una Factura B por $12.100,00 (Neto = $10.000,00, IVA 21% = $2.100,00)
    comprobante = servicio.emitir_factura_b(importe_total=Decimal("12100.00"))
    assert comprobante.tipo_comprobante == TipoComprobanteFiscal.FACTURA_B
    assert comprobante.punto_venta == 2
    assert comprobante.numero_comprobante == 15  # ultimo (14) + 1
    assert comprobante.cae == "74123456789012"
    assert comprobante.importe_total == Decimal("12100.00")
    assert comprobante.importe_neto == Decimal("10000.00")
    assert comprobante.importe_iva == Decimal("2100.00")

    # Se realizaron exactamente 3 llamadas SOAP: LoginCms, FECompUltimoAutorizado y FECAESolicitar
    assert len(llamadas_soap) == 3
    xml_fecae = llamadas_soap[2][2]
    assert "<ar:ImpTotal>12100.00</ar:ImpTotal>" in xml_fecae
    assert "<ar:ImpNeto>10000.00</ar:ImpNeto>" in xml_fecae
    assert "<ar:ImpIVA>2100.00</ar:ImpIVA>" in xml_fecae
    assert "<ar:CondicionIVAReceptorId>5</ar:CondicionIVAReceptorId>" in xml_fecae

    # Una segunda autenticacion reutiliza el Ticket de Acceso en cache sin volver a invocar LoginCms
    cred_2 = cliente.autenticar("wsfe")
    assert cred_2.token == "TOKEN_PRUEBA_SOAP_123"
    assert len(llamadas_soap) == 3


def test_emision_factura_b_y_nota_credito_b_validaciones_y_garantia_cae() -> None:
    """Prueba la emision de Factura B y Nota de Credito B, calculo de IVA, tope de consumidor final y garantia de CAE."""
    simulador = SimuladorServiciosWebARCA()
    servicio = ServicioEmisionComprobantes(
        servicios_web=simulador,
        punto_venta_defecto=1,
        monto_tope_sin_identificar=Decimal("100000.00"),
    )

    # 1. Calculo de IVA al 21% con Decimal (y rechazo de float o importes <= 0)
    total, neto, iva = calcular_importes_comprobante_b(Decimal("24200.00"))
    assert total == Decimal("24200.00")
    assert neto == Decimal("20000.00")
    assert iva == Decimal("4200.00")
    assert neto + iva == total

    with pytest.raises(ErrorDatosComprobanteARCA, match="Decimal"):
        servicio.emitir_factura_b(importe_total=24200.0)  # type: ignore[arg-type]

    with pytest.raises(ErrorDatosComprobanteARCA, match="mayor a cero"):
        servicio.emitir_factura_b(importe_total=Decimal("0.00"))

    # 2. Emision de Factura B correlativa #1 y #2
    fac_1 = servicio.emitir_factura_b(importe_total=Decimal("36300.00"))
    fac_2 = servicio.emitir_factura_b(importe_total=Decimal("18150.00"))
    assert fac_1.numero_comprobante == 1
    assert fac_2.numero_comprobante == 2
    assert fac_1.cae != "" and fac_2.cae != ""
    assert fac_1.cae != fac_2.cae

    # 3. Nota de Credito B exige comprobante asociado (Factura B original) y lleva numeracion propia (#1)
    with pytest.raises(ErrorDatosComprobanteARCA, match="comprobante asociado"):
        servicio.emitir_nota_credito_b(
            importe_total=Decimal("18150.00"),
            comprobante_asociado=None,  # type: ignore[arg-type]
        )

    asociado = ComprobanteAsociadoARCA(
        punto_venta=fac_1.punto_venta,
        numero_comprobante=fac_1.numero_comprobante,
        tipo_comprobante=TipoComprobanteFiscal.FACTURA_B,
        fecha_comprobante=fac_1.emitido_en.date(),
    )
    nc_1 = servicio.emitir_nota_credito_b(
        importe_total=Decimal("18150.00"),
        comprobante_asociado=asociado,
    )
    assert nc_1.tipo_comprobante == TipoComprobanteFiscal.NOTA_CREDITO_B
    assert nc_1.tipo_comprobante.codigo_arca == CODIGO_NOTA_CREDITO_B_ARCA
    assert fac_1.tipo_comprobante.codigo_arca == CODIGO_FACTURA_B_ARCA
    assert nc_1.numero_comprobante == 1
    assert nc_1.cae != ""
    assert nc_1.comprobante_asociado == asociado

    # 4. Monto tope para Consumidor Final sin identificar (DocTipo 99)
    with pytest.raises(ErrorIdentificacionCompradorRequeridaARCA) as exc_tope:
        servicio.emitir_factura_b(
            importe_total=Decimal("150000.00"),
            doc_tipo=DOC_TIPO_CONSUMIDOR_FINAL,
            doc_nro=0,
        )
    assert exc_tope.value.importe_total == Decimal("150000.00")
    assert exc_tope.value.monto_tope == Decimal("100000.00")

    # Al informar DNI (DocTipo 96) supera la validacion y emite con exito
    fac_dni = servicio.emitir_factura_b(
        importe_total=Decimal("150000.00"),
        doc_tipo=DOC_TIPO_DNI,
        doc_nro=35111222,
    )
    assert fac_dni.numero_comprobante == 3
    assert fac_dni.doc_tipo == DOC_TIPO_DNI
    assert fac_dni.doc_nro == 35111222

    # 5. Garantia de Subfuncion 6.14: nunca se registra/devuelve un comprobante sin su CAE
    simulador.devolver_cae_vacio = True
    with pytest.raises(ErrorComprobanteRechazadoARCA, match="sin su CAE"):
        servicio.emitir_factura_b(importe_total=Decimal("10000.00"))


def test_venta_con_factura_b_escenario_principal(
    entorno_ventas_arca: tuple[
        ServicioVentas,
        ServicioEmisionComprobantes,
        SimuladorServiciosWebARCA,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioPersistencia,
        DobleImpresion,
        UUID,
        UUID,
    ],
) -> None:
    """Prueba CU 6.1 escenario principal completo (pasos 1 a 9): venta con Factura B autorizada por ARCA con CAE."""
    (
        servicio_ventas,
        _,
        simulador_arca,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        persistencia,
        doble_impresion,
        admin_id,
        vendedor_id,
    ) = entorno_ventas_arca

    servicio_catalogo.crear_producto(
        codigo="CAM-800%M",
        nombre="Camisa Lino Blanca",
        categoria="CAMISAS",
        talle="M",
        precio_compra=Decimal("20000.00"),
        precio_venta=Decimal("48400.00"),
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        "CAM-800%M", 5, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )
    jornada = servicio_caja.abrir_caja(
        actor_id=vendedor_id,
        monto_inicial_efectivo=Decimal("15000.00"),
    )

    # Pasos 1 a 5: iniciar venta, agregar producto, elegir FACTURA_B y registrar pago
    en_curso = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    en_curso = servicio_ventas.agregar_producto_a_venta(
        en_curso.id, "CAM-800%M", 2, actor_id=vendedor_id
    )
    en_curso = servicio_ventas.seleccionar_comprobante_venta(
        en_curso.id, TipoComprobanteVenta.FACTURA_B, actor_id=vendedor_id
    )
    en_curso = servicio_ventas.registrar_pago_en_venta(
        en_curso.id, MedioPago.DEBITO, Decimal("96800.00"), actor_id=vendedor_id
    )

    # Pasos 6 a 9: confirmar_venta solicita CAE a ARCA, descuenta stock, persiste y emite la Factura B
    venta = servicio_ventas.confirmar_venta(en_curso.id, actor_id=vendedor_id)

    assert venta.jornada_id == jornada.id
    assert venta.total == Decimal("96800.00")
    assert venta.comprobante.tipo_comprobante == TipoComprobanteVenta.FACTURA_B
    assert venta.comprobante.punto_venta == 3
    assert venta.comprobante.numero_comprobante == 1
    assert venta.comprobante.cae is not None and len(venta.comprobante.cae) == 14
    assert venta.comprobante.vencimiento_cae is not None
    assert venta.comprobante.importe_total == Decimal("96800.00")

    # Stock descontado (5 -> 3) e impresion realizada
    assert servicio_stock.obtener_stock_actual("CAM-800%M", actor_id=vendedor_id) == 3
    assert len(doble_impresion.comprobantes_impresos) == 1
    assert len(simulador_arca.comprobantes_autorizados) == 1

    # Verificacion en base de datos PostgreSQL
    with persistencia.sesion_lectura() as sesion:
        comp_bd = sesion.scalar(
            select(Comprobante).where(Comprobante.venta_id == venta.id)
        )
        assert comp_bd is not None
        assert comp_bd.tipo_comprobante == "factura_b"
        assert comp_bd.punto_venta == 3
        assert comp_bd.numero_comprobante == 1
        assert comp_bd.cae == venta.comprobante.cae
        assert comp_bd.vencimiento_cae == venta.comprobante.vencimiento_cae


def test_extension_7a_falla_arca_en_venta_reintentar_o_ticket_no_fiscal_o_cancelar(
    entorno_ventas_arca: tuple[
        ServicioVentas,
        ServicioEmisionComprobantes,
        SimuladorServiciosWebARCA,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioPersistencia,
        DobleImpresion,
        UUID,
        UUID,
    ],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Prueba CU 6.1 Extension 7a: ante falla de ARCA en venta se ofrece reintentar o ticket no fiscal, sin dejar datos a medias."""
    (
        servicio_ventas,
        _,
        simulador_arca,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        persistencia,
        doble_impresion,
        admin_id,
        vendedor_id,
    ) = entorno_ventas_arca

    servicio_catalogo.crear_producto(
        codigo="PAN-900%40",
        nombre="Pantalon Sastrero",
        categoria="PANTALONES",
        talle="40",
        precio_compra=Decimal("25000.00"),
        precio_venta=Decimal("60500.00"),
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        "PAN-900%40", 4, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )
    servicio_caja.abrir_caja(actor_id=vendedor_id)

    # --- Caso 1: ARCA falla -> el Vendedor elige REINTENTAR (vuelve al paso 7 y obtiene CAE) ---
    venta_1 = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    servicio_ventas.agregar_producto_a_venta(
        venta_1.id, "PAN-900%40", 1, actor_id=vendedor_id
    )
    servicio_ventas.seleccionar_comprobante_venta(
        venta_1.id, TipoComprobanteVenta.FACTURA_B, actor_id=vendedor_id
    )
    servicio_ventas.registrar_pago_en_venta(
        venta_1.id, MedioPago.CREDITO_1_PAGO, Decimal("60500.00"), actor_id=vendedor_id
    )

    # Simulamos caida de comunicacion con ARCA
    simulador_arca.fallar_comunicacion = True
    caplog.set_level(logging.ERROR)

    with pytest.raises(ErrorEmisionFacturaARCA) as exc_falla_1:
        servicio_ventas.confirmar_venta(venta_1.id, actor_id=vendedor_id)

    assert exc_falla_1.value.venta_id == venta_1.id
    assert exc_falla_1.value.puede_reintentar is True
    assert exc_falla_1.value.puede_emitir_ticket_no_fiscal is True
    assert "Intento fallido de emision ante ARCA" in caplog.text

    # Garantias minimas: stock intacto en 4, ninguna venta ni comprobante en la base, y la venta sigue en curso
    assert servicio_stock.obtener_stock_actual("PAN-900%40", actor_id=vendedor_id) == 4
    assert doble_impresion.comprobantes_impresos == []
    with persistencia.sesion_lectura() as sesion:
        assert list(sesion.scalars(select(Venta)).all()) == []
        assert list(sesion.scalars(select(ItemVenta)).all()) == []
        assert list(sesion.scalars(select(Pago)).all()) == []
        assert list(sesion.scalars(select(Comprobante)).all()) == []

    # ARCA vuelve a responder y el Vendedor REINTENTA confirmar_venta
    simulador_arca.fallar_comunicacion = False
    confirmada_1 = servicio_ventas.confirmar_venta(venta_1.id, actor_id=vendedor_id)
    assert confirmada_1.comprobante.tipo_comprobante == TipoComprobanteVenta.FACTURA_B
    assert confirmada_1.comprobante.cae is not None
    assert confirmada_1.comprobante.numero_comprobante == 1
    assert servicio_stock.obtener_stock_actual("PAN-900%40", actor_id=vendedor_id) == 3

    # --- Caso 2: ARCA rechaza la factura -> el Vendedor elige EMITIR TICKET NO FISCAL (continua como 4a) ---
    venta_2 = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    servicio_ventas.agregar_producto_a_venta(
        venta_2.id, "PAN-900%40", 1, actor_id=vendedor_id
    )
    servicio_ventas.seleccionar_comprobante_venta(
        venta_2.id, TipoComprobanteVenta.FACTURA_B, actor_id=vendedor_id
    )
    servicio_ventas.registrar_pago_en_venta(
        venta_2.id, MedioPago.EFECTIVO, Decimal("60500.00"), actor_id=vendedor_id
    )

    simulador_arca.rechazar_comprobante = True
    with pytest.raises(ErrorEmisionFacturaARCA) as exc_falla_2:
        servicio_ventas.confirmar_venta(venta_2.id, actor_id=vendedor_id)

    assert exc_falla_2.value.puede_reintentar is True
    assert exc_falla_2.value.puede_emitir_ticket_no_fiscal is True
    assert servicio_stock.obtener_stock_actual("PAN-900%40", actor_id=vendedor_id) == 3

    # Aunque ARCA sigue rechazando, el Vendedor elige emitir ticket no fiscal (Extension 4a)
    confirmada_2 = servicio_ventas.confirmar_venta(
        venta_2.id,
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
    )
    assert (
        confirmada_2.comprobante.tipo_comprobante
        == TipoComprobanteVenta.TICKET_NO_FISCAL
    )
    assert confirmada_2.comprobante.cae is None
    assert confirmada_2.comprobante.punto_venta is None
    assert confirmada_2.comprobante.numero_comprobante == 1
    assert servicio_stock.obtener_stock_actual("PAN-900%40", actor_id=vendedor_id) == 2

    # --- Caso 3: ARCA falla y no se elige ninguna opcion (se cancela la venta sin registrar nada) ---
    venta_3 = servicio_ventas.iniciar_venta(actor_id=vendedor_id)
    servicio_ventas.agregar_producto_a_venta(
        venta_3.id, "PAN-900%40", 1, actor_id=vendedor_id
    )
    servicio_ventas.seleccionar_comprobante_venta(
        venta_3.id, TipoComprobanteVenta.FACTURA_B, actor_id=vendedor_id
    )
    servicio_ventas.registrar_pago_en_venta(
        venta_3.id, MedioPago.QR, Decimal("60500.00"), actor_id=vendedor_id
    )

    with pytest.raises(ErrorEmisionFacturaARCA):
        servicio_ventas.confirmar_venta(venta_3.id, actor_id=vendedor_id)

    servicio_ventas.cancelar_venta(venta_3.id, actor_id=vendedor_id)
    assert servicio_stock.obtener_stock_actual("PAN-900%40", actor_id=vendedor_id) == 2
    assert servicio_caja.hay_operacion_en_curso is False


def test_emision_nota_credito_b_en_ventas_solo_permite_reintentar(
    entorno_ventas_arca: tuple[
        ServicioVentas,
        ServicioEmisionComprobantes,
        SimuladorServiciosWebARCA,
        ServicioCatalogo,
        ServicioStock,
        ServicioCaja,
        ServicioPersistencia,
        DobleImpresion,
        UUID,
        UUID,
    ],
) -> None:
    """Verifica que ante una falla de ARCA al emitir Nota de Credito B solo se ofrece reintentar (nunca ticket no fiscal)."""
    (
        servicio_ventas,
        _,
        simulador_arca,
        servicio_catalogo,
        servicio_stock,
        servicio_caja,
        _,
        _,
        admin_id,
        vendedor_id,
    ) = entorno_ventas_arca

    servicio_catalogo.crear_producto(
        codigo="BUZ-950%L",
        nombre="Buzo Polar",
        categoria="BUZOS",
        talle="L",
        precio_compra=Decimal("18000.00"),
        precio_venta=Decimal("42350.00"),
        actor_id=admin_id,
    )
    servicio_stock.ajustar_stock(
        "BUZ-950%L", 5, "Carga inicial", actor_id=admin_id, es_carga_inicial=True
    )
    servicio_caja.abrir_caja(actor_id=vendedor_id)

    # Primero emitimos una venta con Factura B original
    venta_facturada = servicio_ventas.realizar_venta(
        items=[("BUZ-950%L", 1)],
        pagos=[(MedioPago.DEBITO, Decimal("42350.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.FACTURA_B,
    )
    assert venta_facturada.comprobante.cae is not None

    # No se permite emitir Nota de Credito B sobre un ticket no fiscal
    venta_ticket = servicio_ventas.realizar_venta(
        items=[("BUZ-950%L", 1)],
        pagos=[(MedioPago.EFECTIVO, Decimal("42350.00"))],
        actor_id=vendedor_id,
        tipo_comprobante=TipoComprobanteVenta.TICKET_NO_FISCAL,
    )
    with pytest.raises(ErrorDatosVentaInvalidos, match="Factura B"):
        servicio_ventas.emitir_nota_credito_fiscal(
            importe_total=Decimal("42350.00"),
            factura_asociada=venta_ticket.comprobante,
            actor_id=vendedor_id,
        )

    # Simulamos falla de ARCA al emitir la Nota de Credito B sobre la factura original
    simulador_arca.fallar_comunicacion = True
    with pytest.raises(ErrorEmisionNotaCreditoARCA) as exc_nc:
        servicio_ventas.emitir_nota_credito_fiscal(
            importe_total=Decimal("42350.00"),
            factura_asociada=venta_facturada.comprobante,
            actor_id=vendedor_id,
        )

    # Restriccion: en una nota de credito, solo se ofrece reintentar
    assert exc_nc.value.puede_reintentar is True
    assert exc_nc.value.puede_emitir_ticket_no_fiscal is False

    # Al recuperarse ARCA, se reintenta la emision de la Nota de Credito B y devuelve su CAE
    simulador_arca.fallar_comunicacion = False
    nc_emitida = servicio_ventas.emitir_nota_credito_fiscal(
        importe_total=Decimal("42350.00"),
        factura_asociada=venta_facturada.comprobante,
        actor_id=vendedor_id,
    )
    assert nc_emitida.tipo_comprobante == TipoComprobanteFiscal.NOTA_CREDITO_B
    assert nc_emitida.punto_venta == 3
    assert nc_emitida.numero_comprobante == 1
    assert nc_emitida.cae != ""
    assert nc_emitida.importe_total == Decimal("42350.00")
    assert nc_emitida.importe_neto == Decimal("35000.00")
    assert nc_emitida.importe_iva == Decimal("7350.00")


def test_arca_produccion_requiere_habilitacion_explicita_y_aisla_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verifica que produccion exija habilitacion explicita, valide URLs y aisle el cache TA."""
    from configuracion import (
        ENTORNO_ARCA_PRODUCCION,
        URL_WSAA_PRODUCCION,
        URL_WSFEV1_PRODUCCION,
    )
    from integracion_arca import crear_emision_comprobantes_desde_configuracion

    ruta_cert, ruta_key = _generar_certificado_y_clave_prueba(tmp_path)
    env_prod = tmp_path / ".env.prod"
    env_prod.write_text("", encoding="utf-8")

    monkeypatch.setenv("INDUMENTARIA_DATOS_DIR", str(tmp_path / "datos"))
    monkeypatch.setenv("MODO_BD", "local")
    monkeypatch.setenv("URL_BD_LOCAL", "postgresql+psycopg://localhost/local_db")
    monkeypatch.setenv("ARCA_CUIT", "20304050609")
    monkeypatch.setenv("ARCA_PUNTO_VENTA", "5")
    monkeypatch.setenv("ARCA_RUTA_CERTIFICADO", str(ruta_cert))
    monkeypatch.setenv("ARCA_RUTA_CLAVE_PRIVADA", str(ruta_key))
    monkeypatch.setenv("ARCA_ENTORNO", ENTORNO_ARCA_PRODUCCION)
    monkeypatch.setenv("ARCA_HABILITAR_PRODUCCION", "true")

    cfg = cargar_configuracion(ruta_env=env_prod)
    assert cfg.arca_entorno == ENTORNO_ARCA_PRODUCCION
    assert cfg.arca_habilitar_produccion is True
    assert cfg.arca_url_wsaa == URL_WSAA_PRODUCCION
    assert cfg.arca_url_wsfev1 == URL_WSFEV1_PRODUCCION

    # No permite mezclar entorno produccion con URLs de homologacion
    with pytest.raises(ErrorConfiguracionARCA, match="homologacion"):
        ClienteServiciosWebARCA(
            cuit="20304050609",
            ruta_certificado=ruta_cert,
            ruta_clave_privada=ruta_key,
            entorno=ENTORNO_ARCA_PRODUCCION,
            url_wsaa="https://wsaahomo.afip.gov.ar/ws/services/LoginCms",
            permitir_produccion=True,
        )

    emision = crear_emision_comprobantes_desde_configuracion(cfg)
    assert isinstance(emision._servicios_web, ClienteServiciosWebARCA)
    assert emision._servicios_web.entorno == ENTORNO_ARCA_PRODUCCION
    assert emision._servicios_web._ruta_cache_ta is not None
    assert (
        emision._servicios_web._ruta_cache_ta.name
        == "ta_wsfe_produccion_20304050609_cache.xml"
    )


def test_arca_produccion_sin_certificados_no_cae_a_simulador(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verifica que en produccion sin certificados NO se emitan comprobantes simulados."""
    from configuracion import ENTORNO_ARCA_PRODUCCION
    from integracion_arca import (
        SimuladorServiciosWebARCA,
        crear_emision_comprobantes_desde_configuracion,
    )

    env_prod = tmp_path / ".env.prod_sin_cert"
    env_prod.write_text("", encoding="utf-8")

    monkeypatch.setenv("INDUMENTARIA_DATOS_DIR", str(tmp_path / "datos"))
    monkeypatch.setenv("MODO_BD", "local")
    monkeypatch.setenv("URL_BD_LOCAL", "postgresql+psycopg://localhost/local_db")
    monkeypatch.setenv("ARCA_CUIT", "20304050609")
    monkeypatch.setenv("ARCA_PUNTO_VENTA", "5")
    monkeypatch.setenv(
        "ARCA_RUTA_CERTIFICADO", str(tmp_path / "inexistente.crt")
    )
    monkeypatch.setenv(
        "ARCA_RUTA_CLAVE_PRIVADA", str(tmp_path / "inexistente.key")
    )
    monkeypatch.setenv("ARCA_ENTORNO", ENTORNO_ARCA_PRODUCCION)
    monkeypatch.setenv("ARCA_HABILITAR_PRODUCCION", "true")

    cfg = cargar_configuracion(ruta_env=env_prod)
    emision = crear_emision_comprobantes_desde_configuracion(cfg)

    assert not isinstance(emision._servicios_web, SimuladorServiciosWebARCA)
    with pytest.raises(ErrorConfiguracionARCA, match="PRODUCCIÓN"):
        emision.emitir_factura_b(importe_total=Decimal("10000.00"))
