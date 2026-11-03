"""Dialogo de inicio de sesion y alta del primer Administrador (Precondicion y CU 6.13)."""

import logging

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from logica.usuarios import (
    DatosUsuario,
    ErrorUsuarios,
    GestionUsuarios,
    RolUsuario,
)
from ui.estilos import (
    aplicar_tema_aplicacion,
    estilizar_boton,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.autenticacion")


class DialogoInicioSesion(QDialog):
    """Pantalla de autenticacion de usuario y registro inicial del primer Administrador."""

    sesion_iniciada = Signal(object)

    def __init__(
        self,
        gestion_usuarios: GestionUsuarios,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._gestion_usuarios = gestion_usuarios
        self.usuario_autenticado: DatosUsuario | None = None
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        aplicar_tema_aplicacion(self)
        self.setWindowTitle("Iniciar sesion - Sistema de Indumentaria")
        self.setMinimumWidth(460)
        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        diseno_principal = QVBoxLayout(self)
        diseno_principal.setContentsMargins(20, 18, 20, 18)
        diseno_principal.setSpacing(12)

        titulo = QLabel("Acceso al Sistema de Gestion")
        estilizar_titulo_pantalla(titulo)
        diseno_principal.addWidget(titulo)

        self.pestanas = QTabWidget(self)
        self.pestanas.addTab(self._crear_panel_login(), "Ingresar")
        self.pestanas.addTab(
            self._crear_panel_primer_administrador(),
            "Primer Administrador",
        )
        diseno_principal.addWidget(self.pestanas)

        self.etiqueta_estado = QLabel("")
        self.etiqueta_estado.setWordWrap(True)
        diseno_principal.addWidget(self.etiqueta_estado)

    def _crear_panel_login(self) -> QWidget:
        contenedor = QWidget(self)
        diseno = QVBoxLayout(contenedor)

        grupo = QGroupBox("Credenciales de usuario", contenedor)
        formulario = QFormLayout(grupo)

        self.campo_identificador = QLineEdit(grupo)
        self.campo_identificador.setPlaceholderText("Usuario / identificador")
        self.campo_clave = QLineEdit(grupo)
        self.campo_clave.setEchoMode(QLineEdit.EchoMode.Password)
        self.campo_clave.setPlaceholderText("Clave de acceso")

        self.campo_identificador.returnPressed.connect(self.campo_clave.setFocus)
        self.campo_clave.returnPressed.connect(self.iniciar_sesion)

        formulario.addRow("Identificador:", self.campo_identificador)
        formulario.addRow("Clave:", self.campo_clave)
        diseno.addWidget(grupo)

        fila_botones = QHBoxLayout()
        fila_botones.setSpacing(10)
        self.boton_ingresar = QPushButton("Iniciar sesion", contenedor)
        estilizar_boton(self.boton_ingresar, "primario")
        self.boton_ingresar.clicked.connect(self.iniciar_sesion)
        self.boton_cancelar = QPushButton("Salir", contenedor)
        estilizar_boton(self.boton_cancelar, "secundario")
        self.boton_cancelar.clicked.connect(self.reject)
        fila_botones.addWidget(self.boton_ingresar)
        fila_botones.addWidget(self.boton_cancelar)
        diseno.addLayout(fila_botones)

        return contenedor

    def _crear_panel_primer_administrador(self) -> QWidget:
        contenedor = QWidget(self)
        diseno = QVBoxLayout(contenedor)

        grupo = QGroupBox(
            "Alta inicial del primer Administrador (solo instalacion nueva)",
            contenedor,
        )
        formulario = QFormLayout(grupo)

        self.campo_admin_identificador = QLineEdit(grupo)
        self.campo_admin_identificador.setPlaceholderText("Ej: admin")
        self.campo_admin_nombre = QLineEdit(grupo)
        self.campo_admin_nombre.setPlaceholderText("Nombre completo")
        self.campo_admin_clave = QLineEdit(grupo)
        self.campo_admin_clave.setEchoMode(QLineEdit.EchoMode.Password)
        self.campo_admin_clave.setPlaceholderText("Clave inicial")

        self.campo_admin_clave.returnPressed.connect(
            self.registrar_primer_administrador
        )

        formulario.addRow("Identificador:", self.campo_admin_identificador)
        formulario.addRow("Nombre:", self.campo_admin_nombre)
        formulario.addRow("Clave:", self.campo_admin_clave)
        diseno.addWidget(grupo)

        self.boton_crear_primer_admin = QPushButton(
            "Crear primer Administrador e ingresar",
            contenedor,
        )
        estilizar_boton(self.boton_crear_primer_admin, "exito")
        self.boton_crear_primer_admin.clicked.connect(
            self.registrar_primer_administrador
        )
        diseno.addWidget(self.boton_crear_primer_admin)

        return contenedor

    def _mostrar_error(self, mensaje: str) -> None:
        self.ultimo_error = mensaje
        self.ultimo_mensaje = ""
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=True)

    def _mostrar_exito(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=False)

    def iniciar_sesion(self) -> DatosUsuario | None:
        """Autentica al usuario delegando en GestionUsuarios.autenticar."""
        identificador = self.campo_identificador.text()
        clave = self.campo_clave.text()
        try:
            usuario = self._gestion_usuarios.autenticar(identificador, clave)
        except ErrorUsuarios as exc:
            logger.warning("Fallo de inicio de sesion en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.usuario_autenticado = usuario
        self._mostrar_exito(f"Bienvenido/a, {usuario.nombre} ({usuario.rol.value}).")
        self.sesion_iniciada.emit(usuario)
        self.accept()
        return usuario

    def registrar_primer_administrador(self) -> DatosUsuario | None:
        """Registra el primer Administrador cuando el sistema aun no tiene usuarios."""
        identificador = self.campo_admin_identificador.text()
        nombre = self.campo_admin_nombre.text()
        clave = self.campo_admin_clave.text()
        try:
            creado = self._gestion_usuarios.crear_usuario(
                identificador=identificador,
                nombre=nombre,
                clave=clave,
                rol=RolUsuario.ADMINISTRADOR,
                actor_id=None,
            )
        except ErrorUsuarios as exc:
            logger.warning("Rechazo de alta de primer Administrador en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.usuario_autenticado = creado
        self._mostrar_exito(
            f"Primer Administrador '{creado.identificador}' creado y autenticado."
        )
        self.sesion_iniciada.emit(creado)
        self.accept()
        return creado
