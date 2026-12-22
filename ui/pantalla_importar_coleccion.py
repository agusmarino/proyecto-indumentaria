"""Pantalla del caso de uso 6.6: Importar coleccion de proveedor."""

import logging
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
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

from logica.catalogo import ResumenImportacion
from logica.usuarios import DatosUsuario
from ui.contexto import ContextoServiciosUI
from ui.estilos import (
    configurar_formulario,
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.importar_coleccion")


class PantallaImportarColeccion(QWidget):
    """Pantalla para importar el archivo de coleccion de un proveedor (CU 6.6)."""

    coleccion_importada = Signal(object)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.ultimo_resumen: ResumenImportacion | None = None
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        titulo = QLabel("Importar coleccion de proveedor")
        estilizar_titulo_pantalla(titulo)
        diseno.addWidget(titulo)

        grupo_archivo = QGroupBox(
            "Seleccion de archivo de coleccion (TXT ancho fijo / CSV)", self
        )
        formulario = QFormLayout(grupo_archivo)
        configurar_formulario(formulario)

        fila_ruta = QHBoxLayout()
        self.campo_ruta_archivo = QLineEdit(grupo_archivo)
        self.campo_ruta_archivo.setPlaceholderText(
            "Ruta al archivo de la coleccion..."
        )
        self.boton_examinar = QPushButton("Examinar...", grupo_archivo)
        estilizar_boton(self.boton_examinar, "secundario")
        self.boton_examinar.clicked.connect(self.seleccionar_archivo_dialogo)
        fila_ruta.addWidget(self.campo_ruta_archivo, stretch=1)
        fila_ruta.addWidget(self.boton_examinar)

        self.campo_categoria_defecto = QLineEdit(grupo_archivo)
        self.campo_categoria_defecto.setPlaceholderText(
            "Categoria por defecto (opcional si el archivo no la incluye)"
        )

        self.boton_importar = QPushButton(
            "Importar coleccion", grupo_archivo
        )
        estilizar_boton(self.boton_importar, "exito")
        self.boton_importar.clicked.connect(self.ejecutar_importacion)

        formulario.addRow("Archivo:", fila_ruta)
        formulario.addRow(
            "Categoria por defecto:", self.campo_categoria_defecto
        )
        formulario.addRow(self.boton_importar)
        diseno.addWidget(grupo_archivo)

        grupo_resumen = QGroupBox("Resumen de importacion", self)
        diseno_resumen = QVBoxLayout(grupo_resumen)
        self.etiqueta_resumen = QLabel(
            "Creados: 0 | Actualizados: 0 | Con error: 0", grupo_resumen
        )
        self.etiqueta_resumen.setProperty("rol", "banner_totales")
        diseno_resumen.addWidget(self.etiqueta_resumen)

        self.tabla_errores = QTableWidget(0, 3, grupo_resumen)
        self.tabla_errores.setHorizontalHeaderLabels(
            ["Fila", "Codigo leido", "Motivo del error"]
        )
        self.tabla_errores.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_errores.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        estilizar_tabla(self.tabla_errores)
        diseno_resumen.addWidget(self.tabla_errores)
        diseno.addWidget(grupo_resumen, stretch=1)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario

    def seleccionar_archivo_dialogo(self) -> None:
        """Abre un dialogo para elegir el archivo de coleccion."""
        ruta, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar archivo de coleccion",
            "",
            "Archivos de coleccion (*.txt *.csv);;Archivos de texto (*.txt);;Archivos CSV (*.csv);;Todos los archivos (*.*)",
        )
        if ruta:
            self.campo_ruta_archivo.setText(ruta)

    def ejecutar_importacion(self) -> ResumenImportacion | None:
        """Orquesta la importacion delegando en GestionCatalogo.importar_coleccion (CU 6.6)."""
        ruta_texto = self.campo_ruta_archivo.text().strip()
        if not ruta_texto:
            self._mostrar_error("Seleccione un archivo para importar.")
            return None

        cat_defecto = self.campo_categoria_defecto.text().strip() or None

        self.boton_importar.setEnabled(False)
        self.boton_examinar.setEnabled(False)
        self.campo_ruta_archivo.setEnabled(False)
        self.campo_categoria_defecto.setEnabled(False)
        self.boton_importar.setText("Importando colección...")
        self.etiqueta_estado.setText("Iniciando importación...")
        app = QApplication.instance()
        if app is not None:
            app.processEvents()

        def _actualizar_progreso(procesados: int, total: int) -> None:
            self.etiqueta_estado.setText(f"Importando registros: {procesados} de {total}...")
            if app is not None:
                app.processEvents()

        try:
            resumen = self._contexto.gestion_catalogo.importar_coleccion(
                Path(ruta_texto),
                actor_id=self._usuario.id,
                categoria_por_defecto=cat_defecto,
                callback_progreso=_actualizar_progreso,
            )
        except Exception as exc:  # noqa: BLE001 - Informa errores de archivo/permisos sin importar importacion
            logger.warning("Rechazo de importacion de coleccion en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None
        finally:
            self.boton_importar.setEnabled(True)
            self.boton_examinar.setEnabled(True)
            self.campo_ruta_archivo.setEnabled(True)
            self.campo_categoria_defecto.setEnabled(True)
            self.boton_importar.setText("Importar coleccion")
            if app is not None:
                app.processEvents()

        self.ultimo_resumen = resumen
        self.etiqueta_resumen.setText(
            f"Creados: {resumen.creados} | "
            f"Actualizados: {resumen.actualizados} | "
            f"Con error: {resumen.con_error}"
        )

        self.tabla_errores.setRowCount(len(resumen.errores))
        for fila, err in enumerate(resumen.errores):
            self.tabla_errores.setItem(
                fila, 0, QTableWidgetItem(str(err.numero_fila))
            )
            self.tabla_errores.setItem(
                fila, 1, QTableWidgetItem(str(err.codigo_crudo))
            )
            self.tabla_errores.setItem(
                fila, 2, QTableWidgetItem(str(err.motivo))
            )

        self._mostrar_exito(
            f"Importacion finalizada: {resumen.creados} creados, "
            f"{resumen.actualizados} actualizados, {resumen.con_error} con error."
        )
        self.coleccion_importada.emit(resumen)
        return resumen

    def _mostrar_error(self, mensaje: str) -> None:
        self.ultimo_error = mensaje
        self.ultimo_mensaje = ""
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=True)

    def _mostrar_exito(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=False)
