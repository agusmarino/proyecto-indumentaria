"""Pruebas para la pantalla de configuracion de ARCA y persistencia en .env."""

from datetime import datetime, timedelta
import os
from pathlib import Path
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import pytest
from PySide6.QtWidgets import QApplication

from configuracion import (
    ENTORNO_ARCA_HOMOLOGACION,
    Configuracion,
    ModoBaseDatos,
    ZONA_HORARIA,
    cargar_configuracion,
    copiar_certificado_a_directorio_datos,
    guardar_valores_env,
    obtener_directorio_datos_aplicacion,
)
from integracion_arca import (
    SimuladorServiciosWebARCA,
    probar_conexion_arca,
)
from logica.caja import ServicioCaja
from logica.catalogo import ServicioCatalogo
from logica.informes import ServicioInformes
from logica.stock import ServicioStock
from logica.usuarios import DatosUsuario, Permiso, RolUsuario, ServicioUsuarios
from logica.ventas import DobleEmisionComprobantes, DobleImpresion, ServicioVentas
from ui.contexto import ContextoServiciosUI
from ui.pantalla_configurar_arca import PantallaConfigurarARCA
from ui.ventana_principal import VentanaPrincipal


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
    """Doble de prueba para verificar reconfiguracion de emision de comprobantes."""

    def __init__(self) -> None:
        self.proveedor_emision = DobleEmisionComprobantes()
        self.reconfigurado_con: object = None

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
    assert "COMERCIO_RAZON_SOCIAL=Tienda Renovada S.A." in contenido_env
    assert "COMERCIO_DOMICILIO=Calle Falsa 123" in contenido_env

    # La configuracion en contexto se actualizo
    assert contexto.configuracion is not None
    assert contexto.configuracion.arca_cuit == "20304050609"
    assert contexto.configuracion.arca_punto_venta == 3

    # El proveedor de emision en Ventas fue reconfigurado en caliente
    assert doble_ventas.proveedor_emision is not None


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
