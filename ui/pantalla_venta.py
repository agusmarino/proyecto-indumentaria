"""Pantalla del caso de uso 6.1: Realizar una venta (con lector de codigos y atajos de teclado)."""

from collections.abc import Sequence
from decimal import Decimal
import logging

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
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
    QSpinBox,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from uuid import UUID

from logica.caja import ErrorCaja, MedioPago
from logica.stock import DatosAjusteStock, ErrorStock
from logica.usuarios import DatosUsuario, ErrorUsuarios
from logica.ventas import (
    MEDIOS_PAGO_VENTA,
    DatosComprobanteVenta,
    DatosPromocion,
    DatosVenta,
    DatosVentaEnCurso,
    ErrorEmisionFacturaARCA,
    ErrorStockInsuficienteVenta,
    ErrorVentas,
    TipoComprobanteVenta,
)
from ui.componentes import (
    actualizar_estado_combo_promocion,
    actualizar_estado_documento_comprador,
    cargar_y_poblar_promociones,
    leer_documento_comprador,
    poblar_tabla_items_venta,
    poblar_tabla_pagos_venta,
)
from ui.contexto import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    DOC_TIPO_CUIT,
    DOC_TIPO_DNI,
    ETIQUETAS_TIPO_COMPROBANTE,
    ContextoServiciosUI,
    configurar_autocompletado_catalogo,
    construir_sugerencias_catalogo,
    etiqueta_medio_pago,
    formatear_moneda,
    parsear_decimal,
    resolver_codigo_desde_entrada_catalogo,
)
from ui.estilos import (
    configurar_formulario,
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)
from ui.trabajadores import ejecutar_en_segundo_plano

logger = logging.getLogger("indumentaria.ui.venta")


class PantallaRealizarVenta(QWidget):
    """Pantalla para realizar una venta con soporte de lector HID y atajos de teclado (CU 6.1)."""

    venta_confirmada = Signal(object)
    solicitar_ir_a_ajustar_stock = Signal(str)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
        *,
        cargar_autocompletado_inicial: bool = True,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.venta_en_curso: DatosVentaEnCurso | None = None
        self.ultima_venta_confirmada: DatosVenta | None = None
        self.codigo_bloqueado_stock: str | None = None
        self.promociones_vigentes: list[DatosPromocion] = []
        self.ejecucion_asincrona: bool | None = None
        self.autocompletado_diferido: bool = not cargar_autocompletado_inicial
        self._autocompletado_sucio: bool = True
        self._sugerencias_catalogo: list[str] = []
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()
        self._configurar_atajos_teclado()
        self.cargar_promociones_vigentes()
        if cargar_autocompletado_inicial:
            self.actualizar_autocompletado_productos()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        fila_cabecera = QHBoxLayout()
        titulo = QLabel("Realizar una venta")
        estilizar_titulo_pantalla(titulo)
        leyenda_atajos = QLabel(
            "Atajos: [F2] Codigo | [F4] Ticket | [F5] Factura B | [F6] Pago | [Supr] Quitar | [F10/Ctrl+Enter] Confirmar | [Esc] Cancelar"
        )
        leyenda_atajos.setProperty("rol", "subtitulo_atajos")
        leyenda_atajos.setWordWrap(True)
        fila_cabecera.addWidget(titulo)
        fila_cabecera.addStretch(1)
        fila_cabecera.addWidget(leyenda_atajos)
        diseno.addLayout(fila_cabecera)

        # Paso 1 y 2: Iniciar venta y escaneo de codigo de barras
        grupo_carga = QGroupBox("1. Carga de productos (lector de codigo de barras o teclado)", self)
        fila_carga = QHBoxLayout(grupo_carga)

        self.boton_iniciar_venta = QPushButton("Iniciar venta (F2)", grupo_carga)
        estilizar_boton(self.boton_iniciar_venta, "primario")
        self.boton_iniciar_venta.clicked.connect(self.iniciar_nueva_venta)

        self.campo_codigo_producto = QLineEdit(grupo_carga)
        self.campo_codigo_producto.setPlaceholderText(
            "Escanear codigo (Enter) o buscar por codigo, nombre o talle..."
        )
        self.campo_codigo_producto.returnPressed.connect(
            self.agregar_producto_desde_campo
        )

        self.campo_cantidad = QSpinBox(grupo_carga)
        self.campo_cantidad.setMinimum(1)
        self.campo_cantidad.setMaximum(9999)
        self.campo_cantidad.setValue(1)

        self.boton_agregar_producto = QPushButton("Agregar", grupo_carga)
        estilizar_boton(self.boton_agregar_producto, "exito")
        self.boton_agregar_producto.clicked.connect(
            self.agregar_producto_desde_campo
        )

        fila_carga.addWidget(self.boton_iniciar_venta)
        fila_carga.addWidget(QLabel("Codigo:", grupo_carga))
        fila_carga.addWidget(self.campo_codigo_producto, stretch=1)
        fila_carga.addWidget(QLabel("Cant.:", grupo_carga))
        fila_carga.addWidget(self.campo_cantidad)
        fila_carga.addWidget(self.boton_agregar_producto)
        diseno.addWidget(grupo_carga)

        # Panel de Extension 2b: Ajuste de stock desde venta (exclusivo Administrador cuando stock=0)
        self.grupo_ajuste_stock_bloqueado = QGroupBox(
            "Extension 2b: Producto sin stock - Ajuste rapido de Administrador",
            self,
        )
        fila_ajuste = QHBoxLayout(self.grupo_ajuste_stock_bloqueado)
        self.etiqueta_codigo_bloqueado = QLabel("", self.grupo_ajuste_stock_bloqueado)
        self.campo_nueva_cantidad_stock = QSpinBox(
            self.grupo_ajuste_stock_bloqueado
        )
        self.campo_nueva_cantidad_stock.setMinimum(1)
        self.campo_nueva_cantidad_stock.setMaximum(99999)
        self.campo_nueva_cantidad_stock.setValue(10)
        self.campo_motivo_ajuste_venta = QLineEdit(
            self.grupo_ajuste_stock_bloqueado
        )
        self.campo_motivo_ajuste_venta.setText("Ajuste desde venta por stock 0")
        self.boton_aplicar_ajuste_en_venta = QPushButton(
            "Ajustar stock y reintentar", self.grupo_ajuste_stock_bloqueado
        )
        estilizar_boton(self.boton_aplicar_ajuste_en_venta, "advertencia")
        self.boton_aplicar_ajuste_en_venta.clicked.connect(
            self.ejecutar_ajuste_stock_desde_venta
        )
        self.boton_ir_pantalla_stock = QPushButton(
            "Abrir pantalla Ajustar stock", self.grupo_ajuste_stock_bloqueado
        )
        estilizar_boton(self.boton_ir_pantalla_stock, "secundario")
        self.boton_ir_pantalla_stock.clicked.connect(
            self._emitir_navegacion_ajuste_stock
        )
        fila_ajuste.addWidget(self.etiqueta_codigo_bloqueado)
        fila_ajuste.addWidget(QLabel("Nueva cant.:", self.grupo_ajuste_stock_bloqueado))
        fila_ajuste.addWidget(self.campo_nueva_cantidad_stock)
        fila_ajuste.addWidget(QLabel("Motivo:", self.grupo_ajuste_stock_bloqueado))
        fila_ajuste.addWidget(self.campo_motivo_ajuste_venta, stretch=1)
        fila_ajuste.addWidget(self.boton_aplicar_ajuste_en_venta)
        fila_ajuste.addWidget(self.boton_ir_pantalla_stock)
        self.grupo_ajuste_stock_bloqueado.setVisible(False)
        diseno.addWidget(self.grupo_ajuste_stock_bloqueado)

        # Tabla de items de la venta en curso
        self.tabla_items = QTableWidget(0, 6, self)
        self.tabla_items.setHorizontalHeaderLabels(
            [
                "Codigo",
                "Producto",
                "Talle",
                "Cantidad",
                "Precio unitario",
                "Subtotal",
            ]
        )
        self.tabla_items.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_items.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.tabla_items.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        estilizar_tabla(self.tabla_items)
        self.tabla_items.setMinimumHeight(130)
        self.tabla_items.itemSelectionChanged.connect(
            self._al_seleccionar_item_venta
        )
        diseno.addWidget(self.tabla_items, stretch=1)

        fila_acciones_items = QHBoxLayout()
        fila_acciones_items.addStretch(1)
        fila_acciones_items.addWidget(QLabel("Nueva cant. renglon:", self))
        self.campo_editar_cantidad_item = QSpinBox(self)
        self.campo_editar_cantidad_item.setMinimum(0)
        self.campo_editar_cantidad_item.setMaximum(9999)
        self.campo_editar_cantidad_item.setValue(1)
        self.boton_cambiar_cantidad_item = QPushButton(
            "Cambiar cantidad", self
        )
        estilizar_boton(self.boton_cambiar_cantidad_item, "secundario")
        self.boton_cambiar_cantidad_item.clicked.connect(
            self.cambiar_cantidad_item_seleccionado
        )
        self.boton_quitar_item = QPushButton(
            "Quitar ítem seleccionado (Supr)", self
        )
        estilizar_boton(self.boton_quitar_item, "peligro")
        self.boton_quitar_item.clicked.connect(self.quitar_item_seleccionado)
        fila_acciones_items.addWidget(self.campo_editar_cantidad_item)
        fila_acciones_items.addWidget(self.boton_cambiar_cantidad_item)
        fila_acciones_items.addWidget(self.boton_quitar_item)
        diseno.addLayout(fila_acciones_items)

        # Fila intermedia: Comprobante, Descuento y Pagos
        fila_media = QHBoxLayout()

        # Columna izquierda: Comprobante y descuento
        grupo_comprobante = QGroupBox("2. Comprobante y descuento", self)
        form_comp = QFormLayout(grupo_comprobante)
        configurar_formulario(form_comp)

        self.combo_comprobante = QComboBox(grupo_comprobante)
        for tipo in TipoComprobanteVenta:
            self.combo_comprobante.addItem(
                ETIQUETAS_TIPO_COMPROBANTE.get(tipo.value, tipo.value),
                tipo.value,
            )
        self.combo_comprobante.currentIndexChanged.connect(
            self._al_cambiar_combo_comprobante
        )

        self.combo_doc_tipo = QComboBox(grupo_comprobante)
        self.combo_doc_tipo.addItem(
            "Consumidor Final (sin identificar)", DOC_TIPO_CONSUMIDOR_FINAL
        )
        self.combo_doc_tipo.addItem("DNI", DOC_TIPO_DNI)
        self.combo_doc_tipo.addItem("CUIT", DOC_TIPO_CUIT)
        self.combo_doc_tipo.currentIndexChanged.connect(
            self._al_cambiar_doc_tipo
        )

        self.campo_doc_nro = QLineEdit(grupo_comprobante)
        self.campo_doc_nro.setPlaceholderText("DNI o CUIT (sin puntos ni guiones)")
        self.campo_doc_nro.setText("0")
        self.campo_doc_nro.setEnabled(False)

        fila_descuento = QHBoxLayout()
        self.campo_porcentaje_descuento = QLineEdit(grupo_comprobante)
        self.campo_porcentaje_descuento.setPlaceholderText("% desc. (ej: 10)")
        self.campo_porcentaje_descuento.returnPressed.connect(
            self.aplicar_descuento_porcentual
        )
        self.boton_aplicar_descuento = QPushButton(
            "Aplicar %", grupo_comprobante
        )
        estilizar_boton(self.boton_aplicar_descuento, "primario")
        self.boton_aplicar_descuento.clicked.connect(
            self.aplicar_descuento_porcentual
        )
        fila_descuento.addWidget(self.campo_porcentaje_descuento)
        fila_descuento.addWidget(self.boton_aplicar_descuento)

        form_comp.addRow("Comprobante (F4/F5):", self.combo_comprobante)
        form_comp.addRow("Tipo Doc.:", self.combo_doc_tipo)
        form_comp.addRow("Nro. Doc.:", self.campo_doc_nro)
        form_comp.addRow("Descuento global:", fila_descuento)
        fila_media.addWidget(grupo_comprobante, stretch=4)

        # Columna derecha: Pagos multiples (Subfuncion 6.14)
        grupo_pagos = QGroupBox("3. Registrar pagos (F6)", self)
        diseno_pagos = QVBoxLayout(grupo_pagos)
        diseno_pagos.setSpacing(6)

        fila_nuevo_pago_inputs = QHBoxLayout()
        fila_nuevo_pago_inputs.setSpacing(6)
        self.combo_medio_pago = QComboBox(grupo_pagos)
        for medio in MEDIOS_PAGO_VENTA:
            self.combo_medio_pago.addItem(
                etiqueta_medio_pago(medio), medio.value
            )
        self.combo_medio_pago.currentIndexChanged.connect(
            self._al_cambiar_medio_pago
        )

        self.combo_promocion = QComboBox(grupo_pagos)
        self.combo_promocion.setEnabled(False)

        self.campo_importe_pago = QLineEdit(grupo_pagos)
        self.campo_importe_pago.setPlaceholderText("Importe ($)")
        self.campo_importe_pago.returnPressed.connect(
            self.agregar_pago_desde_campo
        )

        fila_nuevo_pago_inputs.addWidget(self.combo_medio_pago, stretch=2)
        fila_nuevo_pago_inputs.addWidget(self.combo_promocion, stretch=2)
        fila_nuevo_pago_inputs.addWidget(self.campo_importe_pago, stretch=2)
        diseno_pagos.addLayout(fila_nuevo_pago_inputs)

        fila_nuevo_pago_botones = QHBoxLayout()
        fila_nuevo_pago_botones.setSpacing(6)
        self.boton_agregar_pago = QPushButton("Agregar pago", grupo_pagos)
        estilizar_boton(self.boton_agregar_pago, "exito")
        self.boton_agregar_pago.clicked.connect(self.agregar_pago_desde_campo)

        self.boton_quitar_pago = QPushButton("Quitar pago", grupo_pagos)
        estilizar_boton(self.boton_quitar_pago, "peligro")
        self.boton_quitar_pago.clicked.connect(self.quitar_pago_seleccionado)

        self.boton_limpiar_pagos = QPushButton("Limpiar pagos", grupo_pagos)
        estilizar_boton(self.boton_limpiar_pagos, "secundario")
        self.boton_limpiar_pagos.clicked.connect(self.limpiar_pagos_venta)

        fila_nuevo_pago_botones.addWidget(self.boton_agregar_pago)
        fila_nuevo_pago_botones.addWidget(self.boton_quitar_pago)
        fila_nuevo_pago_botones.addWidget(self.boton_limpiar_pagos)
        fila_nuevo_pago_botones.addStretch(1)
        diseno_pagos.addLayout(fila_nuevo_pago_botones)

        self.tabla_pagos = QTableWidget(0, 2, grupo_pagos)
        self.tabla_pagos.setHorizontalHeaderLabels(["Medio de pago", "Importe"])
        self.tabla_pagos.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_pagos.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.tabla_pagos.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.tabla_pagos.setMinimumHeight(95)
        self.tabla_pagos.setMaximumHeight(130)
        estilizar_tabla(self.tabla_pagos)
        diseno_pagos.addWidget(self.tabla_pagos)
        fila_media.addWidget(grupo_pagos, stretch=5)

        diseno.addLayout(fila_media)

        # Panel de Extension 7a: Contingencia ante falla de ARCA
        self.grupo_contingencia_arca = QGroupBox(
            "Extension 7a: Falla de comunicacion o rechazo en ARCA", self
        )
        fila_arca = QHBoxLayout(self.grupo_contingencia_arca)
        self.etiqueta_falla_arca = QLabel("", self.grupo_contingencia_arca)
        self.etiqueta_falla_arca.setWordWrap(True)
        self.boton_reintentar_arca = QPushButton(
            "Reintentar Factura B en ARCA", self.grupo_contingencia_arca
        )
        estilizar_boton(self.boton_reintentar_arca, "advertencia")
        self.boton_reintentar_arca.clicked.connect(
            lambda: self._disparar_confirmacion_venta(
                tipo_comprobante_forzado=TipoComprobanteVenta.FACTURA_B
            )
        )
        self.boton_emitir_ticket_contingencia = QPushButton(
            "Emitir Ticket no fiscal", self.grupo_contingencia_arca
        )
        estilizar_boton(self.boton_emitir_ticket_contingencia, "secundario")
        self.boton_emitir_ticket_contingencia.clicked.connect(
            self._disparar_ticket_contingencia
        )
        fila_arca.addWidget(self.etiqueta_falla_arca, stretch=1)
        fila_arca.addWidget(self.boton_reintentar_arca)
        fila_arca.addWidget(self.boton_emitir_ticket_contingencia)
        self.grupo_contingencia_arca.setVisible(False)
        diseno.addWidget(self.grupo_contingencia_arca)

        # Resumen de totales y botones de confirmacion / cancelacion
        fila_inferior = QHBoxLayout()
        self.etiqueta_resumen_totales = QLabel(
            "Total: $ 0.00 | Pagado: $ 0.00 | Pendiente: $ 0.00", self
        )
        self.etiqueta_resumen_totales.setProperty("rol", "banner_totales")
        self.etiqueta_resumen_totales.setWordWrap(True)

        self.boton_confirmar_venta = QPushButton(
            "Confirmar venta (F10)", self
        )
        estilizar_boton(self.boton_confirmar_venta, "exito")
        self.boton_confirmar_venta.clicked.connect(
            lambda: self._disparar_confirmacion_venta(tipo_comprobante_forzado=None)
        )

        self.boton_cancelar_venta = QPushButton("Cancelar venta (Esc)", self)
        estilizar_boton(self.boton_cancelar_venta, "peligro")
        self.boton_cancelar_venta.clicked.connect(self.cancelar_venta_actual)

        self.boton_reimprimir_comprobante = QPushButton(
            "Reimprimir ultimo comprobante", self
        )
        estilizar_boton(self.boton_reimprimir_comprobante, "secundario")
        self.boton_reimprimir_comprobante.clicked.connect(
            self.reimprimir_ultimo_comprobante
        )

        fila_inferior.addWidget(self.etiqueta_resumen_totales, stretch=1)
        fila_inferior.addWidget(self.boton_confirmar_venta)
        fila_inferior.addWidget(self.boton_cancelar_venta)
        fila_inferior.addWidget(self.boton_reimprimir_comprobante)
        diseno.addLayout(fila_inferior)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def _configurar_atajos_teclado(self) -> None:
        """Registra los atajos de teclado para operar la venta rapidamente."""
        self.atajo_f2 = QShortcut(QKeySequence(Qt.Key.Key_F2), self)
        self.atajo_f2.activated.connect(self.activar_atajo_foco_codigo)

        self.atajo_f4 = QShortcut(QKeySequence(Qt.Key.Key_F4), self)
        self.atajo_f4.activated.connect(self.activar_atajo_ticket_no_fiscal)

        self.atajo_f5 = QShortcut(QKeySequence(Qt.Key.Key_F5), self)
        self.atajo_f5.activated.connect(self.activar_atajo_factura_b)

        self.atajo_f6 = QShortcut(QKeySequence(Qt.Key.Key_F6), self)
        self.atajo_f6.activated.connect(self.activar_atajo_foco_pago)

        self.atajo_f10 = QShortcut(QKeySequence(Qt.Key.Key_F10), self)
        self.atajo_f10.activated.connect(
            lambda: self._disparar_confirmacion_venta(tipo_comprobante_forzado=None)
        )

        self.atajo_ctrl_enter = QShortcut(
            QKeySequence("Ctrl+Return"), self
        )
        self.atajo_ctrl_enter.activated.connect(
            lambda: self._disparar_confirmacion_venta(tipo_comprobante_forzado=None)
        )

        self.atajo_esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.atajo_esc.activated.connect(self.cancelar_venta_actual)

        self.atajo_supr = QShortcut(QKeySequence(Qt.Key.Key_Delete), self)
        self.atajo_supr.activated.connect(self._eliminar_seleccion_activa)

        self.atajo_backspace = QShortcut(
            QKeySequence(Qt.Key.Key_Backspace), self.tabla_items
        )
        self.atajo_backspace.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.atajo_backspace.activated.connect(self.quitar_item_seleccionado)

        self.atajo_backspace_pagos = QShortcut(
            QKeySequence(Qt.Key.Key_Backspace), self.tabla_pagos
        )
        self.atajo_backspace_pagos.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.atajo_backspace_pagos.activated.connect(
            self.quitar_pago_seleccionado
        )

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario
        self.grupo_ajuste_stock_bloqueado.setVisible(False)
        self.cargar_promociones_vigentes()
        self.marcar_autocompletado_desactualizado()

    def marcar_autocompletado_desactualizado(self) -> None:
        """Marca el autocompletado del catalogo para recarga diferida al consultar o navegar."""
        self._autocompletado_sucio = True

    def aplicar_sugerencias_autocompletado(
        self, sugerencias: Sequence[str]
    ) -> list[str]:
        """Aplica al QCompleter una lista ya obtenida de sugerencias del catalogo."""
        lista = list(sugerencias)
        self._sugerencias_catalogo = lista
        configurar_autocompletado_catalogo(self.campo_codigo_producto, lista)
        self._autocompletado_sucio = False
        return lista

    def actualizar_autocompletado_productos(
        self, *, forzar: bool = False
    ) -> list[str]:
        """Actualiza el QCompleter con los productos activos del catalogo solo si esta desactualizado."""
        if not forzar and not self._autocompletado_sucio:
            return list(self._sugerencias_catalogo)
        sugerencias = construir_sugerencias_catalogo(
            self._contexto.gestion_catalogo,
            self._usuario.id,
        )
        return self.aplicar_sugerencias_autocompletado(sugerencias)

    def cargar_promociones_vigentes(self) -> list[DatosPromocion]:
        """Carga las promociones vigentes para ofrecerlas cuando se elige credito en cuotas (CU 6.1 paso 5b)."""
        self.promociones_vigentes = cargar_y_poblar_promociones(
            self._contexto.gestion_ventas,
            self._usuario.id,
            self.combo_promocion,
        )
        self._al_cambiar_medio_pago()
        return self.promociones_vigentes

    def _al_cambiar_medio_pago(self) -> None:
        actualizar_estado_combo_promocion(
            self.combo_medio_pago,
            self.combo_promocion,
            self.promociones_vigentes,
        )

    # =========================================================================
    # Acciones de atajos de teclado
    # =========================================================================

    def activar_atajo_foco_codigo(self) -> None:
        """Atajo F2: inicia la venta si no existe una en curso y enfoca el campo de codigo."""
        if self.venta_en_curso is None:
            self.iniciar_nueva_venta()
        self.campo_codigo_producto.setFocus()
        self.campo_codigo_producto.selectAll()

    def activar_atajo_ticket_no_fiscal(self) -> None:
        """Atajo F4: selecciona Ticket no fiscal."""
        indice = self.combo_comprobante.findData(
            TipoComprobanteVenta.TICKET_NO_FISCAL.value
        )
        if indice >= 0:
            self.combo_comprobante.setCurrentIndex(indice)
        self._sincronizar_comprobante_en_logica()

    def activar_atajo_factura_b(self) -> None:
        """Atajo F5: selecciona Factura B."""
        indice = self.combo_comprobante.findData(
            TipoComprobanteVenta.FACTURA_B.value
        )
        if indice >= 0:
            self.combo_comprobante.setCurrentIndex(indice)
        self._sincronizar_comprobante_en_logica()

    def activar_atajo_foco_pago(self) -> None:
        """Atajo F6: enfoca el campo de importe de pago y sugiere el saldo pendiente."""
        if (
            self.venta_en_curso is not None
            and self.venta_en_curso.saldo_pendiente > Decimal("0.00")
            and not self.campo_importe_pago.text().strip()
        ):
            self.campo_importe_pago.setText(
                f"{self.venta_en_curso.saldo_pendiente:.2f}"
            )
        self.campo_importe_pago.setFocus()
        self.campo_importe_pago.selectAll()

    # =========================================================================
    # Operaciones del Caso de Uso 6.1
    # =========================================================================

    def iniciar_nueva_venta(self) -> DatosVentaEnCurso | None:
        """Paso 1: Inicia una nueva venta en curso delegando en GestionVentas.iniciar_venta."""
        self.grupo_ajuste_stock_bloqueado.setVisible(False)
        self.grupo_contingencia_arca.setVisible(False)
        self.cargar_promociones_vigentes()
        if not self.autocompletado_diferido:
            self.actualizar_autocompletado_productos()
        try:
            venta = self._contexto.gestion_ventas.iniciar_venta(
                actor_id=self._usuario.id
            )
        except (ErrorVentas, ErrorCaja, ErrorUsuarios) as exc:
            logger.warning("No se pudo iniciar la venta en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.venta_en_curso = venta
        self._actualizar_vista_venta_en_curso(venta)
        self._mostrar_exito(
            "Venta iniciada. Escanee o ingrese el codigo del producto."
        )
        self.campo_codigo_producto.setFocus()
        return venta

    def agregar_producto_desde_campo(self) -> DatosVentaEnCurso | None:
        """Paso 2: Agrega un producto por su codigo o nombre/talle (desde lector HID, autocompletado o teclado)."""
        if self.venta_en_curso is None:
            iniciada = self.iniciar_nueva_venta()
            if iniciada is None:
                return None

        assert self.venta_en_curso is not None
        codigo = resolver_codigo_desde_entrada_catalogo(
            self.campo_codigo_producto.text(),
            self._contexto.gestion_catalogo,
            self._usuario.id,
        )
        self.campo_codigo_producto.setText(codigo)
        cantidad = int(self.campo_cantidad.value())

        self.grupo_ajuste_stock_bloqueado.setVisible(False)
        self.codigo_bloqueado_stock = None

        try:
            actualizada = (
                self._contexto.gestion_ventas.agregar_producto_a_venta(
                    self.venta_en_curso.id,
                    codigo_producto=codigo,
                    cantidad=cantidad,
                    actor_id=self._usuario.id,
                )
            )
        except ErrorStockInsuficienteVenta as exc:
            logger.warning("Producto bloqueado por stock en UI: %s", exc)
            self.codigo_bloqueado_stock = exc.codigo_producto
            if exc.ofrece_ajuste_stock:
                self.etiqueta_codigo_bloqueado.setText(
                    f"Codigo '{exc.codigo_producto}' sin stock (disp: {exc.stock_disponible})."
                )
                self.grupo_ajuste_stock_bloqueado.setVisible(True)
            else:
                self.grupo_ajuste_stock_bloqueado.setVisible(False)
            self._mostrar_error(str(exc))
            self.campo_codigo_producto.selectAll()
            self.campo_codigo_producto.setFocus()
            return None
        except (ErrorVentas, ErrorCaja, ErrorUsuarios) as exc:
            logger.warning("Rechazo al agregar producto a venta en UI: %s", exc)
            self._mostrar_error(str(exc))
            self.campo_codigo_producto.selectAll()
            self.campo_codigo_producto.setFocus()
            return None

        self.venta_en_curso = actualizada
        self._actualizar_vista_venta_en_curso(actualizada)
        self.campo_codigo_producto.clear()
        self.campo_cantidad.setValue(1)
        self.campo_codigo_producto.setFocus()
        self._mostrar_exito(
            f"Producto '{codigo}' agregado. Total actual: {formatear_moneda(actualizada.total)}."
        )
        return actualizada

    def ejecutar_ajuste_stock_desde_venta(self) -> DatosAjusteStock | None:
        """Extension 2b: Ajusta el stock como Administrador y vuelve al paso 2."""
        if not self.codigo_bloqueado_stock:
            return None
        codigo = self.codigo_bloqueado_stock
        nueva_cantidad = int(self.campo_nueva_cantidad_stock.value())
        motivo = self.campo_motivo_ajuste_venta.text().strip()

        try:
            ajuste = self._contexto.gestion_ventas.ajustar_stock_desde_venta(
                codigo_producto=codigo,
                cantidad_nueva=nueva_cantidad,
                motivo=motivo,
                actor_id=self._usuario.id,
            )
        except (ErrorVentas, ErrorStock, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.grupo_ajuste_stock_bloqueado.setVisible(False)
        self.marcar_autocompletado_desactualizado()
        self.campo_codigo_producto.setText(codigo)
        self._mostrar_exito(
            f"Stock de '{codigo}' ajustado a {ajuste.cantidad_nueva}. "
            "Puede continuar agregando el producto."
        )
        self.agregar_producto_desde_campo()
        return ajuste

    def _al_seleccionar_item_venta(self) -> None:
        filas = self.tabla_items.selectionModel().selectedRows()
        if not filas or self.venta_en_curso is None:
            return
        indice = filas[0].row()
        if 0 <= indice < len(self.venta_en_curso.items):
            self.campo_editar_cantidad_item.setValue(
                self.venta_en_curso.items[indice].cantidad
            )

    def _eliminar_seleccion_activa(self) -> None:
        """Elimina el renglon seleccionado en tabla_pagos o tabla_items al presionar Supr."""
        if self.tabla_pagos.hasFocus() or (
            bool(self.tabla_pagos.selectionModel().selectedRows())
            and not bool(self.tabla_items.selectionModel().selectedRows())
        ):
            self.quitar_pago_seleccionado()
            return
        self.quitar_item_seleccionado()

    def quitar_item_seleccionado(self) -> DatosVentaEnCurso | None:
        """Quita el renglon de producto seleccionado en tabla_items sin cancelar la venta."""
        if self.venta_en_curso is None:
            self._mostrar_error("No hay ninguna venta en curso.")
            return None

        filas = self.tabla_items.selectionModel().selectedRows()
        if not filas:
            fila_actual = self.tabla_items.currentRow()
            if fila_actual < 0:
                self._mostrar_error(
                    "Seleccione un ítem de la tabla para quitarlo de la venta."
                )
                return None
            indice = fila_actual
        else:
            indice = filas[0].row()

        if not (0 <= indice < len(self.venta_en_curso.items)):
            self._mostrar_error(
                "Seleccione un ítem válido de la tabla para quitarlo."
            )
            return None

        codigo = self.venta_en_curso.items[indice].codigo_producto
        try:
            actualizada = (
                self._contexto.gestion_ventas.quitar_producto_de_venta(
                    self.venta_en_curso.id,
                    codigo_producto=codigo,
                    actor_id=self._usuario.id,
                )
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.venta_en_curso = actualizada
        self._actualizar_vista_venta_en_curso(actualizada)
        self._mostrar_exito(
            f"Producto '{codigo}' quitado de la venta. Total actual: {formatear_moneda(actualizada.total)}."
        )
        return actualizada

    def cambiar_cantidad_item_seleccionado(self) -> DatosVentaEnCurso | None:
        """Actualiza la cantidad del renglon seleccionado en tabla_items (si es 0 lo elimina)."""
        if self.venta_en_curso is None:
            self._mostrar_error("No hay ninguna venta en curso.")
            return None

        filas = self.tabla_items.selectionModel().selectedRows()
        if not filas:
            fila_actual = self.tabla_items.currentRow()
            if fila_actual < 0:
                self._mostrar_error(
                    "Seleccione un ítem de la tabla para cambiar su cantidad."
                )
                return None
            indice = fila_actual
        else:
            indice = filas[0].row()

        if not (0 <= indice < len(self.venta_en_curso.items)):
            self._mostrar_error(
                "Seleccione un ítem válido de la tabla para cambiar su cantidad."
            )
            return None

        codigo = self.venta_en_curso.items[indice].codigo_producto
        nueva_cantidad = int(self.campo_editar_cantidad_item.value())

        try:
            actualizada = self._contexto.gestion_ventas.actualizar_cantidad_producto_en_venta(
                self.venta_en_curso.id,
                codigo_producto=codigo,
                cantidad_nueva=nueva_cantidad,
                actor_id=self._usuario.id,
            )
        except (ErrorStockInsuficienteVenta, ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.venta_en_curso = actualizada
        self._actualizar_vista_venta_en_curso(actualizada)
        if nueva_cantidad == 0:
            self._mostrar_exito(
                f"Producto '{codigo}' quitado de la venta. Total actual: {formatear_moneda(actualizada.total)}."
            )
        else:
            self._mostrar_exito(
                f"Cantidad de '{codigo}' actualizada a {nueva_cantidad}. Total actual: {formatear_moneda(actualizada.total)}."
            )
        return actualizada

    def quitar_pago_seleccionado(self) -> DatosVentaEnCurso | None:
        """Quita individualmente el medio de pago seleccionado en tabla_pagos."""
        if self.venta_en_curso is None:
            self._mostrar_error("No hay ninguna venta en curso.")
            return None

        filas = self.tabla_pagos.selectionModel().selectedRows()
        if not filas:
            fila_actual = self.tabla_pagos.currentRow()
            if fila_actual < 0:
                self._mostrar_error(
                    "Seleccione un pago de la tabla para quitarlo."
                )
                return None
            indice = fila_actual
        else:
            indice = filas[0].row()

        if not (0 <= indice < len(self.venta_en_curso.pagos)):
            self._mostrar_error(
                "Seleccione un pago válido de la tabla para quitarlo."
            )
            return None

        pagos_restantes = [
            p for idx, p in enumerate(self.venta_en_curso.pagos) if idx != indice
        ]
        try:
            actualizada = (
                self._contexto.gestion_ventas.reemplazar_pagos_en_venta(
                    self.venta_en_curso.id,
                    pagos=pagos_restantes,
                    actor_id=self._usuario.id,
                )
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.venta_en_curso = actualizada
        self._actualizar_vista_venta_en_curso(actualizada)
        self._mostrar_exito(
            f"Pago quitado. Saldo pendiente: {formatear_moneda(actualizada.saldo_pendiente)}."
        )
        return actualizada

    def _emitir_navegacion_ajuste_stock(self) -> None:
        if self.codigo_bloqueado_stock:
            self.solicitar_ir_a_ajustar_stock.emit(self.codigo_bloqueado_stock)

    def aplicar_descuento_porcentual(self) -> DatosVentaEnCurso | None:
        """Aplica un porcentaje de descuento global sobre la venta en curso."""
        if self.venta_en_curso is None:
            self._mostrar_error("Inicie una venta antes de aplicar descuentos.")
            return None
        texto = self.campo_porcentaje_descuento.text().strip() or "0.00"
        try:
            porcentaje = parsear_decimal(texto, "porcentaje_descuento")
        except ValueError as exc:
            self._mostrar_error(str(exc))
            return None

        try:
            actualizada = self._contexto.gestion_ventas.aplicar_descuento_venta(
                self.venta_en_curso.id,
                actor_id=self._usuario.id,
                porcentaje_descuento=porcentaje,
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.venta_en_curso = actualizada
        self._actualizar_vista_venta_en_curso(actualizada)
        self._mostrar_exito(
            f"Descuento aplicado. Total: {formatear_moneda(actualizada.total)}."
        )
        return actualizada

    def _al_cambiar_doc_tipo(self) -> None:
        debe_sincronizar = actualizar_estado_documento_comprador(
            self.combo_doc_tipo, self.campo_doc_nro
        )
        if self.venta_en_curso is not None and debe_sincronizar:
            self._sincronizar_comprobante_en_logica()

    def _al_cambiar_combo_comprobante(self) -> None:
        if self.venta_en_curso is not None:
            self._sincronizar_comprobante_en_logica()

    def _leer_documento_comprador(self) -> tuple[int, int] | None:
        return leer_documento_comprador(
            self.combo_doc_tipo,
            self.campo_doc_nro,
            al_error=self._mostrar_error,
        )

    def _sincronizar_comprobante_en_logica(self) -> DatosVentaEnCurso | None:
        """Paso 4: Selecciona el comprobante en la venta en curso."""
        if self.venta_en_curso is None:
            return None
        datos_doc = self._leer_documento_comprador()
        if datos_doc is None:
            return None
        doc_tipo, doc_nro = datos_doc
        tipo_valor = str(
            self.combo_comprobante.currentData()
            or TipoComprobanteVenta.TICKET_NO_FISCAL.value
        )

        try:
            actualizada = (
                self._contexto.gestion_ventas.seleccionar_comprobante_venta(
                    self.venta_en_curso.id,
                    tipo_valor,
                    actor_id=self._usuario.id,
                    doc_tipo=doc_tipo,
                    doc_nro=doc_nro,
                )
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.venta_en_curso = actualizada
        self._actualizar_vista_venta_en_curso(actualizada)
        return actualizada

    def agregar_pago_desde_campo(self) -> DatosVentaEnCurso | None:
        """Paso 5: Registra un medio de pago y su importe (Subfuncion 6.14)."""
        if self.venta_en_curso is None:
            self._mostrar_error("Inicie una venta antes de registrar pagos.")
            return None

        medio_valor = str(
            self.combo_medio_pago.currentData() or MedioPago.EFECTIVO.value
        )
        texto_importe = self.campo_importe_pago.text().strip()
        if not texto_importe and self.venta_en_curso.saldo_pendiente > Decimal("0.00"):
            importe = self.venta_en_curso.saldo_pendiente
        else:
            try:
                importe = parsear_decimal(texto_importe, "importe de pago")
            except ValueError as exc:
                self._mostrar_error(str(exc))
                return None

        promocion_id: UUID | None = None
        if medio_valor == MedioPago.CREDITO_CUOTAS.value:
            dato_promo = self.combo_promocion.currentData()
            if isinstance(dato_promo, UUID):
                promocion_id = dato_promo
            elif isinstance(dato_promo, str) and dato_promo.strip():
                try:
                    promocion_id = UUID(dato_promo.strip())
                except ValueError:
                    promocion_id = None

        try:
            actualizada = (
                self._contexto.gestion_ventas.registrar_pago_en_venta(
                    self.venta_en_curso.id,
                    medio_pago=medio_valor,
                    importe=importe,
                    actor_id=self._usuario.id,
                    promocion_id=promocion_id,
                )
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            logger.warning("Rechazo de pago en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.venta_en_curso = actualizada
        self.campo_importe_pago.clear()
        self._actualizar_vista_venta_en_curso(actualizada)
        ultimo_pago = actualizada.pagos[-1] if actualizada.pagos else None
        importe_mostrado = (
            ultimo_pago.importe if ultimo_pago is not None else importe
        )
        self._mostrar_exito(
            f"Pago registrado ({etiqueta_medio_pago(medio_valor)}: {formatear_moneda(importe_mostrado)}). "
            f"Saldo pendiente: {formatear_moneda(actualizada.saldo_pendiente)}."
        )
        return actualizada

    def limpiar_pagos_venta(self) -> DatosVentaEnCurso | None:
        """Extension 6a: Limpia los pagos cargados para ajustarlos."""
        if self.venta_en_curso is None:
            return None
        try:
            actualizada = (
                self._contexto.gestion_ventas.reemplazar_pagos_en_venta(
                    self.venta_en_curso.id,
                    pagos=(),
                    actor_id=self._usuario.id,
                )
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.venta_en_curso = actualizada
        self._actualizar_vista_venta_en_curso(actualizada)
        self._mostrar_exito("Pagos reiniciados. Ingrese los nuevos importes.")
        return actualizada

    def confirmar_venta_actual(self) -> DatosVenta | None:
        """Pasos 6 a 9: Confirma la venta en curso."""
        return self._ejecutar_confirmacion_venta(tipo_comprobante_forzado=None)

    def reintentar_confirmacion_factura_b(self) -> DatosVenta | None:
        """Extension 7a (opcion 1): Reintenta emitir la Factura B ante ARCA."""
        return self._ejecutar_confirmacion_venta(
            tipo_comprobante_forzado=TipoComprobanteVenta.FACTURA_B
        )

    def confirmar_como_ticket_no_fiscal(self) -> DatosVenta | None:
        """Extension 7a (opcion 2): Continua como 4a emitiendo un ticket no fiscal."""
        indice = self.combo_comprobante.findData(
            TipoComprobanteVenta.TICKET_NO_FISCAL.value
        )
        if indice >= 0:
            self.combo_comprobante.setCurrentIndex(indice)
        return self._ejecutar_confirmacion_venta(
            tipo_comprobante_forzado=TipoComprobanteVenta.TICKET_NO_FISCAL
        )

    def _preparar_parametros_confirmacion(
        self,
        *,
        tipo_comprobante_forzado: TipoComprobanteVenta | None,
    ) -> tuple[UUID, int, int, TipoComprobanteVenta] | None:
        if self.venta_en_curso is None:
            self._mostrar_error("No hay ninguna venta en curso para confirmar.")
            return None

        datos_doc = self._leer_documento_comprador()
        if datos_doc is None:
            return None
        doc_tipo, doc_nro = datos_doc

        tipo_comp = (
            tipo_comprobante_forzado
            if tipo_comprobante_forzado is not None
            else TipoComprobanteVenta.desde_valor(
                str(
                    self.combo_comprobante.currentData()
                    or TipoComprobanteVenta.TICKET_NO_FISCAL.value
                )
            )
        )
        self.grupo_contingencia_arca.setVisible(False)
        return self.venta_en_curso.id, doc_tipo, doc_nro, tipo_comp

    def _procesar_exito_confirmacion_venta(
        self, venta_confirmada: DatosVenta
    ) -> DatosVenta:
        self.ultima_venta_confirmada = venta_confirmada
        self.venta_en_curso = None
        self._limpiar_vista_venta()

        comp = venta_confirmada.comprobante
        detalle_cae = f" | CAE: {comp.cae}" if comp.cae else ""
        mensaje_base = (
            f"Venta confirmada exitosamente (Comprobante #{comp.numero_comprobante} "
            f"- {ETIQUETAS_TIPO_COMPROBANTE.get(str(comp.tipo_comprobante), str(comp.tipo_comprobante))}"
            f"{detalle_cae} | Total: {formatear_moneda(venta_confirmada.total)})."
        )
        if venta_confirmada.advertencia_impresion:
            self._mostrar_advertencia(
                f"{mensaje_base} ⚠️ ATENCIÓN — {venta_confirmada.advertencia_impresion}"
            )
        else:
            self._mostrar_exito(mensaje_base)
        self.venta_confirmada.emit(venta_confirmada)
        return venta_confirmada

    def _procesar_error_confirmacion_venta(self, exc: Exception) -> None:
        if isinstance(exc, ErrorEmisionFacturaARCA):
            logger.warning("Falla de ARCA al confirmar Factura B en UI: %s", exc)
            self.etiqueta_falla_arca.setText(str(exc))
            self.grupo_contingencia_arca.setVisible(True)
            self._mostrar_error(str(exc))
        elif isinstance(exc, (ErrorVentas, ErrorCaja, ErrorStock, ErrorUsuarios)):
            logger.warning("Rechazo al confirmar venta en UI: %s", exc)
            self._mostrar_error(str(exc))
        else:
            logger.exception("Error inesperado al confirmar venta en UI: %s", exc)
            self._mostrar_error(f"Error al confirmar la venta: {exc}")

    def _disparar_ticket_contingencia(self) -> None:
        indice = self.combo_comprobante.findData(
            TipoComprobanteVenta.TICKET_NO_FISCAL.value
        )
        if indice >= 0:
            self.combo_comprobante.setCurrentIndex(indice)
        self._disparar_confirmacion_venta(
            tipo_comprobante_forzado=TipoComprobanteVenta.TICKET_NO_FISCAL
        )

    def _disparar_confirmacion_venta(
        self,
        *,
        tipo_comprobante_forzado: TipoComprobanteVenta | None,
    ) -> None:
        params = self._preparar_parametros_confirmacion(
            tipo_comprobante_forzado=tipo_comprobante_forzado
        )
        if params is None:
            return
        venta_id, doc_tipo, doc_nro, tipo_comp = params
        actor_id = self._usuario.id
        mensaje_prog = (
            "Emitiendo Factura B en ARCA y confirmando venta..."
            if tipo_comp == TipoComprobanteVenta.FACTURA_B
            else "Confirmando venta y generando comprobante..."
        )
        ejecucion_sincrona = (
            None
            if self.ejecucion_asincrona is None
            else not self.ejecucion_asincrona
        )
        ejecutar_en_segundo_plano(
            lambda: self._contexto.gestion_ventas.confirmar_venta(
                venta_id,
                actor_id=actor_id,
                tipo_comprobante=tipo_comp,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
            ),
            al_exito=lambda v: self._procesar_exito_confirmacion_venta(v),
            al_error=self._procesar_error_confirmacion_venta,
            controles_a_deshabilitar=(
                self.boton_confirmar_venta,
                self.boton_cancelar_venta,
                self.boton_reintentar_arca,
                self.boton_emitir_ticket_contingencia,
            ),
            mensaje_progreso=mensaje_prog,
            etiqueta_estado=self.etiqueta_estado,
            ejecucion_sincrona=ejecucion_sincrona,
        )

    def _ejecutar_confirmacion_venta(
        self,
        *,
        tipo_comprobante_forzado: TipoComprobanteVenta | None,
    ) -> DatosVenta | None:
        params = self._preparar_parametros_confirmacion(
            tipo_comprobante_forzado=tipo_comprobante_forzado
        )
        if params is None:
            return None
        venta_id, doc_tipo, doc_nro, tipo_comp = params

        try:
            venta_confirmada = self._contexto.gestion_ventas.confirmar_venta(
                venta_id,
                actor_id=self._usuario.id,
                tipo_comprobante=tipo_comp,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
            )
        except Exception as exc:  # noqa: BLE001
            self._procesar_error_confirmacion_venta(exc)
            return None

        return self._procesar_exito_confirmacion_venta(venta_confirmada)

    def cancelar_venta_actual(self) -> None:
        """Extension 2c: Cancela la venta en curso sin registrar nada."""
        if self.venta_en_curso is None:
            self._mostrar_error("No hay ninguna venta en curso para cancelar.")
            return

        venta_id = self.venta_en_curso.id
        try:
            self._contexto.gestion_ventas.cancelar_venta(
                venta_id,
                actor_id=self._usuario.id,
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return

        self.venta_en_curso = None
        self.grupo_ajuste_stock_bloqueado.setVisible(False)
        self.grupo_contingencia_arca.setVisible(False)
        self._limpiar_vista_venta()
        self._mostrar_exito("Venta cancelada. No se registraron movimientos.")

    def reimprimir_ultimo_comprobante(self) -> DatosComprobanteVenta | None:
        """Reimprime el comprobante de la ultima venta confirmada en la pantalla."""
        if self.ultima_venta_confirmada is None:
            self._mostrar_error(
                "No hay ninguna venta confirmada recientemente para reimprimir."
            )
            return None
        try:
            comp = self._contexto.gestion_ventas.reimprimir_comprobante(
                self.ultima_venta_confirmada.id,
                actor_id=self._usuario.id,
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            logger.warning("Fallo al reimprimir comprobante en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self._mostrar_exito(
            f"Comprobante #{comp.numero_comprobante} reimpreso exitosamente."
        )
        return comp

    # =========================================================================
    # Sincronizacion visual
    # =========================================================================

    def _actualizar_vista_venta_en_curso(
        self, venta: DatosVentaEnCurso
    ) -> None:
        poblar_tabla_items_venta(self.tabla_items, venta.items)
        poblar_tabla_pagos_venta(self.tabla_pagos, venta.pagos)

        segmento_recargo = (
            f"Recargo: {formatear_moneda(venta.recargo_total)} | "
            if venta.recargo_total > Decimal("0.00")
            else ""
        )
        segmento_excedente = (
            f" | Excedente: {formatear_moneda(venta.total_pagado - venta.total)} (ajuste pagos)"
            if venta.total_pagado > venta.total
            else ""
        )
        self.etiqueta_resumen_totales.setText(
            f"Subtotal: {formatear_moneda(venta.subtotal_lista)} | "
            f"Desc.: {formatear_moneda(venta.descuento_total)} | "
            f"{segmento_recargo}"
            f"Total: {formatear_moneda(venta.total)} | "
            f"Pagado: {formatear_moneda(venta.total_pagado)} | "
            f"Pendiente: {formatear_moneda(venta.saldo_pendiente)}"
            f"{segmento_excedente}"
        )

    def _limpiar_vista_venta(self) -> None:
        self.tabla_items.setRowCount(0)
        self.tabla_pagos.setRowCount(0)
        self.campo_codigo_producto.clear()
        self.campo_cantidad.setValue(1)
        self.campo_importe_pago.clear()
        self.campo_porcentaje_descuento.clear()
        self.combo_comprobante.blockSignals(True)
        idx_ticket = self.combo_comprobante.findData(
            TipoComprobanteVenta.TICKET_NO_FISCAL.value
        )
        if idx_ticket >= 0:
            self.combo_comprobante.setCurrentIndex(idx_ticket)
        self.combo_comprobante.blockSignals(False)
        self.combo_doc_tipo.blockSignals(True)
        idx_cf = self.combo_doc_tipo.findData(DOC_TIPO_CONSUMIDOR_FINAL)
        if idx_cf >= 0:
            self.combo_doc_tipo.setCurrentIndex(idx_cf)
        self.combo_doc_tipo.blockSignals(False)
        self.campo_doc_nro.setText("0")
        self.campo_doc_nro.setEnabled(False)
        self.etiqueta_resumen_totales.setText(
            "Total: $ 0.00 | Pagado: $ 0.00 | Pendiente: $ 0.00"
        )

    def _mostrar_error(self, mensaje: str) -> None:
        self.ultimo_error = mensaje
        self.ultimo_mensaje = ""
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=True)

    def _mostrar_exito(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=False)

    def _mostrar_advertencia(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        mostrar_mensaje_estado(
            self.etiqueta_estado, mensaje, es_error=False, es_advertencia=True
        )
