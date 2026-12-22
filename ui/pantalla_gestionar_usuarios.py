"""Pantalla del caso de uso 6.13: Gestionar usuarios."""

import logging

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from logica.usuarios import DatosUsuario, ErrorUsuarios, RolUsuario
from ui.contexto import ContextoServiciosUI, formatear_fecha_hora
from ui.estilos import (
    configurar_formulario,
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.gestionar_usuarios")


class PantallaGestionarUsuarios(QWidget):
    """Pantalla exclusiva del Administrador para alta, modificacion y desactivacion de usuarios (CU 6.13)."""

    usuarios_actualizados = Signal(object)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.usuarios_listados: list[DatosUsuario] = []
        self.usuario_seleccionado: DatosUsuario | None = None
        self.ultimo_usuario_operado: DatosUsuario | None = None
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        fila_cab = QHBoxLayout()
        titulo = QLabel("Gestionar usuarios del sistema")
        estilizar_titulo_pantalla(titulo)
        self.boton_refrescar = QPushButton("Actualizar listado", self)
        estilizar_boton(self.boton_refrescar, "primario")
        self.boton_refrescar.clicked.connect(self.cargar_usuarios)
        fila_cab.addWidget(titulo)
        fila_cab.addStretch(1)
        fila_cab.addWidget(self.boton_refrescar)
        diseno.addLayout(fila_cab)

        self.tabla_usuarios = QTableWidget(0, 5, self)
        self.tabla_usuarios.setHorizontalHeaderLabels(
            ["Identificador", "Nombre", "Rol", "Estado", "Fecha de alta"]
        )
        self.tabla_usuarios.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_usuarios.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.tabla_usuarios.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        estilizar_tabla(self.tabla_usuarios)
        self.tabla_usuarios.setMinimumHeight(140)
        self.tabla_usuarios.itemSelectionChanged.connect(
            self._al_seleccionar_usuario
        )
        diseno.addWidget(self.tabla_usuarios, stretch=1)

        grupo_form = QGroupBox(
            "Operaciones: Alta, Modificacion de rol/datos y Desactivacion",
            self,
        )
        formulario = QFormLayout(grupo_form)
        configurar_formulario(formulario)

        self.campo_identificador = QLineEdit(grupo_form)
        self.campo_identificador.setPlaceholderText("Identificador de acceso")
        self.campo_nombre = QLineEdit(grupo_form)
        self.campo_nombre.setPlaceholderText("Nombre completo")
        self.combo_rol = QComboBox(grupo_form)
        self.combo_rol.addItem("Vendedor", RolUsuario.VENDEDOR.value)
        self.combo_rol.addItem("Administrador", RolUsuario.ADMINISTRADOR.value)
        self.campo_clave = QLineEdit(grupo_form)
        self.campo_clave.setEchoMode(QLineEdit.EchoMode.Password)
        self.campo_clave.setPlaceholderText(
            "Clave (obligatoria en alta; opcional al modificar)"
        )

        formulario.addRow("Identificador:", self.campo_identificador)
        formulario.addRow("Nombre:", self.campo_nombre)
        formulario.addRow("Rol:", self.combo_rol)
        formulario.addRow("Clave / Nueva clave:", self.campo_clave)

        fila_botones = QHBoxLayout()
        self.boton_crear = QPushButton("Dar de alta usuario", grupo_form)
        estilizar_boton(self.boton_crear, "exito")
        self.boton_crear.clicked.connect(self.ejecutar_alta_usuario)

        self.boton_modificar = QPushButton(
            "Guardar modificacion", grupo_form
        )
        estilizar_boton(self.boton_modificar, "primario")
        self.boton_modificar.clicked.connect(
            self.ejecutar_modificacion_usuario
        )

        self.boton_desactivar = QPushButton(
            "Desactivar usuario", grupo_form
        )
        estilizar_boton(self.boton_desactivar, "peligro")
        self.boton_desactivar.clicked.connect(
            self.ejecutar_desactivacion_usuario
        )

        self.boton_reactivar = QPushButton("Reactivar usuario", grupo_form)
        estilizar_boton(self.boton_reactivar, "advertencia")
        self.boton_reactivar.clicked.connect(
            self.ejecutar_reactivacion_usuario
        )

        self.boton_limpiar = QPushButton("Limpiar / Cancelar", grupo_form)
        estilizar_boton(self.boton_limpiar, "secundario")
        self.boton_limpiar.clicked.connect(self.limpiar_formulario)

        fila_botones.addWidget(self.boton_crear)
        fila_botones.addWidget(self.boton_modificar)
        fila_botones.addWidget(self.boton_desactivar)
        fila_botones.addWidget(self.boton_reactivar)
        fila_botones.addWidget(self.boton_limpiar)
        formulario.addRow(fila_botones)
        diseno.addWidget(grupo_form)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario

    def cargar_usuarios(self) -> list[DatosUsuario]:
        """Paso 2: Lista los usuarios registrados delegando en GestionUsuarios.listar_usuarios."""
        try:
            usuarios = self._contexto.gestion_usuarios.listar_usuarios(
                actor_id=self._usuario.id
            )
        except ErrorUsuarios as exc:
            self._mostrar_error(str(exc))
            return []

        self.usuarios_listados = usuarios
        self.tabla_usuarios.setRowCount(len(usuarios))
        for fila, usr in enumerate(usuarios):
            valores = [
                usr.identificador,
                usr.nombre,
                usr.rol.value.capitalize(),
                "Activo" if usr.activo else "Desactivado",
                formatear_fecha_hora(usr.creado_en),
            ]
            for col, texto in enumerate(valores):
                self.tabla_usuarios.setItem(
                    fila, col, QTableWidgetItem(texto)
                )
        return usuarios

    def _al_seleccionar_usuario(self) -> None:
        filas = self.tabla_usuarios.selectionModel().selectedRows()
        if not filas:
            return
        indice = filas[0].row()
        if 0 <= indice < len(self.usuarios_listados):
            self.seleccionar_usuario_para_edicion(self.usuarios_listados[indice])

    def seleccionar_usuario_para_edicion(self, usr: DatosUsuario) -> None:
        """Carga los datos del usuario seleccionado en el formulario."""
        self.usuario_seleccionado = usr
        self.campo_identificador.setText(usr.identificador)
        self.campo_nombre.setText(usr.nombre)
        idx = self.combo_rol.findData(usr.rol.value)
        if idx >= 0:
            self.combo_rol.setCurrentIndex(idx)
        self.campo_clave.clear()

    def limpiar_formulario(self) -> None:
        """Cancela la operacion en curso y limpia el formulario."""
        self.usuario_seleccionado = None
        self.campo_identificador.clear()
        self.campo_nombre.clear()
        self.campo_clave.clear()
        self.tabla_usuarios.clearSelection()

    def ejecutar_alta_usuario(self) -> DatosUsuario | None:
        """Paso 3 (Alta): Crea un nuevo usuario con su rol."""
        rol_val = str(
            self.combo_rol.currentData() or RolUsuario.VENDEDOR.value
        )
        try:
            creado = self._contexto.gestion_usuarios.crear_usuario(
                identificador=self.campo_identificador.text(),
                nombre=self.campo_nombre.text(),
                clave=self.campo_clave.text(),
                rol=rol_val,
                actor_id=self._usuario.id,
            )
        except ErrorUsuarios as exc:
            logger.warning("Rechazo de alta de usuario en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultimo_usuario_operado = creado
        self.usuario_seleccionado = creado
        self.cargar_usuarios()
        self._mostrar_exito(
            f"Usuario '{creado.identificador}' creado con rol '{creado.rol.value}'."
        )
        self.usuarios_actualizados.emit(creado)
        return creado

    def ejecutar_modificacion_usuario(self) -> DatosUsuario | None:
        """Paso 3 (Modificacion): Modifica nombre, rol y/o clave del usuario seleccionado."""
        if self.usuario_seleccionado is None:
            self._mostrar_error("Seleccione un usuario de la tabla para modificar.")
            return None

        rol_val = str(
            self.combo_rol.currentData() or RolUsuario.VENDEDOR.value
        )
        nueva_clave = self.campo_clave.text() or None

        try:
            modificado = self._contexto.gestion_usuarios.modificar_usuario(
                self.usuario_seleccionado.id,
                actor_id=self._usuario.id,
                nombre=self.campo_nombre.text(),
                rol=rol_val,
                nueva_clave=nueva_clave,
            )
        except ErrorUsuarios as exc:
            logger.warning("Rechazo de modificacion de usuario en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultimo_usuario_operado = modificado
        self.usuario_seleccionado = modificado
        self.cargar_usuarios()
        self._mostrar_exito(
            f"Usuario '{modificado.identificador}' modificado (Rol: {modificado.rol.value})."
        )
        self.usuarios_actualizados.emit(modificado)
        return modificado

    def ejecutar_desactivacion_usuario(self) -> DatosUsuario | None:
        """Paso 3 (Desactivacion): Desactiva al usuario seleccionado conservando su historial."""
        if self.usuario_seleccionado is None:
            self._mostrar_error("Seleccione un usuario de la tabla para desactivar.")
            return None

        try:
            desactivado = self._contexto.gestion_usuarios.desactivar_usuario(
                self.usuario_seleccionado.id,
                actor_id=self._usuario.id,
            )
        except ErrorUsuarios as exc:
            logger.warning("Rechazo de desactivacion de usuario en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultimo_usuario_operado = desactivado
        self.usuario_seleccionado = desactivado
        self.cargar_usuarios()
        self._mostrar_exito(
            f"Usuario '{desactivado.identificador}' desactivado."
        )
        self.usuarios_actualizados.emit(desactivado)
        return desactivado

    def ejecutar_reactivacion_usuario(self) -> DatosUsuario | None:
        """Reactiva un usuario previamente desactivado."""
        if self.usuario_seleccionado is None:
            self._mostrar_error("Seleccione un usuario de la tabla para reactivar.")
            return None

        try:
            reactivado = self._contexto.gestion_usuarios.reactivar_usuario(
                self.usuario_seleccionado.id,
                actor_id=self._usuario.id,
            )
        except ErrorUsuarios as exc:
            self._mostrar_error(str(exc))
            return None

        self.ultimo_usuario_operado = reactivado
        self.usuario_seleccionado = reactivado
        self.cargar_usuarios()
        self._mostrar_exito(
            f"Usuario '{reactivado.identificador}' reactivado."
        )
        self.usuarios_actualizados.emit(reactivado)
        return reactivado

    def _mostrar_error(self, mensaje: str) -> None:
        self.ultimo_error = mensaje
        self.ultimo_mensaje = ""
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=True)

    def _mostrar_exito(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=False)
