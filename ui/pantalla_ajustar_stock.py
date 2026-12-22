"""Pantalla del caso de uso 6.9: Ajustar stock (incluye carga inicial)."""

import logging

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from logica.catalogo import ErrorCatalogo
from logica.stock import (
    DatosAjusteStock,
    ErrorStock,
    ItemCargaInicial,
)
from logica.usuarios import DatosUsuario, ErrorUsuarios
from ui.contexto import (
    ContextoServiciosUI,
    normalizar_codigo_lector,
    parsear_entero,
)
from ui.estilos import (
    configurar_formulario,
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.ajustar_stock")


class PantallaAjustarStock(QWidget):
    """Pantalla para realizar ajustes manuales y carga inicial de stock (CU 6.9)."""

    ajuste_registrado = Signal(object)
    retomar_venta_tras_ajuste = Signal(str)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.stock_actual_consultado: int | None = None
        self.ultimo_ajuste: DatosAjusteStock | None = None
        self.items_carga_inicial: list[ItemCargaInicial] = []
        self.ultimos_ajustes_lote: list[DatosAjusteStock] = []
        self.invocado_desde_venta: bool = False
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        titulo = QLabel("Ajustar stock y carga inicial")
        estilizar_titulo_pantalla(titulo)
        diseno.addWidget(titulo)

        # Ajuste individual (Pasos 1 a 5)
        grupo_individual = QGroupBox(
            "1. Ajuste individual por codigo (lector de codigo de barras o teclado)",
            self,
        )
        form_ind = QFormLayout(grupo_individual)
        configurar_formulario(form_ind)

        fila_codigo = QHBoxLayout()
        self.campo_codigo = QLineEdit(grupo_individual)
        self.campo_codigo.setPlaceholderText(
            "Escanear codigo de barras (Enter) o escribir codigo..."
        )
        self.campo_codigo.returnPressed.connect(self.buscar_stock_producto)
        self.boton_buscar = QPushButton(
            "Consultar stock actual", grupo_individual
        )
        estilizar_boton(self.boton_buscar, "primario")
        self.boton_buscar.clicked.connect(self.buscar_stock_producto)
        fila_codigo.addWidget(self.campo_codigo, stretch=1)
        fila_codigo.addWidget(self.boton_buscar)

        self.etiqueta_detalle_producto = QLabel(
            "Stock actual: -", grupo_individual
        )
        self.etiqueta_detalle_producto.setProperty("rol", "badge_saldo")
        self.etiqueta_detalle_producto.setWordWrap(True)
        self.etiqueta_detalle_producto.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        self.etiqueta_detalle_producto.setMinimumHeight(36)

        self.campo_cantidad_nueva = QLineEdit(grupo_individual)
        self.campo_cantidad_nueva.setPlaceholderText(
            "Nueva cantidad de stock (entero >= 0)"
        )
        self.campo_cantidad_nueva.returnPressed.connect(
            self._al_presionar_enter_cantidad_individual
        )

        self.campo_motivo = QLineEdit(grupo_individual)
        self.campo_motivo.setPlaceholderText(
            "Motivo del ajuste (ej: Recuento fisico / Carga inicial)"
        )
        self.campo_motivo.returnPressed.connect(
            self.confirmar_ajuste_individual
        )

        self.casilla_es_carga_inicial = QCheckBox(
            "Marcar como carga inicial de puesta en marcha", grupo_individual
        )

        fila_botones_ind = QHBoxLayout()
        self.boton_confirmar_ajuste = QPushButton(
            "Confirmar ajuste de stock", grupo_individual
        )
        estilizar_boton(self.boton_confirmar_ajuste, "exito")
        self.boton_confirmar_ajuste.clicked.connect(
            self.confirmar_ajuste_individual
        )
        fila_botones_ind.addWidget(self.boton_confirmar_ajuste)
        fila_botones_ind.addStretch(1)

        form_ind.addRow("Codigo de producto:", fila_codigo)
        form_ind.addRow("Disponibilidad:", self.etiqueta_detalle_producto)
        form_ind.addRow("Nueva cantidad:", self.campo_cantidad_nueva)
        form_ind.addRow("Motivo:", self.campo_motivo)
        form_ind.addRow(self.casilla_es_carga_inicial)
        form_ind.addRow(fila_botones_ind)
        diseno.addWidget(grupo_individual)

        # Extension 3a: Carga inicial de multiples productos (seccion desplegable)
        self.grupo_lote = QFrame(self)
        self.grupo_lote.setObjectName("grupo_lote_desplegable")
        self.grupo_lote.setStyleSheet(
            "QFrame#grupo_lote_desplegable {"
            "  background-color: #FFFFFF;"
            "  border: 1.5px solid #E2E8F0;"
            "  border-radius: 12px;"
            "}"
        )
        layout_contenedor_lote = QVBoxLayout(self.grupo_lote)
        layout_contenedor_lote.setContentsMargins(12, 10, 12, 10)
        layout_contenedor_lote.setSpacing(8)

        self.boton_toggle_lote = QPushButton(self.grupo_lote)
        self.boton_toggle_lote.setCheckable(True)
        self.boton_toggle_lote.setChecked(False)
        self.boton_toggle_lote.setCursor(Qt.CursorShape.PointingHandCursor)
        self.boton_toggle_lote.setStyleSheet(
            "QPushButton {"
            "  background-color: #EFF6FF;"
            "  color: #1D4ED8;"
            "  border: 1px solid #BFDBFE;"
            "  border-radius: 8px;"
            "  padding: 7px 12px;"
            "  text-align: left;"
            "  font-size: 12px;"
            "  font-weight: 700;"
            "}"
            "QPushButton:hover {"
            "  background-color: #DBEAFE;"
            "}"
        )
        self.boton_toggle_lote.toggled.connect(self._al_alternar_panel_lote)
        layout_contenedor_lote.addWidget(self.boton_toggle_lote)

        self.panel_lote = QWidget(self.grupo_lote)
        self.panel_lote.setObjectName("panel_lote_contenido")
        self.panel_lote.setStyleSheet(
            "QWidget#panel_lote_contenido { background-color: transparent; }"
        )
        diseno_lote = QVBoxLayout(self.panel_lote)
        diseno_lote.setContentsMargins(0, 4, 0, 0)

        fila_agregar_lote = QHBoxLayout()
        self.campo_lote_codigo = QLineEdit(self.panel_lote)
        self.campo_lote_codigo.setPlaceholderText("Codigo de producto")
        self.campo_lote_codigo.returnPressed.connect(
            self._al_presionar_enter_lote_codigo
        )
        self.campo_lote_cantidad = QLineEdit(self.panel_lote)
        self.campo_lote_cantidad.setPlaceholderText("Cantidad inicial")
        self.campo_lote_cantidad.returnPressed.connect(
            self.agregar_item_carga_inicial
        )
        self.campo_lote_motivo = QLineEdit(self.panel_lote)
        self.campo_lote_motivo.setText("Carga inicial")
        self.campo_lote_motivo.returnPressed.connect(
            self.agregar_item_carga_inicial
        )
        self.boton_agregar_lote = QPushButton(
            "Agregar a la lista", self.panel_lote
        )
        estilizar_boton(self.boton_agregar_lote, "primario")
        self.boton_agregar_lote.clicked.connect(
            self.agregar_item_carga_inicial
        )

        fila_agregar_lote.addWidget(self.campo_lote_codigo, stretch=1)
        fila_agregar_lote.addWidget(self.campo_lote_cantidad)
        fila_agregar_lote.addWidget(self.campo_lote_motivo, stretch=1)
        fila_agregar_lote.addWidget(self.boton_agregar_lote)
        diseno_lote.addLayout(fila_agregar_lote)

        self.tabla_lote = QTableWidget(0, 3, self.panel_lote)
        self.tabla_lote.setHorizontalHeaderLabels(
            ["Codigo", "Cantidad inicial", "Motivo"]
        )
        self.tabla_lote.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_lote.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        estilizar_tabla(self.tabla_lote)
        self.tabla_lote.setMinimumHeight(130)
        diseno_lote.addWidget(self.tabla_lote)

        fila_acciones_lote = QHBoxLayout()
        self.boton_confirmar_lote = QPushButton(
            "Confirmar carga inicial del lote", self.panel_lote
        )
        estilizar_boton(self.boton_confirmar_lote, "exito")
        self.boton_confirmar_lote.clicked.connect(
            self.confirmar_carga_inicial_lote
        )
        self.boton_limpiar_lote = QPushButton("Vaciar lista", self.panel_lote)
        estilizar_boton(self.boton_limpiar_lote, "secundario")
        self.boton_limpiar_lote.clicked.connect(self.limpiar_lote)
        fila_acciones_lote.addStretch(1)
        fila_acciones_lote.addWidget(self.boton_confirmar_lote)
        fila_acciones_lote.addWidget(self.boton_limpiar_lote)
        diseno_lote.addLayout(fila_acciones_lote)

        layout_contenedor_lote.addWidget(self.panel_lote)
        self._al_alternar_panel_lote(False)
        diseno.addWidget(self.grupo_lote)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        self.etiqueta_estado.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        diseno.addWidget(self.etiqueta_estado)
        diseno.addStretch(1)

    def _al_alternar_panel_lote(self, abierto: bool) -> None:
        """Muestra u oculta el panel de carga inicial por lote al desplegar el encabezado."""
        self.panel_lote.setVisible(abierto)
        flecha = "▼" if abierto else "▶"
        self.boton_toggle_lote.setText(
            f"{flecha}  2. Variante de carga inicial por lote (Extension 3a)"
        )

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario

    def preparar_ajuste_desde_venta(self, codigo_producto: str) -> None:
        """Extension *a: Prepara la pantalla cuando se invoca desde una venta bloqueada por stock 0."""
        self.invocado_desde_venta = True
        self.campo_codigo.setText(codigo_producto)
        self.campo_motivo.setText("Ajuste desde venta por stock 0")
        self.buscar_stock_producto()
        self.campo_cantidad_nueva.setFocus()

    def buscar_stock_producto(self) -> int | None:
        """Pasos 2 y 3: Busca el producto por codigo y muestra el stock actual."""
        codigo = normalizar_codigo_lector(self.campo_codigo.text())
        self.campo_codigo.setText(codigo)
        try:
            stock_actual = self._contexto.gestion_stock.obtener_stock_actual(
                codigo,
                actor_id=self._usuario.id,
            )
        except (ErrorStock, ErrorUsuarios) as exc:
            logger.warning("Producto no encontrado al buscar stock en UI: %s", exc)
            self.stock_actual_consultado = None
            self.etiqueta_detalle_producto.setText("Stock actual: -")
            self._mostrar_error(str(exc))
            return None

        nombre_extra = ""
        try:
            prod = self._contexto.gestion_catalogo.obtener_producto(
                codigo, actor_id=self._usuario.id
            )
            nombre_extra = f" ({prod.nombre} - Talle {prod.talle})"
        except (ErrorCatalogo, ErrorUsuarios):
            pass

        self.stock_actual_consultado = stock_actual
        self.etiqueta_detalle_producto.setText(
            f"Stock actual de '{codigo}'{nombre_extra}: {stock_actual} unidad(es)"
        )
        self._mostrar_exito(
            f"Producto '{codigo}' localizado. Stock actual: {stock_actual}."
        )
        self.campo_cantidad_nueva.setFocus()
        return stock_actual

    def _al_presionar_enter_cantidad_individual(self) -> None:
        if (
            not self.campo_motivo.text().strip()
            and not self.casilla_es_carga_inicial.isChecked()
        ):
            self.campo_motivo.setFocus()
            return
        self.confirmar_ajuste_individual()

    def _al_presionar_enter_lote_codigo(self) -> None:
        codigo = normalizar_codigo_lector(self.campo_lote_codigo.text())
        self.campo_lote_codigo.setText(codigo)
        if not self.campo_lote_cantidad.text().strip():
            self.campo_lote_cantidad.setFocus()
            return
        self.agregar_item_carga_inicial()

    def confirmar_ajuste_individual(self) -> DatosAjusteStock | None:
        """Pasos 4 y 5: Actualiza el stock y registra el ajuste."""
        codigo = normalizar_codigo_lector(self.campo_codigo.text())
        self.campo_codigo.setText(codigo)
        try:
            cantidad_nueva = parsear_entero(
                self.campo_cantidad_nueva.text(), "cantidad_nueva"
            )
        except ValueError as exc:
            self._mostrar_error(str(exc))
            return None

        motivo = self.campo_motivo.text()
        es_inicial = self.casilla_es_carga_inicial.isChecked()

        try:
            ajuste = self._contexto.gestion_stock.ajustar_stock(
                codigo_producto=codigo,
                cantidad_nueva=cantidad_nueva,
                motivo=motivo,
                actor_id=self._usuario.id,
                es_carga_inicial=es_inicial,
            )
        except (ErrorStock, ErrorUsuarios) as exc:
            logger.warning("Rechazo de ajuste de stock en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultimo_ajuste = ajuste
        self.stock_actual_consultado = ajuste.cantidad_nueva
        self.etiqueta_detalle_producto.setText(
            f"Stock actual de '{ajuste.codigo_producto}': {ajuste.cantidad_nueva} unidad(es)"
        )
        self._mostrar_exito(
            f"Ajuste registrado para '{ajuste.codigo_producto}': "
            f"{ajuste.cantidad_anterior} -> {ajuste.cantidad_nueva} ({ajuste.motivo})."
        )
        self.ajuste_registrado.emit(ajuste)

        if self.invocado_desde_venta:
            self.invocado_desde_venta = False
            self.retomar_venta_tras_ajuste.emit(ajuste.codigo_producto)

        return ajuste

    def agregar_item_carga_inicial(self) -> ItemCargaInicial | None:
        """Extension 3a: Agrega un renglon a la lista de carga inicial."""
        codigo = normalizar_codigo_lector(self.campo_lote_codigo.text())
        self.campo_lote_codigo.setText(codigo)
        if not codigo:
            self._mostrar_error("Ingrese el codigo del producto.")
            return None
        try:
            cantidad = parsear_entero(
                self.campo_lote_cantidad.text(), "cantidad"
            )
        except ValueError as exc:
            self._mostrar_error(str(exc))
            return None

        motivo = self.campo_lote_motivo.text().strip() or "Carga inicial"
        item = ItemCargaInicial(
            codigo_producto=codigo,
            cantidad=cantidad,
            motivo=motivo,
        )
        self.items_carga_inicial.append(item)
        self._refrescar_tabla_lote()
        self.campo_lote_codigo.clear()
        self.campo_lote_cantidad.clear()
        self.campo_lote_codigo.setFocus()
        self._mostrar_exito(
            f"Producto '{codigo}' ({cantidad} u.) agregado al lote de carga inicial."
        )
        return item

    def confirmar_carga_inicial_lote(self) -> list[DatosAjusteStock] | None:
        """Extension 3a: Ejecuta la carga inicial para todos los items de la lista."""
        try:
            ajustes = self._contexto.gestion_stock.cargar_stock_inicial(
                self.items_carga_inicial,
                actor_id=self._usuario.id,
            )
        except (ErrorStock, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.ultimos_ajustes_lote = ajustes
        self.limpiar_lote()
        self._mostrar_exito(
            f"Carga inicial completada para {len(ajustes)} producto(s)."
        )
        return ajustes

    def limpiar_lote(self) -> None:
        """Vacia la lista de carga inicial."""
        self.items_carga_inicial.clear()
        self.tabla_lote.setRowCount(0)

    def _refrescar_tabla_lote(self) -> None:
        self.tabla_lote.setRowCount(len(self.items_carga_inicial))
        for fila, item in enumerate(self.items_carga_inicial):
            self.tabla_lote.setItem(
                fila, 0, QTableWidgetItem(item.codigo_producto)
            )
            self.tabla_lote.setItem(
                fila, 1, QTableWidgetItem(str(item.cantidad))
            )
            self.tabla_lote.setItem(fila, 2, QTableWidgetItem(item.motivo))

    def _mostrar_error(self, mensaje: str) -> None:
        self.ultimo_error = mensaje
        self.ultimo_mensaje = ""
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=True)

    def _mostrar_exito(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=False)
