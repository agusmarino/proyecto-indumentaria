"""Pruebas para la pantalla de configuracion de ARCA y persistencia en .env."""

from datetime import datetime, timedelta
from decimal import Decimal
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import pytest
from PySide6.QtWidgets import QApplication

from configuracion import (
    ZONA_HORARIA,
    cargar_configuracion,
    copiar_certificado_a_directorio_datos,
    guardar_valores_env,
)
from integracion_arca import (
    SimuladorServiciosWebARCA,
    probar_conexion_arca,
)
from logica.usuarios import DatosUsuario, Permiso, RolUsuario
from logica.ventas import DobleEmisionComprobantes
from ui.contexto import ContextoServiciosUI
from ui.pantalla_configurar_arca import PantallaConfigurarARCA


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Instancia de QApplication en modo offscreen para pruebas de UI."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instancia = QApplication.instance()
    if instancia is None:
        instancia = QApplication([])
    return instancia


def _generar_par_certificados(directorio: Path) -> tuple[Path, Path]:
    """Genera un certificado X.509 y clave privada RSA temporal para pruebas."""
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ahora = datetime.now(tz=ZONA_HORARIA)
    sujeto = emisor = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "AR"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Tienda Indumentaria Test"),
        x509.NameAttribute(NameOID.COMMON_NAME, "test-arca"),
    ])
    cert = (
        x509.CertificateBuilder()
        .subject_name(sujeto)
        .issuer_name(emisor)
        .public_key(clave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(ahora - timedelta(days=1))
        .not_valid_after(ahora + timedelta(days=10))
        .sign(clave, hashes.SHA256())
    )

    ruta_cert = directorio / "mi_cert.crt"
    ruta_key = directorio / "mi_clave.key"
    ruta_cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    ruta_key.write_bytes(
        clave.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return ruta_cert, ruta_key


def test_guardar_valores_env_preserva_formato_y_actualiza(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica que guardar_valores_env preserve comentarios y actualice variables existentes."""
    monkeypatch.delenv("ARCA_CUIT", raising=False)
    monkeypatch.delenv("ARCA_PUNTO_VENTA", raising=False)
    monkeypatch.delenv("COMERCIO_RAZON_SOCIAL", raising=False)

    archivo_env = tmp_path / ".env"
    contenido_inicial = (
        "# Archivo de configuracion del sistema\n"
        "MODO_BD=local\n"
        "URL_BD_LOCAL=postgresql+psycopg://user:pass@localhost:5432/bd_local\n"
        "\n"
        "# Configuracion de ARCA previa\n"
        "ARCA_CUIT=20111111119\n"
        "ARCA_PUNTO_VENTA=1\n"
    )
    archivo_env.write_text(contenido_inicial, encoding="utf-8")

    nuevos_valores = {
        "ARCA_CUIT": "20304050609",
        "ARCA_PUNTO_VENTA": "2",
        "COMERCIO_RAZON_SOCIAL": "Tienda Test S.A.",
    }

    guardar_valores_env(nuevos_valores, ruta_env=archivo_env)

    contenido_resultante = archivo_env.read_text(encoding="utf-8")
    assert "# Archivo de configuracion del sistema" in contenido_resultante
    assert "MODO_BD=local" in contenido_resultante
    assert "URL_BD_LOCAL=postgresql+psycopg://user:pass@localhost:5432/bd_local" in contenido_resultante
    assert "ARCA_CUIT=20304050609" in contenido_resultante
    assert "ARCA_PUNTO_VENTA=2" in contenido_resultante
    assert "COMERCIO_RAZON_SOCIAL=Tienda Test S.A." in contenido_resultante

    # Tambien actualiza os.environ
    assert os.environ["ARCA_CUIT"] == "20304050609"
    assert os.environ["ARCA_PUNTO_VENTA"] == "2"


def test_copiar_certificado_a_directorio_datos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica la copia segura de certificados al directorio de datos del sistema."""
    dir_datos = tmp_path / "datos_app"
    monkeypatch.setenv("INDUMENTARIA_DATOS_DIR", str(dir_datos))

    dir_origen = tmp_path / "descargas"
    dir_origen.mkdir()
    ruta_cert, ruta_key = _generar_par_certificados(dir_origen)

    destino_cert = copiar_certificado_a_directorio_datos(ruta_cert)
    assert destino_cert.is_file()
    assert destino_cert.parent == dir_datos / "certificados"
    assert destino_cert.name == "mi_cert.crt"

    # Segunda copia del mismo archivo ya ubicado alli no genera error
    destino_cert_segundo = copiar_certificado_a_directorio_datos(destino_cert)
    assert destino_cert_segundo == destino_cert

    # Archivo inexistente lanza FileNotFoundError
    with pytest.raises(FileNotFoundError):
        copiar_certificado_a_directorio_datos(tmp_path / "no_existe.crt")


def test_probar_conexion_arca_validaciones_y_simulador(tmp_path: Path) -> None:
    """Verifica las validaciones de CUIT, punto de venta y prueba exitosa con simulador."""
    # 1. CUIT invalido
    exito, mensaje = probar_conexion_arca(cuit="123", punto_venta=1)
    assert exito is False
    assert "11 digitos" in mensaje

    # 2. Punto de venta invalido
    exito, mensaje = probar_conexion_arca(cuit="20304050609", punto_venta=0)
    assert exito is False
    assert "mayor a cero" in mensaje

    # 3. Certificados ausentes
    exito, mensaje = probar_conexion_arca(
        cuit="20304050609",
        punto_venta=1,
        ruta_certificado=tmp_path / "no_existe.crt",
        ruta_clave_privada=tmp_path / "no_existe.key",
    )
    assert exito is False
    assert "no existe" in mensaje

    # 4. Prueba con simulador
    simulador = SimuladorServiciosWebARCA(cuit="20304050609")
    exito_sim, msg_sim = probar_conexion_arca(
        cuit="20304050609",
        punto_venta=2,
        servicios_web_override=simulador,
    )
    assert exito_sim is True
    assert "Conexión con ARCA establecida exitosamente" in msg_sim
    assert "Punto de Venta 2" in msg_sim


class DobleGestionUsuarios:
    """Doble de prueba para permisos en la pantalla."""

    def __init__(self, es_admin: bool = True) -> None:
        self.es_admin = es_admin

    def tiene_permiso(self, usuario: DatosUsuario, permiso: Permiso) -> bool:
        if self.es_admin:
            return True
        return permiso not in {
            Permiso.CONFIGURAR_ARCA,
            Permiso.GESTIONAR_USUARIOS,
            Permiso.IMPORTAR_COLECCION,
        }

    def exigir_permiso(self, actor_id: object, permiso: Permiso) -> None:
        if not self.es_admin and permiso == Permiso.CONFIGURAR_ARCA:
            from logica.usuarios import ErrorPermisoDenegado
            raise ErrorPermisoDenegado("No tiene permiso para configurar ARCA.")


class DobleGestionVentas:
    """Doble de prueba para verificar reconfiguracion de emision de comprobantes e impresion."""

    def __init__(self) -> None:
        self.proveedor_emision = DobleEmisionComprobantes()
        self.reconfigurado_con: object = None
        self.reconfigurado_impresion_con: object = None

    def configurar_emision_comprobantes(self, emision: object) -> None:
        self.proveedor_emision = emision

    def probar_conexion_arca(
        self,
        *,
        cuit: str,
        ruta_certificado: Path | str | None = None,
        ruta_clave_privada: Path | str | None = None,
        entorno: str = "homologacion",
        punto_venta: int = 1,
    ) -> tuple[bool, str]:
        return probar_conexion_arca(
            cuit=cuit,
            ruta_certificado=ruta_certificado,
            ruta_clave_privada=ruta_clave_privada,
            entorno=entorno,
            punto_venta=punto_venta,
        )

    def reconfigurar_arca(self, configuracion: object) -> None:
        self.reconfigurado_con = configuracion
        self.proveedor_emision = DobleEmisionComprobantes()

    def reconfigurar_impresion(self, configuracion: object) -> None:
        self.reconfigurado_impresion_con = configuracion

    def generar_vista_previa_ticket(
        self,
        *,
        nombre_comercio: str,
        razon_social: str,
        cuit: str,
        domicilio: str,
        condicion_iva: str,
        leyenda_pie: str,
        ancho_columnas: int = 48,
        ingresos_brutos: str = "",
        inicio_actividades: str = "",
    ) -> str:
        from logica.ventas.impresion import DatosComercioImpresion, generar_vista_previa_ticket

        datos = DatosComercioImpresion(
            nombre_comercio=nombre_comercio,
            razon_social=razon_social,
            cuit=cuit,
            domicilio=domicilio,
            condicion_iva=condicion_iva,
            leyenda_pie=leyenda_pie,
            ancho_columnas=ancho_columnas,
            ingresos_brutos=ingresos_brutos,
            inicio_actividades=inicio_actividades,
        )
        return generar_vista_previa_ticket(datos)

    def probar_impresora_usb(
        self,
        *,
        id_vendor: int,
        id_product: int,
        in_ep: int = 0x82,
        out_ep: int = 0x01,
    ) -> tuple[bool, str]:
        if id_vendor == 0x04B8 and id_product == 0x0E15:
            return True, "Impresora térmica USB conectada correctamente (Vendor: 0x04b8, Product: 0x0e15)."
        return False, f"Dispositivo USB no encontrado (Vendor: 0x{id_vendor:04x}, Product: 0x{id_product:04x})."

    def listar_impresoras_windows(self) -> list[str]:
        return ["SPRT SP-POS88", "Microsoft Print to PDF"]

    def probar_impresora_windows(
        self,
        *,
        nombre_impresora: str | None = None,
    ) -> tuple[bool, str]:
        etiqueta = (nombre_impresora or "").strip() or "impresora predeterminada"
        return True, f"Impresora de Windows '{etiqueta}' disponible para impresión RAW."

    def imprimir_ticket_prueba(
        self,
        *,
        modo: str,
        nombre_comercio: str,
        razon_social: str,
        cuit: str,
        domicilio: str,
        condicion_iva: str,
        leyenda_pie: str,
        ancho_columnas: int = 48,
        ingresos_brutos: str = "",
        inicio_actividades: str = "",
        windows_nombre: str | None = None,
        id_vendor: int | None = None,
        id_product: int | None = None,
        in_ep: int = 0x82,
        out_ep: int = 0x01,
        red_host: str | None = None,
        red_puerto: int = 9100,
        red_timeout: float = 5.0,
    ) -> tuple[bool, str]:
        _ = (
            razon_social,
            cuit,
            domicilio,
            condicion_iva,
            leyenda_pie,
            ancho_columnas,
            ingresos_brutos,
            inicio_actividades,
            id_vendor,
            id_product,
            in_ep,
            out_ep,
            red_host,
            red_puerto,
            red_timeout,
        )
        destino = windows_nombre if modo == "windows" else modo
        return True, f"Ticket de prueba enviado a {destino} ({nombre_comercio})."

    def probar_impresora_red(
        self,
        *,
        host: str,
        port: int = 9100,
        timeout: float = 5.0,
    ) -> tuple[bool, str]:
        _ = timeout
        if host == "192.168.1.100" and port == 9100:
            return True, "Impresora térmica de red conectada correctamente (192.168.1.100:9100)."
        return False, f"No se pudo conectar con la impresora de red ({host}:{port})."


def test_pantalla_configurar_arca_flujo_completo(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica la carga, modificacion, prueba y guardado en .env desde la UI."""
    _ = qapp
    monkeypatch.delenv("ARCA_CUIT", raising=False)
    monkeypatch.delenv("ARCA_PUNTO_VENTA", raising=False)
    monkeypatch.delenv("COMERCIO_RAZON_SOCIAL", raising=False)
    monkeypatch.delenv("COMERCIO_NOMBRE", raising=False)
    monkeypatch.delenv("COMERCIO_DOMICILIO", raising=False)
    monkeypatch.delenv("COMERCIO_CONDICION_IVA", raising=False)
    monkeypatch.delenv("COMERCIO_LEYENDA_PIE", raising=False)
    monkeypatch.delenv("ARCA_RUTA_CERTIFICADO", raising=False)
    monkeypatch.delenv("ARCA_RUTA_CLAVE_PRIVADA", raising=False)

    dir_datos = tmp_path / "datos_app"
    dir_datos.mkdir()
    monkeypatch.setenv("INDUMENTARIA_DATOS_DIR", str(dir_datos))

    archivo_env = dir_datos / ".env"
    archivo_env.write_text(
        "MODO_BD=local\n"
        "URL_BD_LOCAL=postgresql+psycopg://user:pass@localhost:5432/bd_local\n"
        "ARCA_CUIT=20123456789\n"
        "ARCA_PUNTO_VENTA=1\n"
        "COMERCIO_RAZON_SOCIAL=Tienda Original S.R.L.\n",
        encoding="utf-8",
    )

    from uuid import uuid4
    admin = DatosUsuario(
        id=uuid4(),
        identificador="admin",
        nombre="Administrador",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )

    cfg_inicial = cargar_configuracion(ruta_env=archivo_env)
    doble_ventas = DobleGestionVentas()
    contexto = ContextoServiciosUI(
        gestion_usuarios=DobleGestionUsuarios(es_admin=True),  # type: ignore[arg-type]
        gestion_catalogo=None,  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        gestion_ventas=doble_ventas,  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
        configuracion=cfg_inicial,
        ruta_env=archivo_env,
    )

    pantalla = PantallaConfigurarARCA(contexto, admin)

    # 1. Los campos se cargan con la configuracion existente
    assert pantalla.campo_cuit.text() == "20123456789"
    assert pantalla.spin_punto_venta.value() == 1
    assert pantalla.campo_razon_social.text() == "Tienda Original S.R.L."

    # 2. Generar certificados temporales y asignarlos
    ruta_cert, ruta_key = _generar_par_certificados(tmp_path)
    pantalla.campo_cert.setText(str(ruta_cert))
    pantalla.campo_key.setText(str(ruta_key))

    # 3. Probar conexion (falla contra AFIP real por ser certificados locales pero valida parametros)
    exito, mensaje = pantalla.ejecutar_prueba_conexion()
    assert pantalla.panel_diagnostico.toPlainText() != ""

    # 4. Modificar valores
    pantalla.campo_cuit.setText("20-30405060-9")
    pantalla.spin_punto_venta.setValue(3)
    pantalla.campo_razon_social.setText("Tienda Renovada S.A.")
    pantalla.campo_domicilio.setText("Calle Falsa 123")
    pantalla.campo_tope_sin_identificar.setText("344488.50")

    # 5. Guardar configuracion
    guardado_ok = pantalla.ejecutar_guardado_configuracion()
    assert guardado_ok is True
    assert "exitosamente" in pantalla.ultimo_mensaje

    # Los certificados se copiaron al directorio seguro
    assert Path(pantalla.campo_cert.text()).parent == dir_datos / "certificados"
    assert Path(pantalla.campo_key.text()).parent == dir_datos / "certificados"

    # El archivo .env fue actualizado en disco
    contenido_env = archivo_env.read_text(encoding="utf-8")
    assert "ARCA_CUIT=20304050609" in contenido_env
    assert "ARCA_PUNTO_VENTA=3" in contenido_env
    assert "ARCA_MONTO_TOPE_SIN_IDENTIFICAR=344488.50" in contenido_env
    assert "COMERCIO_RAZON_SOCIAL=Tienda Renovada S.A." in contenido_env
    assert "COMERCIO_DOMICILIO=Calle Falsa 123" in contenido_env

    # La configuracion en contexto se actualizo
    assert contexto.configuracion is not None
    assert contexto.configuracion.arca_cuit == "20304050609"
    assert contexto.configuracion.arca_punto_venta == 3
    assert contexto.configuracion.arca_monto_tope_sin_identificar == Decimal("344488.50")

    # El proveedor de emision en Ventas y de impresion fueron reconfigurados en caliente
    assert doble_ventas.proveedor_emision is not None
    assert doble_ventas.reconfigurado_impresion_con is not None


def test_pantalla_configurar_arca_restriccion_vendedor(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Verifica que un usuario sin rol de administrador no pueda guardar configuracion."""
    _ = qapp
    from uuid import uuid4
    vendedor = DatosUsuario(
        id=uuid4(),
        identificador="vendedor",
        nombre="Valeria Vendedora",
        rol=RolUsuario.VENDEDOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )

    archivo_env = tmp_path / ".env"
    archivo_env.write_text("MODO_BD=local\nURL_BD_LOCAL=postgresql://localhost/db\n", encoding="utf-8")

    contexto = ContextoServiciosUI(
        gestion_usuarios=DobleGestionUsuarios(es_admin=False),  # type: ignore[arg-type]
        gestion_catalogo=None,  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        gestion_ventas=DobleGestionVentas(),  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
        configuracion=None,
        ruta_env=archivo_env,
    )

    pantalla = PantallaConfigurarARCA(contexto, vendedor)
    pantalla.campo_cuit.setText("20304050609")
    resultado = pantalla.ejecutar_guardado_configuracion()
    assert resultado is False
    assert "Permiso denegado" in pantalla.ultimo_error

    # Tampoco puede guardar datos comerciales
    resultado_negocio = pantalla.ejecutar_guardado_datos_negocio()
    assert resultado_negocio is False
    assert "Permiso denegado" in pantalla.ultimo_error


def test_pantalla_datos_negocio_edicion_y_guardado(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica la edicion de datos del negocio para tickets, la vista previa en vivo y el guardado."""
    _ = qapp
    monkeypatch.delenv("COMERCIO_NOMBRE", raising=False)
    monkeypatch.delenv("COMERCIO_RAZON_SOCIAL", raising=False)
    monkeypatch.delenv("COMERCIO_CUIT", raising=False)
    monkeypatch.delenv("COMERCIO_INGRESOS_BRUTOS", raising=False)
    monkeypatch.delenv("COMERCIO_INICIO_ACTIVIDADES", raising=False)
    monkeypatch.delenv("COMERCIO_DOMICILIO", raising=False)
    monkeypatch.delenv("COMERCIO_CONDICION_IVA", raising=False)
    monkeypatch.delenv("COMERCIO_LEYENDA_PIE", raising=False)
    monkeypatch.delenv("IMPRESORA_ANCHO_COLUMNAS", raising=False)

    dir_datos = tmp_path / "datos_app"
    dir_datos.mkdir()
    monkeypatch.setenv("INDUMENTARIA_DATOS_DIR", str(dir_datos))

    archivo_env = dir_datos / ".env"
    archivo_env.write_text(
        "MODO_BD=local\n"
        "COMERCIO_NOMBRE=BOUTIQUE CENTRAL\n"
        "COMERCIO_RAZON_SOCIAL=Boutique Central S.A.\n"
        "COMERCIO_CUIT=30-71234567-9\n"
        "COMERCIO_INGRESOS_BRUTOS=30-71234567-9\n"
        "COMERCIO_INICIO_ACTIVIDADES=01/03/2020\n"
        "COMERCIO_DOMICILIO=Av. Corrientes 1000\n"
        "COMERCIO_CONDICION_IVA=IVA Responsable Inscripto\n"
        "COMERCIO_LEYENDA_PIE=Gracias por elegirnos\n"
        "IMPRESORA_ANCHO_COLUMNAS=48\n",
        encoding="utf-8",
    )

    from uuid import uuid4
    admin = DatosUsuario(
        id=uuid4(),
        identificador="admin",
        nombre="Administrador",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )

    cfg_inicial = cargar_configuracion(ruta_env=archivo_env)
    doble_ventas = DobleGestionVentas()
    contexto = ContextoServiciosUI(
        gestion_usuarios=DobleGestionUsuarios(es_admin=True),  # type: ignore[arg-type]
        gestion_catalogo=None,  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        gestion_ventas=doble_ventas,  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
        configuracion=cfg_inicial,
        ruta_env=archivo_env,
    )

    pantalla = PantallaConfigurarARCA(contexto, admin)

    # 1. Verificar pestanas
    assert pantalla.pestanas.count() == 2
    assert "Datos del Negocio" in pantalla.pestanas.tabText(0)
    assert "ARCA" in pantalla.pestanas.tabText(1)

    # 2. Verificar que los campos iniciales del ticket se cargaron correctamente
    assert pantalla.campo_nombre_fantasia.text() == "BOUTIQUE CENTRAL"
    assert pantalla.campo_razon_social.text() == "Boutique Central S.A."
    assert pantalla.campo_cuit_comercio.text() == "30-71234567-9"
    assert pantalla.campo_ingresos_brutos.text() == "30-71234567-9"
    assert pantalla.campo_inicio_actividades.text() == "01/03/2020"
    assert pantalla.campo_domicilio.text() == "Av. Corrientes 1000"
    assert pantalla.combo_condicion_iva.currentText() == "IVA Responsable Inscripto"
    assert pantalla.campo_leyenda_pie.text() == "Gracias por elegirnos"
    assert pantalla.spin_ancho_columnas.value() == 48

    # 3. Verificar que la vista previa del ticket se genero con los datos iniciales
    texto_preview = pantalla.vista_previa_ticket.toPlainText()
    assert "BOUTIQUE CENTRAL" in texto_preview
    assert "Boutique Central S.A." in texto_preview
    assert "30-71234567-9" in texto_preview
    assert "Ing. Brutos:" in texto_preview
    assert "INICIO DE ACTIVIDADES:" in texto_preview
    assert "01/03/2020" in texto_preview
    assert "00001-00000042" in texto_preview
    assert "A CONSUMIDOR FINAL" in texto_preview
    assert "Ley 27.743" in texto_preview
    assert "IVA Contenido:" in texto_preview
    assert "Gracias por elegirnos" in texto_preview

    # 4. Modificar interactivamente los campos y comprobar actualizacion en vivo
    pantalla.campo_nombre_fantasia.setText("MODA URBANA SHOP")
    pantalla.campo_razon_social.setText("Moda Urbana S.R.L.")
    pantalla.campo_cuit_comercio.setText("20334445556")
    pantalla.campo_ingresos_brutos.setText("901-123456-7")
    pantalla.campo_inicio_actividades.setText("15/06/2021")
    pantalla.campo_domicilio.setText("Peatonal Florida 500")
    pantalla.combo_condicion_iva.setCurrentText("Responsable Monotributo")
    pantalla.campo_leyenda_pie.setText("Cambios dentro de los 15 dias")
    pantalla.spin_ancho_columnas.setValue(40)

    # 4b. Configurar ticketera termica USB y probar conexion
    pantalla.combo_modo_impresion.setCurrentIndex(1)
    pantalla.campo_usb_vendor.setText("0x04b8")
    pantalla.campo_usb_product.setText("0x0e15")
    pantalla.campo_usb_in_ep.setText("0x82")
    pantalla.campo_usb_out_ep.setText("0x01")

    exito_usb, msg_usb = pantalla.ejecutar_prueba_ticketera()
    assert exito_usb is True
    assert "0x04b8" in msg_usb

    texto_preview_actualizado = pantalla.vista_previa_ticket.toPlainText()
    assert "MODA URBANA SHOP" in texto_preview_actualizado
    assert "Moda Urbana S.R.L." in texto_preview_actualizado
    assert "Peatonal Florida 500" in texto_preview_actualizado
    assert "Responsable Monotributo" in texto_preview_actualizado
    assert "Cambios dentro de los 15 dias" in texto_preview_actualizado

    # 5. Guardar datos del negocio
    guardado_ok = pantalla.ejecutar_guardado_datos_negocio()
    assert guardado_ok is True
    assert "exitosamente" in pantalla.ultimo_mensaje

    # 6. Comprobar persistencia en .env
    contenido_guardado = archivo_env.read_text(encoding="utf-8")
    assert "COMERCIO_NOMBRE=MODA URBANA SHOP" in contenido_guardado
    assert "COMERCIO_RAZON_SOCIAL=Moda Urbana S.R.L." in contenido_guardado
    assert "COMERCIO_CUIT=20-33444555-6" in contenido_guardado
    assert "COMERCIO_INGRESOS_BRUTOS=901-123456-7" in contenido_guardado
    assert "COMERCIO_INICIO_ACTIVIDADES=15/06/2021" in contenido_guardado
    assert "COMERCIO_DOMICILIO=Peatonal Florida 500" in contenido_guardado
    assert "COMERCIO_CONDICION_IVA=Responsable Monotributo" in contenido_guardado
    assert "COMERCIO_LEYENDA_PIE=Cambios dentro de los 15 dias" in contenido_guardado
    assert "IMPRESORA_ANCHO_COLUMNAS=40" in contenido_guardado
    assert "IMPRESORA_USB_ID_VENDOR=0x04b8" in contenido_guardado
    assert "IMPRESORA_USB_ID_PRODUCT=0x0e15" in contenido_guardado

    # 7. Comprobar contexto y reconfiguracion de impresion
    assert contexto.configuracion is not None
    assert contexto.configuracion.comercio_nombre == "MODA URBANA SHOP"
    assert contexto.configuracion.comercio_razon_social == "Moda Urbana S.R.L."
    assert contexto.configuracion.comercio_ingresos_brutos == "901-123456-7"
    assert contexto.configuracion.comercio_inicio_actividades == "15/06/2021"
    assert contexto.configuracion.impresora_ancho_columnas == 40
    assert contexto.configuracion.impresora_usb_id_vendor == 0x04B8
    assert contexto.configuracion.impresora_usb_id_product == 0x0E15
    assert doble_ventas.reconfigurado_impresion_con is not None


def test_pantalla_datos_negocio_impresora_red_y_cambio_modo(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica el cambio entre simulacion, USB y red desde la interfaz de configuracion."""
    _ = qapp
    for var in (
        "IMPRESORA_MODO",
        "IMPRESORA_RED_HOST",
        "IMPRESORA_RED_PUERTO",
        "IMPRESORA_USB_ID_VENDOR",
        "IMPRESORA_USB_ID_PRODUCT",
    ):
        monkeypatch.delenv(var, raising=False)

    dir_datos = tmp_path / "datos_app_red"
    dir_datos.mkdir()
    monkeypatch.setenv("INDUMENTARIA_DATOS_DIR", str(dir_datos))

    archivo_env = dir_datos / ".env"
    archivo_env.write_text("MODO_BD=local\n", encoding="utf-8")

    from uuid import uuid4
    from configuracion import ModoImpresion

    admin = DatosUsuario(
        id=uuid4(),
        identificador="admin",
        nombre="Administrador",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )

    cfg_inicial = cargar_configuracion(ruta_env=archivo_env)
    doble_ventas = DobleGestionVentas()
    contexto = ContextoServiciosUI(
        gestion_usuarios=DobleGestionUsuarios(es_admin=True),  # type: ignore[arg-type]
        gestion_catalogo=None,  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        gestion_ventas=doble_ventas,  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
        configuracion=cfg_inicial,
        ruta_env=archivo_env,
    )

    pantalla = PantallaConfigurarARCA(contexto, admin)

    # Modo inicial: simulacion
    assert pantalla.combo_modo_impresion.currentData() == ModoImpresion.SIMULACION.value
    assert pantalla.campo_usb_vendor.isEnabled() is False
    assert pantalla.campo_red_host.isEnabled() is False
    assert pantalla.boton_probar_ticketera.isEnabled() is False

    # Cambiar a modo Red
    idx_red = pantalla.combo_modo_impresion.findData(ModoImpresion.RED.value)
    assert idx_red >= 0
    pantalla.combo_modo_impresion.setCurrentIndex(idx_red)
    assert pantalla.campo_usb_vendor.isEnabled() is False
    assert pantalla.campo_red_host.isEnabled() is True
    assert pantalla.spin_red_puerto.isEnabled() is True
    assert pantalla.boton_probar_ticketera.isEnabled() is True

    # Sin host falla la prueba y el guardado
    exito_vacio, _ = pantalla.ejecutar_prueba_ticketera()
    assert exito_vacio is False
    assert pantalla.ejecutar_guardado_datos_negocio() is False

    # Con host y puerto validos prueba y guarda correctamente
    pantalla.campo_red_host.setText("192.168.1.100")
    pantalla.spin_red_puerto.setValue(9100)
    exito_red, msg_red = pantalla.ejecutar_prueba_ticketera()
    assert exito_red is True
    assert "192.168.1.100:9100" in msg_red

    assert pantalla.ejecutar_guardado_datos_negocio() is True
    contenido_env = archivo_env.read_text(encoding="utf-8")
    assert "IMPRESORA_MODO=red" in contenido_env
    assert "IMPRESORA_RED_HOST=192.168.1.100" in contenido_env
    assert "IMPRESORA_RED_PUERTO=9100" in contenido_env
    assert contexto.configuracion is not None
    assert contexto.configuracion.impresora_modo == ModoImpresion.RED
    assert contexto.configuracion.impresora_red_host == "192.168.1.100"
    assert contexto.configuracion.impresora_red_puerto == 9100

    # Al reabrir la pantalla se carga directamente en modo Red con su IP y puerto
    pantalla_recargada = PantallaConfigurarARCA(contexto, admin)
    assert pantalla_recargada.combo_modo_impresion.currentData() == ModoImpresion.RED.value
    assert pantalla_recargada.campo_red_host.text() == "192.168.1.100"
    assert pantalla_recargada.spin_red_puerto.value() == 9100

    # Cambiar de nuevo a simulacion desde la UI
    idx_sim = pantalla_recargada.combo_modo_impresion.findData(ModoImpresion.SIMULACION.value)
    pantalla_recargada.combo_modo_impresion.setCurrentIndex(idx_sim)
    assert pantalla_recargada.ejecutar_guardado_datos_negocio() is True
    assert contexto.configuracion.impresora_modo == ModoImpresion.SIMULACION
    assert "IMPRESORA_MODO=simulacion" in archivo_env.read_text(encoding="utf-8")


def test_guardar_valores_env_limpia_bom_utf8(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica que guardar_valores_env maneje archivos .env con BOM UTF-8 (PowerShell 5.1) sin corromper claves."""
    monkeypatch.delenv("MODO_BD", raising=False)
    monkeypatch.delenv("IMPRESORA_MODO", raising=False)

    archivo_env = tmp_path / ".env"
    archivo_env.write_bytes(
        b"\xef\xbb\xbfMODO_BD=local\nIMPRESORA_MODO=usb\n"
    )

    guardar_valores_env(
        {"MODO_BD": "nube", "IMPRESORA_MODO": "red"},
        ruta_env=archivo_env,
    )

    crudo = archivo_env.read_bytes()
    assert not crudo.startswith(b"\xef\xbb\xbf")
    texto = crudo.decode("utf-8")
    assert "MODO_BD=nube" in texto
    assert "IMPRESORA_MODO=red" in texto


def test_pantalla_arca_preserva_produccion_y_valida_certificados_e_iva(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica que la UI soporte ARCA Produccion sin pisarlo, exija certificados y advierta por Monotributo."""
    _ = qapp
    from uuid import uuid4
    from configuracion import ENTORNO_ARCA_HOMOLOGACION, ENTORNO_ARCA_PRODUCCION

    for var in (
        "ARCA_CUIT",
        "ARCA_PUNTO_VENTA",
        "ARCA_ENTORNO",
        "ARCA_HABILITAR_PRODUCCION",
        "ARCA_RUTA_CERTIFICADO",
        "ARCA_RUTA_CLAVE_PRIVADA",
        "COMERCIO_CONDICION_IVA",
    ):
        monkeypatch.delenv(var, raising=False)

    dir_datos = tmp_path / "datos_prod"
    dir_datos.mkdir()
    monkeypatch.setenv("INDUMENTARIA_DATOS_DIR", str(dir_datos))

    ruta_cert, ruta_key = _generar_par_certificados(tmp_path)
    archivo_env = dir_datos / ".env"
    archivo_env.write_text(
        "MODO_BD=local\n"
        "URL_BD_LOCAL=postgresql+psycopg://user:pass@localhost:5432/bd_local\n"
        "ARCA_CUIT=20304050609\n"
        "ARCA_PUNTO_VENTA=4\n"
        "ARCA_ENTORNO=produccion\n"
        "ARCA_HABILITAR_PRODUCCION=true\n"
        f"ARCA_RUTA_CERTIFICADO={ruta_cert}\n"
        f"ARCA_RUTA_CLAVE_PRIVADA={ruta_key}\n"
        "COMERCIO_CONDICION_IVA=IVA Responsable Inscripto\n",
        encoding="utf-8",
    )

    admin = DatosUsuario(
        id=uuid4(),
        identificador="admin",
        nombre="Administrador",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )

    cfg_inicial = cargar_configuracion(ruta_env=archivo_env)
    doble_ventas = DobleGestionVentas()
    contexto = ContextoServiciosUI(
        gestion_usuarios=DobleGestionUsuarios(es_admin=True),  # type: ignore[arg-type]
        gestion_catalogo=None,  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        gestion_ventas=doble_ventas,  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
        configuracion=cfg_inicial,
        ruta_env=archivo_env,
    )

    pantalla = PantallaConfigurarARCA(contexto, admin)

    # 1. El combo carga produccion y esta habilitado
    assert pantalla.combo_entorno.isEnabled() is True
    assert pantalla.combo_entorno.currentData() == ENTORNO_ARCA_PRODUCCION
    assert pantalla.etiqueta_aviso_produccion.isHidden() is False
    assert pantalla.etiqueta_aviso_condicion_iva.isHidden() is True

    # 2. Al guardar en produccion con certificados y RI conserva produccion y habilitacion
    assert pantalla.ejecutar_guardado_configuracion() is True
    contenido_env = archivo_env.read_text(encoding="utf-8")
    assert "ARCA_ENTORNO=produccion" in contenido_env
    assert "ARCA_HABILITAR_PRODUCCION=true" in contenido_env

    # 3. En produccion sin certificados se rechaza el guardado
    pantalla.campo_cert.clear()
    assert pantalla.ejecutar_guardado_configuracion() is False
    assert "certificado digital" in pantalla.ultimo_error.lower()

    # 4. Con Monotributo muestra aviso fiscal y bloquea guardar ARCA en produccion
    pantalla.campo_cert.setText(str(ruta_cert))
    pantalla.combo_condicion_iva.setCurrentText("Responsable Monotributo")
    assert pantalla.etiqueta_aviso_condicion_iva.isHidden() is False
    assert pantalla.ejecutar_guardado_configuracion() is False
    assert "Responsable Inscripto" in pantalla.ultimo_error

    # 5. Al volver a homologacion guarda ARCA_HABILITAR_PRODUCCION=false
    idx_homo = pantalla.combo_entorno.findData(ENTORNO_ARCA_HOMOLOGACION)
    pantalla.combo_entorno.setCurrentIndex(idx_homo)
    assert pantalla.ejecutar_guardado_configuracion() is True
    contenido_homo = archivo_env.read_text(encoding="utf-8")
    assert "ARCA_ENTORNO=homologacion" in contenido_homo
    assert "ARCA_HABILITAR_PRODUCCION=false" in contenido_homo


def test_pantalla_configurar_respaldo_bd_en_ui(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica el boton de respaldo manual de PostgreSQL local en la pantalla de configuracion."""
    _ = qapp
    from uuid import uuid4
    import ui.pantalla_configurar_arca as modulo_pantalla

    dir_datos = tmp_path / "datos_respaldo"
    dir_datos.mkdir()
    archivo_env = dir_datos / ".env"
    archivo_env.write_text(
        "MODO_BD=local\nURL_BD_LOCAL=postgresql+psycopg://postgres:clave@localhost:5432/indumentaria_local\n",
        encoding="utf-8",
    )
    respaldo_falso = dir_datos / "backups" / "respaldo_indumentaria_local_20261222.dump"
    monkeypatch.setattr(
        modulo_pantalla,
        "crear_respaldo_base_datos",
        lambda _url: respaldo_falso,
    )

    admin = DatosUsuario(
        id=uuid4(),
        identificador="admin",
        nombre="Administrador",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )
    contexto = ContextoServiciosUI(
        gestion_usuarios=DobleGestionUsuarios(es_admin=True),  # type: ignore[arg-type]
        gestion_catalogo=None,  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        gestion_ventas=DobleGestionVentas(),  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
        configuracion=cargar_configuracion(ruta_env=archivo_env),
        ruta_env=archivo_env,
    )
    pantalla = PantallaConfigurarARCA(contexto, admin)
    exito, mensaje = pantalla.ejecutar_respaldo_bd()
    assert exito is True
    assert str(respaldo_falso) in mensaje


def test_pantalla_datos_negocio_modo_windows_y_ticket_prueba(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica seleccion de Impresora de Windows (RAW), guardado y boton Imprimir ticket de prueba."""
    _ = qapp
    from uuid import uuid4
    from configuracion import ModoImpresion

    for var in (
        "COMERCIO_NOMBRE",
        "IMPRESORA_MODO",
        "IMPRESORA_WINDOWS_NOMBRE",
        "IMPRESORA_RED_HOST",
        "IMPRESORA_USB_ID_VENDOR",
        "IMPRESORA_USB_ID_PRODUCT",
    ):
        monkeypatch.delenv(var, raising=False)

    dir_datos = tmp_path / "datos_win_raw"
    dir_datos.mkdir()
    monkeypatch.setenv("INDUMENTARIA_DATOS_DIR", str(dir_datos))
    archivo_env = dir_datos / ".env"
    archivo_env.write_text("MODO_BD=local\nCOMERCIO_NOMBRE=MODA WIN\n", encoding="utf-8")

    admin = DatosUsuario(
        id=uuid4(),
        identificador="admin",
        nombre="Administrador",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )
    contexto = ContextoServiciosUI(
        gestion_usuarios=DobleGestionUsuarios(es_admin=True),  # type: ignore[arg-type]
        gestion_catalogo=None,  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        gestion_ventas=DobleGestionVentas(),  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
        configuracion=cargar_configuracion(ruta_env=archivo_env),
        ruta_env=archivo_env,
    )

    pantalla = PantallaConfigurarARCA(contexto, admin)

    # En simulacion el boton de ticket de prueba esta deshabilitado
    assert pantalla.boton_imprimir_ticket_prueba.isEnabled() is False

    # Seleccionar modo Windows (RAW)
    idx_win = pantalla.combo_modo_impresion.findData(ModoImpresion.WINDOWS.value)
    assert idx_win >= 0
    pantalla.combo_modo_impresion.setCurrentIndex(idx_win)
    assert pantalla.combo_impresora_windows.isEnabled() is True
    assert pantalla.boton_probar_ticketera.isEnabled() is True
    assert pantalla.boton_imprimir_ticket_prueba.isEnabled() is True

    # Elegir impresora detectada, probar conexion e imprimir ticket de prueba
    idx_sprt = pantalla.combo_impresora_windows.findText("SPRT SP-POS88")
    assert idx_sprt >= 0
    pantalla.combo_impresora_windows.setCurrentIndex(idx_sprt)

    ok_conn, msg_conn = pantalla.ejecutar_prueba_ticketera()
    assert ok_conn is True
    assert "SPRT SP-POS88" in msg_conn

    ok_ticket, msg_ticket = pantalla.ejecutar_impresion_ticket_prueba()
    assert ok_ticket is True
    assert "SPRT SP-POS88" in msg_ticket
    assert "MODA WIN" in msg_ticket

    # Guardar en .env y verificar recarga
    assert pantalla.ejecutar_guardado_datos_negocio() is True
    contenido = archivo_env.read_text(encoding="utf-8")
    assert "IMPRESORA_MODO=windows" in contenido
    assert "IMPRESORA_WINDOWS_NOMBRE=SPRT SP-POS88" in contenido
    assert contexto.configuracion is not None
    assert contexto.configuracion.impresora_modo == ModoImpresion.WINDOWS
    assert contexto.configuracion.impresora_windows_nombre == "SPRT SP-POS88"


def test_datos_negocio_persistentes_en_base_de_datos(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifica que datos_negocio se siembre desde .env, se actualice en BD y prevalezca sobre .env."""
    _ = qapp
    from contextlib import contextmanager
    from uuid import uuid4
    from acceso_datos import DatosNegocio
    from logica import cargar_o_inicializar_datos_negocio

    for var in (
        "COMERCIO_NOMBRE",
        "COMERCIO_RAZON_SOCIAL",
        "COMERCIO_CUIT",
        "COMERCIO_INGRESOS_BRUTOS",
        "COMERCIO_INICIO_ACTIVIDADES",
        "COMERCIO_DOMICILIO",
        "COMERCIO_CONDICION_IVA",
        "COMERCIO_LEYENDA_PIE",
        "ARCA_CUIT",
        "ARCA_PUNTO_VENTA",
        "ARCA_ENTORNO",
        "ARCA_HABILITAR_PRODUCCION",
        "ARCA_RUTA_CERTIFICADO",
        "ARCA_RUTA_CLAVE_PRIVADA",
        "ARCA_MONTO_TOPE_SIN_IDENTIFICAR",
        "IMPRESORA_MODO",
        "IMPRESORA_WINDOWS_NOMBRE",
        "IMPRESORA_RED_HOST",
        "IMPRESORA_USB_ID_VENDOR",
        "IMPRESORA_USB_ID_PRODUCT",
    ):
        monkeypatch.delenv(var, raising=False)

    class _SesionMemoria:
        def __init__(self, almacen: dict[int, DatosNegocio]) -> None:
            self._almacen = almacen

        def get(self, _modelo: type[DatosNegocio], pk: int) -> DatosNegocio | None:
            return self._almacen.get(pk)

        def add(self, entidad: DatosNegocio) -> None:
            self._almacen[entidad.id] = entidad

        def flush(self) -> None:
            return None

    class _PersistenciaMemoria:
        def __init__(self) -> None:
            self.almacen: dict[int, DatosNegocio] = {}

        @contextmanager
        def sesion_lectura(self):  # type: ignore[no-untyped-def]
            yield _SesionMemoria(self.almacen)

        def ejecutar_escritura(self, operacion):  # type: ignore[no-untyped-def]
            return operacion(_SesionMemoria(self.almacen))

    dir_datos = tmp_path / "datos_bd"
    dir_datos.mkdir()
    archivo_env = dir_datos / ".env"
    archivo_env.write_text(
        "MODO_BD=local\n"
        "COMERCIO_NOMBRE=SEMILLA ENV\n"
        "COMERCIO_RAZON_SOCIAL=Semilla S.R.L.\n"
        "COMERCIO_CUIT=30-11111111-1\n"
        "COMERCIO_INGRESOS_BRUTOS=901-000111-2\n"
        "COMERCIO_INICIO_ACTIVIDADES=01/01/2020\n"
        "COMERCIO_DOMICILIO=Av. Inicial 100\n"
        "COMERCIO_CONDICION_IVA=IVA Responsable Inscripto\n"
        "COMERCIO_LEYENDA_PIE=Pie inicial\n",
        encoding="utf-8",
    )

    persistencia = _PersistenciaMemoria()
    cfg_env = cargar_configuracion(ruta_env=archivo_env)

    # 1. Primera carga siembra la fila id=1 desde .env
    cfg_sembrada = cargar_o_inicializar_datos_negocio(persistencia, cfg_env)  # type: ignore[arg-type]
    assert 1 in persistencia.almacen
    assert cfg_sembrada.comercio_nombre == "SEMILLA ENV"
    assert cfg_sembrada.comercio_cuit == "30-11111111-1"

    # 2. Guardar cambios desde la UI persiste en BD sin pisar COMERCIO_* en .env
    admin = DatosUsuario(
        id=uuid4(),
        identificador="admin",
        nombre="Administrador",
        rol=RolUsuario.ADMINISTRADOR,
        activo=True,
        creado_en=datetime.now(tz=ZONA_HORARIA),
    )
    doble_ventas = DobleGestionVentas()
    contexto = ContextoServiciosUI(
        gestion_usuarios=DobleGestionUsuarios(es_admin=True),  # type: ignore[arg-type]
        gestion_catalogo=None,  # type: ignore[arg-type]
        gestion_stock=None,  # type: ignore[arg-type]
        gestion_caja=None,  # type: ignore[arg-type]
        gestion_ventas=doble_ventas,  # type: ignore[arg-type]
        consulta_informes=None,  # type: ignore[arg-type]
        configuracion=cfg_sembrada,
        ruta_env=archivo_env,
        persistencia=persistencia,  # type: ignore[arg-type]
    )
    pantalla = PantallaConfigurarARCA(contexto, admin)
    pantalla.campo_nombre_fantasia.setText("MI TIENDA BD")
    pantalla.campo_razon_social.setText("Mi Tienda BD S.A.")
    pantalla.campo_cuit_comercio.setText("30712345679")
    pantalla.campo_ingresos_brutos.setText("901-712345-6")
    pantalla.campo_inicio_actividades.setText("10/05/2022")
    pantalla.campo_domicilio.setText("Av. Santa Fe 2500")
    pantalla.campo_leyenda_pie.setText("Gracias por comprar")

    assert pantalla.ejecutar_guardado_datos_negocio() is True
    assert "base de datos" in pantalla.ultimo_mensaje.lower()

    fila = persistencia.almacen[1]
    assert fila.nombre_comercio == "MI TIENDA BD"
    assert fila.razon_social == "Mi Tienda BD S.A."
    assert fila.cuit == "30-71234567-9"
    assert fila.ingresos_brutos == "901-712345-6"
    assert fila.inicio_actividades == "10/05/2022"
    assert fila.domicilio == "Av. Santa Fe 2500"
    assert fila.leyenda_pie == "Gracias por comprar"
    assert contexto.configuracion is not None
    assert contexto.configuracion.comercio_nombre == "MI TIENDA BD"
    # .env conserva el valor viejo pero la BD siempre prevalece al recargar
    assert "COMERCIO_NOMBRE=SEMILLA ENV" in archivo_env.read_text(encoding="utf-8")

    # 3. Al reiniciar/recargar con un .env vacio prevalecen los datos de la BD
    env_vacio = dir_datos / ".env.vacio"
    env_vacio.write_text("MODO_BD=local\n", encoding="utf-8")
    cfg_nueva = cargar_o_inicializar_datos_negocio(
        persistencia,  # type: ignore[arg-type]
        cargar_configuracion(ruta_env=env_vacio),
    )
    assert cfg_nueva.comercio_nombre == "MI TIENDA BD"
    assert cfg_nueva.comercio_cuit == "30-71234567-9"
    assert cfg_nueva.comercio_ingresos_brutos == "901-712345-6"
    assert cfg_nueva.comercio_inicio_actividades == "10/05/2022"

    # 4. Reabrir la pantalla carga directamente desde BD aunque contexto tenga cfg vieja
    contexto.configuracion = cargar_configuracion(ruta_env=env_vacio)
    pantalla_recargada = PantallaConfigurarARCA(contexto, admin)
    assert pantalla_recargada.campo_nombre_fantasia.text() == "MI TIENDA BD"
    assert pantalla_recargada.campo_cuit_comercio.text() == "30-71234567-9"
    assert pantalla_recargada.campo_ingresos_brutos.text() == "901-712345-6"
    assert pantalla_recargada.campo_inicio_actividades.text() == "10/05/2022"

    # 5. Guardar ARCA tampoco pisa los datos de BD con el .env viejo
    pantalla_recargada.campo_cuit.setText("30-71234567-9")
    pantalla_recargada.spin_punto_venta.setValue(2)
    pantalla_recargada.campo_nombre_fantasia.setText("MI TIENDA ARCA")
    assert pantalla_recargada.ejecutar_guardado_configuracion() is True
    assert persistencia.almacen[1].nombre_comercio == "MI TIENDA ARCA"
    assert contexto.configuracion is not None
    assert contexto.configuracion.comercio_nombre == "MI TIENDA ARCA"
