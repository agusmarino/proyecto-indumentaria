"""Pantalla del caso de uso 6.5: Consultar productos, stock y precios."""

import logging

from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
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

from logica.catalogo import DatosProductoCatalogo, ErrorCatalogo
from logica.usuarios import DatosUsuario, ErrorUsuarios, RolUsuario
from ui.contexto import (
    ContextoServiciosUI,
    formatear_moneda,
    normalizar_codigo_lector,
)
from ui.estilos import (
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.consulta_catalogo")


class PantallaConsultarCatalogo(QWidget):
    """Pantalla de solo lectura para consultar productos, stock y precios (CU 6.5)."""

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.productos_mostrados: list[DatosProductoCatalogo] = []
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()
        self.aplicar_permisos_rol()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        titulo = QLabel("Consultar productos, stock y precios")
        estilizar_titulo_pantalla(titulo)
        diseno.addWidget(titulo)

        fila_busqueda = QHBoxLayout()
        self.campo_criterio = QLineEdit(self)
        self.campo_criterio.setPlaceholderText(
            "Escanear codigo de barras o buscar por codigo, nombre o categoria..."
        )
        self.campo_criterio.returnPressed.connect(self._al_presionar_enter_busqueda)

        self.casilla_incluir_desactivados = QCheckBox(
            "Incluir desactivados", self
        )
        self.casilla_incluir_desactivados.toggled.connect(self.buscar_productos)

        self.boton_buscar = QPushButton("Buscar", self)
        estilizar_boton(self.boton_buscar, "primario")
        self.boton_buscar.clicked.connect(self.buscar_productos)

        self.boton_limpiar = QPushButton("Mostrar todos", self)
        estilizar_boton(self.boton_limpiar, "secundario")
        self.boton_limpiar.clicked.connect(self.limpiar_busqueda)

        fila_busqueda.addWidget(self.campo_criterio, stretch=1)
        fila_busqueda.addWidget(self.casilla_incluir_desactivados)
        fila_busqueda.addWidget(self.boton_buscar)
        fila_busqueda.addWidget(self.boton_limpiar)
        diseno.addLayout(fila_busqueda)

        self.tabla_productos = QTableWidget(0, 8, self)
        self.tabla_productos.setHorizontalHeaderLabels(
            [
                "Codigo",
                "Nombre",
                "Categoria",
                "Talle",
                "Precio venta",
                "Stock",
                "Precio compra",
                "Estado",
            ]
        )
        self.tabla_productos.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_productos.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.tabla_productos.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        estilizar_tabla(self.tabla_productos)
        diseno.addWidget(self.tabla_productos, stretch=1)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario autenticado y ajusta la visibilidad segun el rol."""
        self._usuario = usuario
        self.aplicar_permisos_rol()

    def aplicar_permisos_rol(self) -> None:
        """Oculta o muestra opciones y columnas exclusivas del Administrador."""
        es_admin = self._usuario.rol == RolUsuario.ADMINISTRADOR
        self.casilla_incluir_desactivados.setVisible(es_admin)
        if not es_admin:
            self.casilla_incluir_desactivados.setChecked(False)
        self.tabla_productos.setColumnHidden(6, not es_admin)
        self.tabla_productos.setColumnHidden(7, not es_admin)

    def _al_presionar_enter_busqueda(self) -> None:
        """Ejecuta la busqueda al recibir Enter del teclado o del lector de codigos."""
        self.campo_criterio.setText(
            normalizar_codigo_lector(self.campo_criterio.text())
        )
        self.buscar_productos()
        self.campo_criterio.selectAll()
        self.campo_criterio.setFocus()

    def limpiar_busqueda(self) -> list[DatosProductoCatalogo]:
        """Limpia el criterio y consulta todos los productos activos."""
        self.campo_criterio.clear()
        return self.buscar_productos()

    def buscar_productos(self) -> list[DatosProductoCatalogo]:
        """Consulta el catalogo a traves de GestionCatalogo.consultar_productos."""
        criterio = self.campo_criterio.text()
        incluir_inactivos = (
            self.casilla_incluir_desactivados.isChecked()
            and self._usuario.rol == RolUsuario.ADMINISTRADOR
        )

        try:
            resultados = self._contexto.gestion_catalogo.consultar_productos(
                criterio=criterio,
                actor_id=self._usuario.id,
                incluir_desactivados=incluir_inactivos,
            )
        except (ErrorCatalogo, ErrorUsuarios) as exc:
            logger.warning("Error al consultar catalogo en UI: %s", exc)
            self.ultimo_error = str(exc)
            self.ultimo_mensaje = ""
            mostrar_mensaje_estado(
                self.etiqueta_estado, str(exc), es_error=True
            )
            return []

        self.productos_mostrados = resultados
        self._poblar_tabla(resultados)

        if not resultados:
            mensaje = "No se encontraron productos que coincidan con la busqueda."
            self.ultimo_mensaje = mensaje
            self.ultimo_error = ""
            self.etiqueta_estado.setStyleSheet(
                "background-color: #FFFBEB; color: #B45309; "
                "border: 1.5px solid #FCD34D; border-radius: 8px; "
                "padding: 8px 12px; font-weight: 700;"
            )
            self.etiqueta_estado.setText(mensaje)
        else:
            mensaje = f"Se encontraron {len(resultados)} producto(s)."
            self.ultimo_mensaje = mensaje
            self.ultimo_error = ""
            mostrar_mensaje_estado(
                self.etiqueta_estado, mensaje, es_error=False
            )

        return resultados

    def _poblar_tabla(self, productos: list[DatosProductoCatalogo]) -> None:
        self.tabla_productos.setRowCount(len(productos))
        for fila, prod in enumerate(productos):
            valores = [
                prod.codigo,
                prod.nombre,
                prod.categoria,
                prod.talle,
                formatear_moneda(prod.precio_venta),
                str(prod.stock),
                formatear_moneda(prod.precio_compra),
                "Activo" if prod.activo else "Desactivado",
            ]
            for col, texto in enumerate(valores):
                self.tabla_productos.setItem(
                    fila, col, QTableWidgetItem(texto)
                )
