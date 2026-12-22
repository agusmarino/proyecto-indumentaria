"""Pantalla del caso de uso 6.2: Realizar un cambio de mercaderia."""

from collections.abc import Sequence
from decimal import Decimal
import logging

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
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
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from uuid import UUID

from logica.caja import ErrorCaja, MedioPago
from logica.stock import ErrorStock
from logica.usuarios import DatosUsuario, ErrorUsuarios
from logica.ventas import (
    MEDIOS_PAGO_VENTA,
    DatosCambio,
    DatosCambioEnCurso,
    DatosComprobanteVenta,
    DatosPromocion,
    DatosVenta,
    ErrorEmisionFacturaARCA,
    ErrorEmisionNotaCreditoARCA,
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
    parsear_entero,
    parsear_uuid,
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

logger = logging.getLogger("indumentaria.ui.cambio")


class PantallaRealizarCambio(QWidget):
    """Pantalla para gestionar un cambio de mercaderia con saldo a favor (CU 6.2)."""

    cambio_confirmado = Signal(object)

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
        self.venta_origen_encontrada: DatosVenta | None = None
        self.cambio_en_curso: DatosCambioEnCurso | None = None
        self.ultimo_cambio_confirmado: DatosCambio | None = None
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

        titulo = QLabel("Realizar un cambio de mercaderia")
        estilizar_titulo_pantalla(titulo)
        diseno.addWidget(titulo)

        # Paso 1 a 5: Buscar venta original y seleccionar prenda devuelta
        grupo_origen = QGroupBox(
            "1. Venta original y prenda devuelta (o prenda anterior al sistema)",
            self,
        )
        diseno_origen = QVBoxLayout(grupo_origen)

        fila_busqueda = QHBoxLayout()
        self.combo_tipo_comp_busqueda = QComboBox(grupo_origen)
        self.combo_tipo_comp_busqueda.addItem("Cualquier comprobante", "")
        for tipo in TipoComprobanteVenta:
            self.combo_tipo_comp_busqueda.addItem(
                ETIQUETAS_TIPO_COMPROBANTE.get(tipo.value, tipo.value),
                tipo.value,
            )

        self.campo_nro_comprobante = QLineEdit(grupo_origen)
        self.campo_nro_comprobante.setPlaceholderText("Nro. comprobante")
        self.campo_nro_comprobante.returnPressed.connect(
            self.buscar_venta_original
        )

        self.campo_id_venta_origen = QLineEdit(grupo_origen)
        self.campo_id_venta_origen.setPlaceholderText(
            "O ID de venta (UUID opcional)"
        )

        self.boton_buscar_venta = QPushButton(
            "Buscar venta original", grupo_origen
        )
        estilizar_boton(self.boton_buscar_venta, "primario")
        self.boton_buscar_venta.clicked.connect(self.buscar_venta_original)

        self.casilla_anterior_sistema = QCheckBox(
            "Prenda anterior al sistema (sin comprobante)", grupo_origen
        )
        self.casilla_anterior_sistema.toggled.connect(
            self._al_cambiar_modo_anterior_sistema
        )

        fila_busqueda.addWidget(self.combo_tipo_comp_busqueda)
        fila_busqueda.addWidget(self.campo_nro_comprobante)
        fila_busqueda.addWidget(self.campo_id_venta_origen, stretch=1)
        fila_busqueda.addWidget(self.boton_buscar_venta)
        diseno_origen.addLayout(fila_busqueda)
        diseno_origen.addWidget(self.casilla_anterior_sistema)

        self.tabla_items_origen = QTableWidget(0, 5, grupo_origen)
        self.tabla_items_origen.setHorizontalHeaderLabels(
            [
                "Codigo",
                "Producto",
                "Talle",
                "Precio venta original",
                "Estado devolucion",
            ]
        )
        self.tabla_items_origen.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_items_origen.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.tabla_items_origen.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.tabla_items_origen.setMinimumHeight(95)
        self.tabla_items_origen.setMaximumHeight(130)
        estilizar_tabla(self.tabla_items_origen)
        self.tabla_items_origen.itemSelectionChanged.connect(
            self._al_seleccionar_fila_origen
        )
        diseno_origen.addWidget(self.tabla_items_origen)

        fila_prenda_devuelta = QHBoxLayout()
        self.campo_codigo_prenda_devuelta = QLineEdit(grupo_origen)
        self.campo_codigo_prenda_devuelta.setPlaceholderText(
            "Codigo, nombre o talle de la prenda devuelta (lector o seleccion)"
        )
        self.campo_codigo_prenda_devuelta.returnPressed.connect(
            self.seleccionar_prenda_a_devolver
        )

        self.campo_saldo_manual = QLineEdit(grupo_origen)
        self.campo_saldo_manual.setPlaceholderText(
            "Saldo manual $ (opcional si es anterior al sistema)"
        )
        self.campo_saldo_manual.setEnabled(False)

        self.boton_seleccionar_prenda = QPushButton(
            "Seleccionar prenda y calcular saldo", grupo_origen
        )
        estilizar_boton(self.boton_seleccionar_prenda, "primario")
        self.boton_seleccionar_prenda.clicked.connect(
            self.seleccionar_prenda_a_devolver
        )

        self.etiqueta_saldo_favor = QLabel(
            "Saldo a favor: $ 0.00", grupo_origen
        )
        self.etiqueta_saldo_favor.setProperty("rol", "badge_saldo")
        self.etiqueta_saldo_favor.setMinimumHeight(32)

        fila_prenda_devuelta.addWidget(
            QLabel("Prenda a devolver:", grupo_origen)
        )
        fila_prenda_devuelta.addWidget(
            self.campo_codigo_prenda_devuelta, stretch=1
        )
        fila_prenda_devuelta.addWidget(self.campo_saldo_manual)
        fila_prenda_devuelta.addWidget(self.boton_seleccionar_prenda)
        fila_prenda_devuelta.addWidget(self.etiqueta_saldo_favor)
        diseno_origen.addLayout(fila_prenda_devuelta)

        diseno.addWidget(grupo_origen)

        # Paso 6 y 7: Agregar prendas nuevas
        grupo_nuevas = QGroupBox(
            "2. Prendas nuevas a llevar (lector de codigo de barras o teclado)",
            self,
        )
        diseno_nuevas = QVBoxLayout(grupo_nuevas)

        fila_agregar_nueva = QHBoxLayout()
        self.campo_codigo_nuevo = QLineEdit(grupo_nuevas)
        self.campo_codigo_nuevo.setPlaceholderText(
            "Escanear codigo de prenda nueva o buscar por codigo, nombre o talle..."
        )
        self.campo_codigo_nuevo.returnPressed.connect(
            self.agregar_prenda_nueva_desde_campo
        )

        self.campo_cantidad_nueva = QSpinBox(grupo_nuevas)
        self.campo_cantidad_nueva.setMinimum(1)
        self.campo_cantidad_nueva.setMaximum(9999)
        self.campo_cantidad_nueva.setValue(1)

        self.boton_agregar_nueva = QPushButton(
            "Agregar prenda nueva", grupo_nuevas
        )
        estilizar_boton(self.boton_agregar_nueva, "exito")
        self.boton_agregar_nueva.clicked.connect(
            self.agregar_prenda_nueva_desde_campo
        )

        fila_agregar_nueva.addWidget(QLabel("Codigo nueva:", grupo_nuevas))
        fila_agregar_nueva.addWidget(self.campo_codigo_nuevo, stretch=1)
        fila_agregar_nueva.addWidget(QLabel("Cant.:", grupo_nuevas))
        fila_agregar_nueva.addWidget(self.campo_cantidad_nueva)
        fila_agregar_nueva.addWidget(self.boton_agregar_nueva)
        diseno_nuevas.addLayout(fila_agregar_nueva)

        self.tabla_items_nuevos = QTableWidget(0, 6, grupo_nuevas)
        self.tabla_items_nuevos.setHorizontalHeaderLabels(
            [
                "Codigo",
                "Producto",
                "Talle",
                "Cantidad",
                "Precio unitario",
                "Subtotal",
            ]
        )
        self.tabla_items_nuevos.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_items_nuevos.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.tabla_items_nuevos.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.tabla_items_nuevos.setMinimumHeight(105)
        self.tabla_items_nuevos.setMaximumHeight(140)
        estilizar_tabla(self.tabla_items_nuevos)
        self.tabla_items_nuevos.itemSelectionChanged.connect(
            self._al_seleccionar_item_nuevo_cambio
        )
        diseno_nuevas.addWidget(self.tabla_items_nuevos)

        fila_acciones_nuevas = QHBoxLayout()
        fila_acciones_nuevas.addStretch(1)
        fila_acciones_nuevas.addWidget(QLabel("Nueva cant. renglon:", grupo_nuevas))
        self.campo_editar_cantidad_item_nuevo = QSpinBox(grupo_nuevas)
        self.campo_editar_cantidad_item_nuevo.setMinimum(0)
        self.campo_editar_cantidad_item_nuevo.setMaximum(9999)
        self.campo_editar_cantidad_item_nuevo.setValue(1)
        self.boton_cambiar_cantidad_item_nuevo = QPushButton(
            "Cambiar cantidad", grupo_nuevas
        )
        estilizar_boton(self.boton_cambiar_cantidad_item_nuevo, "secundario")
        self.boton_cambiar_cantidad_item_nuevo.clicked.connect(
            self.cambiar_cantidad_prenda_nueva_seleccionada
        )
        self.boton_quitar_item_nuevo = QPushButton(
            "Quitar ítem seleccionado (Supr)", grupo_nuevas
        )
        estilizar_boton(self.boton_quitar_item_nuevo, "peligro")
        self.boton_quitar_item_nuevo.clicked.connect(
            self.quitar_prenda_nueva_seleccionada
        )
        fila_acciones_nuevas.addWidget(self.campo_editar_cantidad_item_nuevo)
        fila_acciones_nuevas.addWidget(self.boton_cambiar_cantidad_item_nuevo)
        fila_acciones_nuevas.addWidget(self.boton_quitar_item_nuevo)
        diseno_nuevas.addLayout(fila_acciones_nuevas)
        diseno.addWidget(grupo_nuevas)

        # Paso 8 y 9: Comprobante de la nueva venta y pagos de diferencia
        fila_pago_comp = QHBoxLayout()

        grupo_comp_cambio = QGroupBox("3. Comprobante nueva venta", self)
        form_comp = QFormLayout(grupo_comp_cambio)
        configurar_formulario(form_comp)
        self.combo_comprobante_cambio = QComboBox(grupo_comp_cambio)
        for tipo in TipoComprobanteVenta:
            self.combo_comprobante_cambio.addItem(
                ETIQUETAS_TIPO_COMPROBANTE.get(tipo.value, tipo.value),
                tipo.value,
            )
        self.combo_comprobante_cambio.currentIndexChanged.connect(
            self._sincronizar_comprobante_cambio
        )
        self.combo_doc_tipo_cambio = QComboBox(grupo_comp_cambio)
        self.combo_doc_tipo_cambio.addItem(
            "Consumidor Final", DOC_TIPO_CONSUMIDOR_FINAL
        )
        self.combo_doc_tipo_cambio.addItem("DNI", DOC_TIPO_DNI)
        self.combo_doc_tipo_cambio.addItem("CUIT", DOC_TIPO_CUIT)
        self.combo_doc_tipo_cambio.currentIndexChanged.connect(
            self._al_cambiar_doc_tipo_cambio
        )
        self.campo_doc_nro_cambio = QLineEdit(grupo_comp_cambio)
        self.campo_doc_nro_cambio.setPlaceholderText(
            "DNI o CUIT (sin puntos ni guiones)"
        )
        self.campo_doc_nro_cambio.setText("0")
        self.campo_doc_nro_cambio.setEnabled(False)
        form_comp.addRow("Comprobante:", self.combo_comprobante_cambio)
        form_comp.addRow("Tipo Doc.:", self.combo_doc_tipo_cambio)
        form_comp.addRow("Nro. Doc.:", self.campo_doc_nro_cambio)
        fila_pago_comp.addWidget(grupo_comp_cambio, stretch=4)

        grupo_pagos_cambio = QGroupBox("4. Pago de diferencia", self)
        diseno_pagos = QVBoxLayout(grupo_pagos_cambio)
        diseno_pagos.setSpacing(6)
        fila_pago_inputs = QHBoxLayout()
        fila_pago_inputs.setSpacing(6)
        self.combo_medio_pago_cambio = QComboBox(grupo_pagos_cambio)
        for medio in MEDIOS_PAGO_VENTA:
            self.combo_medio_pago_cambio.addItem(
                etiqueta_medio_pago(medio), medio.value
            )
        self.combo_medio_pago_cambio.currentIndexChanged.connect(
            self._al_cambiar_medio_pago_cambio
        )
        self.combo_promocion_cambio = QComboBox(grupo_pagos_cambio)
        self.combo_promocion_cambio.setEnabled(False)
        self.campo_importe_pago_cambio = QLineEdit(grupo_pagos_cambio)
        self.campo_importe_pago_cambio.setPlaceholderText(
            "Importe diferencia ($)"
        )
        self.campo_importe_pago_cambio.returnPressed.connect(
            self.agregar_pago_diferencia
        )
        fila_pago_inputs.addWidget(self.combo_medio_pago_cambio, stretch=2)
        fila_pago_inputs.addWidget(self.combo_promocion_cambio, stretch=2)
        fila_pago_inputs.addWidget(self.campo_importe_pago_cambio, stretch=2)
        diseno_pagos.addLayout(fila_pago_inputs)

        fila_pago_botones = QHBoxLayout()
        fila_pago_botones.setSpacing(6)
        self.boton_agregar_pago_cambio = QPushButton(
            "Agregar pago", grupo_pagos_cambio
        )
        estilizar_boton(self.boton_agregar_pago_cambio, "exito")
        self.boton_agregar_pago_cambio.clicked.connect(
            self.agregar_pago_diferencia
        )
        self.boton_quitar_pago_cambio = QPushButton(
            "Quitar pago", grupo_pagos_cambio
        )
        estilizar_boton(self.boton_quitar_pago_cambio, "peligro")
        self.boton_quitar_pago_cambio.clicked.connect(
            self.quitar_pago_diferencia_seleccionado
        )
        self.boton_limpiar_pagos_cambio = QPushButton(
            "Limpiar pagos", grupo_pagos_cambio
        )
        estilizar_boton(self.boton_limpiar_pagos_cambio, "secundario")
        self.boton_limpiar_pagos_cambio.clicked.connect(
            self.limpiar_pagos_diferencia
        )
        fila_pago_botones.addWidget(self.boton_agregar_pago_cambio)
        fila_pago_botones.addWidget(self.boton_quitar_pago_cambio)
        fila_pago_botones.addWidget(self.boton_limpiar_pagos_cambio)
        fila_pago_botones.addStretch(1)
        diseno_pagos.addLayout(fila_pago_botones)

        self.tabla_pagos_cambio = QTableWidget(0, 2, grupo_pagos_cambio)
        self.tabla_pagos_cambio.setHorizontalHeaderLabels(
            ["Medio de pago", "Importe"]
        )
        self.tabla_pagos_cambio.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_pagos_cambio.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.tabla_pagos_cambio.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.tabla_pagos_cambio.setMinimumHeight(90)
        self.tabla_pagos_cambio.setMaximumHeight(120)
        estilizar_tabla(self.tabla_pagos_cambio)
        diseno_pagos.addWidget(self.tabla_pagos_cambio)
        fila_pago_comp.addWidget(grupo_pagos_cambio, stretch=5)

        diseno.addLayout(fila_pago_comp)

        # Paneles de contingencia ARCA (Extension 10a para NC y Extension 11a para nueva Factura B)
        self.grupo_contingencia_arca_cambio = QGroupBox(
            "Contingencia ARCA en cambio", self
        )
        fila_cont = QHBoxLayout(self.grupo_contingencia_arca_cambio)
        self.etiqueta_contingencia_cambio = QLabel(
            "", self.grupo_contingencia_arca_cambio
        )
        self.etiqueta_contingencia_cambio.setWordWrap(True)
        self.boton_reintentar_cambio_arca = QPushButton(
            "Reintentar emision en ARCA", self.grupo_contingencia_arca_cambio
        )
        estilizar_boton(self.boton_reintentar_cambio_arca, "advertencia")
        self.boton_reintentar_cambio_arca.clicked.connect(
            lambda: self._disparar_confirmacion_cambio(tipo_comprobante_forzado=None)
        )
        self.boton_ticket_nueva_venta_cambio = QPushButton(
            "Emitir Ticket no fiscal para nueva venta",
            self.grupo_contingencia_arca_cambio,
        )
        estilizar_boton(self.boton_ticket_nueva_venta_cambio, "secundario")
        self.boton_ticket_nueva_venta_cambio.clicked.connect(
            self._disparar_cambio_ticket_contingencia
        )
        fila_cont.addWidget(self.etiqueta_contingencia_cambio, stretch=1)
        fila_cont.addWidget(self.boton_reintentar_cambio_arca)
        fila_cont.addWidget(self.boton_ticket_nueva_venta_cambio)
        self.grupo_contingencia_arca_cambio.setVisible(False)
        diseno.addWidget(self.grupo_contingencia_arca_cambio)

        # Totales y confirmacion
        fila_inferior = QHBoxLayout()
        self.etiqueta_resumen_cambio = QLabel(
            "Total nuevo: $ 0.00 | Saldo a favor: $ 0.00 | Diferencia a pagar: $ 0.00 | Pendiente: $ 0.00",
            self,
        )
        self.etiqueta_resumen_cambio.setProperty("rol", "banner_totales")
        self.etiqueta_resumen_cambio.setWordWrap(True)
        self.boton_confirmar_cambio = QPushButton(
            "Confirmar cambio", self
        )
        estilizar_boton(self.boton_confirmar_cambio, "exito")
        self.boton_confirmar_cambio.clicked.connect(
            lambda: self._disparar_confirmacion_cambio(tipo_comprobante_forzado=None)
        )
        self.boton_cancelar_cambio = QPushButton("Cancelar cambio", self)
        estilizar_boton(self.boton_cancelar_cambio, "peligro")
        self.boton_cancelar_cambio.clicked.connect(self.cancelar_cambio_actual)
        self.boton_reimprimir_cambio = QPushButton(
            "Reimprimir comprobante", self
        )
        estilizar_boton(self.boton_reimprimir_cambio, "secundario")
        self.boton_reimprimir_cambio.clicked.connect(
            self.reimprimir_ultimo_comprobante_cambio
        )

        fila_inferior.addWidget(self.etiqueta_resumen_cambio, stretch=1)
        fila_inferior.addWidget(self.boton_confirmar_cambio)
        fila_inferior.addWidget(self.boton_cancelar_cambio)
        fila_inferior.addWidget(self.boton_reimprimir_cambio)
        diseno.addLayout(fila_inferior)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def _configurar_atajos_teclado(self) -> None:
        """Registra atajos de teclado para eliminar renglones y cancelar el cambio."""
        self.atajo_supr = QShortcut(QKeySequence(Qt.Key.Key_Delete), self)
        self.atajo_supr.activated.connect(self._eliminar_seleccion_activa)

        self.atajo_backspace_items = QShortcut(
            QKeySequence(Qt.Key.Key_Backspace), self.tabla_items_nuevos
        )
        self.atajo_backspace_items.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.atajo_backspace_items.activated.connect(
            self.quitar_prenda_nueva_seleccionada
        )

        self.atajo_backspace_pagos = QShortcut(
            QKeySequence(Qt.Key.Key_Backspace), self.tabla_pagos_cambio
        )
        self.atajo_backspace_pagos.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.atajo_backspace_pagos.activated.connect(
            self.quitar_pago_diferencia_seleccionado
        )

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario
        self.cargar_promociones_vigentes()
        self.marcar_autocompletado_desactualizado()

    def marcar_autocompletado_desactualizado(self) -> None:
        """Marca el autocompletado del catalogo para recarga diferida al navegar."""
        self._autocompletado_sucio = True

    def aplicar_sugerencias_autocompletado(
        self, sugerencias: Sequence[str]
    ) -> list[str]:
        """Aplica a ambos QCompleter una lista ya obtenida de sugerencias del catalogo."""
        lista = list(sugerencias)
        self._sugerencias_catalogo = lista
        configurar_autocompletado_catalogo(self.campo_codigo_nuevo, lista)
        configurar_autocompletado_catalogo(
            self.campo_codigo_prenda_devuelta, lista
        )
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
        """Carga las promociones vigentes para ofrecerlas cuando se paga la diferencia con credito en cuotas."""
        self.promociones_vigentes = cargar_y_poblar_promociones(
            self._contexto.gestion_ventas,
            self._usuario.id,
            self.combo_promocion_cambio,
        )
        self._al_cambiar_medio_pago_cambio()
        return self.promociones_vigentes

    def _al_cambiar_medio_pago_cambio(self) -> None:
        actualizar_estado_combo_promocion(
            self.combo_medio_pago_cambio,
            self.combo_promocion_cambio,
            self.promociones_vigentes,
        )

    def _al_cambiar_modo_anterior_sistema(self, marcado: bool) -> None:
        self.campo_saldo_manual.setEnabled(marcado)
        if marcado:
            self.venta_origen_encontrada = None
            self.tabla_items_origen.setRowCount(0)

    def _al_seleccionar_fila_origen(self) -> None:
        filas = self.tabla_items_origen.selectionModel().selectedRows()
        if not filas or self.venta_origen_encontrada is None:
            return
        indice = filas[0].row()
        if 0 <= indice < len(self.venta_origen_encontrada.items):
            codigo = self.venta_origen_encontrada.items[indice].codigo_producto
            self.campo_codigo_prenda_devuelta.setText(codigo)

    def buscar_venta_original(self) -> DatosVenta | None:
        """Paso 2: Busca la venta original por comprobante o por ID."""
        self.casilla_anterior_sistema.setChecked(False)
        texto_id = self.campo_id_venta_origen.text().strip()
        texto_nro = self.campo_nro_comprobante.text().strip()
        tipo_filtro = str(self.combo_tipo_comp_busqueda.currentData() or "") or None

        try:
            if texto_id:
                venta_uuid = parsear_uuid(texto_id, "ID de venta")
                venta = self._contexto.gestion_ventas.obtener_venta(
                    venta_uuid,
                    actor_id=self._usuario.id,
                )
            else:
                nro = parsear_entero(texto_nro, "numero de comprobante")
                venta = (
                    self._contexto.gestion_ventas.buscar_venta_por_comprobante(
                        nro,
                        tipo_comprobante=tipo_filtro,
                        actor_id=self._usuario.id,
                    )
                )
        except (ValueError, ErrorVentas, ErrorUsuarios) as exc:
            logger.warning("Venta original no encontrada en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.venta_origen_encontrada = venta
        self.tabla_items_origen.setRowCount(len(venta.items))
        for fila, item in enumerate(venta.items):
            valores = [
                item.codigo_producto,
                item.nombre,
                item.talle,
                formatear_moneda(item.precio_unitario),
                "Ya devuelto" if item.devuelto else "Disponible",
            ]
            for col, texto in enumerate(valores):
                self.tabla_items_origen.setItem(
                    fila, col, QTableWidgetItem(texto)
                )

        if venta.items:
            self.campo_codigo_prenda_devuelta.setText(
                venta.items[0].codigo_producto
            )

        self._mostrar_exito(
            f"Venta original encontrada (Comprobante #{venta.comprobante.numero_comprobante} "
            f"- {venta.comprobante.tipo_comprobante}). Seleccione la prenda a devolver."
        )
        return venta

    def seleccionar_prenda_a_devolver(self) -> DatosCambioEnCurso | None:
        """Pasos 4 y 5: Selecciona la prenda a devolver y calcula el saldo a favor."""
        codigo = resolver_codigo_desde_entrada_catalogo(
            self.campo_codigo_prenda_devuelta.text(),
            self._contexto.gestion_catalogo,
            self._usuario.id,
            incluir_desactivados=True,
        )
        self.campo_codigo_prenda_devuelta.setText(codigo)
        es_anterior = self.casilla_anterior_sistema.isChecked()
        venta_origen_id = (
            None
            if es_anterior
            else (
                self.venta_origen_encontrada.id
                if self.venta_origen_encontrada is not None
                else None
            )
        )

        saldo_manual: Decimal | None = None
        if es_anterior and self.campo_saldo_manual.text().strip():
            try:
                saldo_manual = parsear_decimal(
                    self.campo_saldo_manual.text(), "saldo a favor manual"
                )
            except ValueError as exc:
                self._mostrar_error(str(exc))
                return None

        try:
            if self.cambio_en_curso is None:
                cambio = self._contexto.gestion_ventas.iniciar_cambio(
                    actor_id=self._usuario.id,
                    venta_origen_id=venta_origen_id,
                    codigo_prenda_devuelta=codigo,
                    es_anterior_al_sistema=es_anterior,
                    saldo_a_favor_manual=saldo_manual,
                )
            else:
                cambio = self._contexto.gestion_ventas.seleccionar_prenda_devuelta_en_cambio(
                    self.cambio_en_curso.id,
                    codigo_prenda_devuelta=codigo,
                    actor_id=self._usuario.id,
                    venta_origen_id=venta_origen_id,
                    es_anterior_al_sistema=es_anterior,
                    saldo_a_favor_manual=saldo_manual,
                )
        except (ErrorVentas, ErrorCaja, ErrorUsuarios) as exc:
            logger.warning("Rechazo al seleccionar prenda devuelta en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.cambio_en_curso = cambio
        self._actualizar_vista_cambio(cambio)
        self.campo_codigo_nuevo.setFocus()
        self._mostrar_exito(
            f"Prenda '{codigo}' seleccionada. Saldo a favor: {formatear_moneda(cambio.saldo_a_favor)}."
        )
        return cambio

    def agregar_prenda_nueva_desde_campo(self) -> DatosCambioEnCurso | None:
        """Pasos 6 y 7: Agrega una prenda nueva al cambio y recalcula la diferencia."""
        if self.cambio_en_curso is None:
            iniciado = self.seleccionar_prenda_a_devolver()
            if iniciado is None:
                return None

        assert self.cambio_en_curso is not None
        codigo = resolver_codigo_desde_entrada_catalogo(
            self.campo_codigo_nuevo.text(),
            self._contexto.gestion_catalogo,
            self._usuario.id,
        )
        self.campo_codigo_nuevo.setText(codigo)
        cantidad = int(self.campo_cantidad_nueva.value())

        try:
            actualizado = (
                self._contexto.gestion_ventas.agregar_producto_a_cambio(
                    self.cambio_en_curso.id,
                    codigo_producto=codigo,
                    cantidad=cantidad,
                    actor_id=self._usuario.id,
                )
            )
        except (ErrorStockInsuficienteVenta, ErrorVentas, ErrorUsuarios) as exc:
            logger.warning("Rechazo al agregar prenda nueva en cambio UI: %s", exc)
            self._mostrar_error(str(exc))
            self.campo_codigo_nuevo.selectAll()
            self.campo_codigo_nuevo.setFocus()
            return None

        self.cambio_en_curso = actualizado
        self.campo_codigo_nuevo.clear()
        self.campo_cantidad_nueva.setValue(1)
        self._actualizar_vista_cambio(actualizado)
        self.campo_codigo_nuevo.setFocus()
        self._mostrar_exito(
            f"Prenda nueva '{codigo}' agregada. Diferencia a pagar: "
            f"{formatear_moneda(actualizado.diferencia_a_pagar)}."
        )
        return actualizado

    def _al_seleccionar_item_nuevo_cambio(self) -> None:
        filas = self.tabla_items_nuevos.selectionModel().selectedRows()
        if not filas or self.cambio_en_curso is None:
            return
        indice = filas[0].row()
        if 0 <= indice < len(self.cambio_en_curso.items_nuevos):
            self.campo_editar_cantidad_item_nuevo.setValue(
                self.cambio_en_curso.items_nuevos[indice].cantidad
            )

    def _eliminar_seleccion_activa(self) -> None:
        if self.tabla_pagos_cambio.hasFocus() or (
            bool(self.tabla_pagos_cambio.selectionModel().selectedRows())
            and not bool(self.tabla_items_nuevos.selectionModel().selectedRows())
        ):
            self.quitar_pago_diferencia_seleccionado()
            return
        self.quitar_prenda_nueva_seleccionada()

    def quitar_prenda_nueva_seleccionada(self) -> DatosCambioEnCurso | None:
        """Quita el renglon de prenda nueva seleccionado en tabla_items_nuevos."""
        if self.cambio_en_curso is None:
            self._mostrar_error("No hay ningun cambio en curso.")
            return None

        filas = self.tabla_items_nuevos.selectionModel().selectedRows()
        if not filas:
            fila_actual = self.tabla_items_nuevos.currentRow()
            if fila_actual < 0:
                self._mostrar_error(
                    "Seleccione una prenda nueva de la tabla para quitarla."
                )
                return None
            indice = fila_actual
        else:
            indice = filas[0].row()

        if not (0 <= indice < len(self.cambio_en_curso.items_nuevos)):
            self._mostrar_error(
                "Seleccione una prenda nueva válida de la tabla para quitarla."
            )
            return None

        codigo = self.cambio_en_curso.items_nuevos[indice].codigo_producto
        try:
            actualizado = (
                self._contexto.gestion_ventas.quitar_producto_de_cambio(
                    self.cambio_en_curso.id,
                    codigo_producto=codigo,
                    actor_id=self._usuario.id,
                )
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.cambio_en_curso = actualizado
        self._actualizar_vista_cambio(actualizado)
        self._mostrar_exito(
            f"Prenda nueva '{codigo}' quitada del cambio. Diferencia a pagar: "
            f"{formatear_moneda(actualizado.diferencia_a_pagar)}."
        )
        return actualizado

    def cambiar_cantidad_prenda_nueva_seleccionada(
        self,
    ) -> DatosCambioEnCurso | None:
        """Actualiza la cantidad de la prenda nueva seleccionada (si es 0 la quita)."""
        if self.cambio_en_curso is None:
            self._mostrar_error("No hay ningun cambio en curso.")
            return None

        filas = self.tabla_items_nuevos.selectionModel().selectedRows()
        if not filas:
            fila_actual = self.tabla_items_nuevos.currentRow()
            if fila_actual < 0:
                self._mostrar_error(
                    "Seleccione una prenda nueva de la tabla para cambiar su cantidad."
                )
                return None
            indice = fila_actual
        else:
            indice = filas[0].row()

        if not (0 <= indice < len(self.cambio_en_curso.items_nuevos)):
            self._mostrar_error(
                "Seleccione una prenda nueva válida de la tabla para cambiar su cantidad."
            )
            return None

        codigo = self.cambio_en_curso.items_nuevos[indice].codigo_producto
        nueva_cantidad = int(self.campo_editar_cantidad_item_nuevo.value())

        try:
            actualizado = self._contexto.gestion_ventas.actualizar_cantidad_producto_en_cambio(
                self.cambio_en_curso.id,
                codigo_producto=codigo,
                cantidad_nueva=nueva_cantidad,
                actor_id=self._usuario.id,
            )
        except (ErrorStockInsuficienteVenta, ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.cambio_en_curso = actualizado
        self._actualizar_vista_cambio(actualizado)
        if nueva_cantidad == 0:
            self._mostrar_exito(
                f"Prenda nueva '{codigo}' quitada del cambio. Diferencia a pagar: "
                f"{formatear_moneda(actualizado.diferencia_a_pagar)}."
            )
        else:
            self._mostrar_exito(
                f"Cantidad de '{codigo}' actualizada a {nueva_cantidad}. Diferencia a pagar: "
                f"{formatear_moneda(actualizado.diferencia_a_pagar)}."
            )
        return actualizado

    def quitar_pago_diferencia_seleccionado(self) -> DatosCambioEnCurso | None:
        """Quita individualmente el medio de pago seleccionado en tabla_pagos_cambio."""
        if self.cambio_en_curso is None:
            self._mostrar_error("No hay ningun cambio en curso.")
            return None

        filas = self.tabla_pagos_cambio.selectionModel().selectedRows()
        if not filas:
            fila_actual = self.tabla_pagos_cambio.currentRow()
            if fila_actual < 0:
                self._mostrar_error(
                    "Seleccione un pago de la tabla para quitarlo."
                )
                return None
            indice = fila_actual
        else:
            indice = filas[0].row()

        if not (0 <= indice < len(self.cambio_en_curso.pagos)):
            self._mostrar_error(
                "Seleccione un pago válido de la tabla para quitarlo."
            )
            return None

        pagos_restantes = [
            p for idx, p in enumerate(self.cambio_en_curso.pagos) if idx != indice
        ]
        try:
            actualizado = (
                self._contexto.gestion_ventas.reemplazar_pagos_en_cambio(
                    self.cambio_en_curso.id,
                    pagos=pagos_restantes,
                    actor_id=self._usuario.id,
                )
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.cambio_en_curso = actualizado
        self._actualizar_vista_cambio(actualizado)
        self._mostrar_exito(
            f"Pago de diferencia quitado. Pendiente: {formatear_moneda(actualizado.saldo_pendiente)}."
        )
        return actualizado

    def _al_cambiar_doc_tipo_cambio(self) -> None:
        debe_sincronizar = actualizar_estado_documento_comprador(
            self.combo_doc_tipo_cambio, self.campo_doc_nro_cambio
        )
        if self.cambio_en_curso is not None and debe_sincronizar:
            self._sincronizar_comprobante_cambio()

    def _leer_documento_comprador_cambio(self) -> tuple[int, int] | None:
        return leer_documento_comprador(
            self.combo_doc_tipo_cambio,
            self.campo_doc_nro_cambio,
            al_error=self._mostrar_error,
        )

    def _sincronizar_comprobante_cambio(self) -> DatosCambioEnCurso | None:
        if self.cambio_en_curso is None:
            return None
        datos_doc = self._leer_documento_comprador_cambio()
        if datos_doc is None:
            return None
        doc_tipo, doc_nro = datos_doc
        tipo_val = str(
            self.combo_comprobante_cambio.currentData()
            or TipoComprobanteVenta.TICKET_NO_FISCAL.value
        )
        try:
            actualizado = (
                self._contexto.gestion_ventas.seleccionar_comprobante_cambio(
                    self.cambio_en_curso.id,
                    tipo_val,
                    actor_id=self._usuario.id,
                    doc_tipo=doc_tipo,
                    doc_nro=doc_nro,
                )
            )
        except (ValueError, ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.cambio_en_curso = actualizado
        return actualizado

    def agregar_pago_diferencia(self) -> DatosCambioEnCurso | None:
        """Paso 9: Registra un medio de pago para cubrir la diferencia."""
        if self.cambio_en_curso is None:
            self._mostrar_error("Inicie el cambio antes de registrar pagos.")
            return None

        medio_valor = str(
            self.combo_medio_pago_cambio.currentData()
            or MedioPago.EFECTIVO.value
        )
        texto = self.campo_importe_pago_cambio.text().strip()
        if (
            not texto
            and self.cambio_en_curso.saldo_pendiente > Decimal("0.00")
        ):
            importe = self.cambio_en_curso.saldo_pendiente
        else:
            try:
                importe = parsear_decimal(texto, "importe de pago")
            except ValueError as exc:
                self._mostrar_error(str(exc))
                return None

        promocion_id: UUID | None = None
        if medio_valor == MedioPago.CREDITO_CUOTAS.value:
            dato_promo = self.combo_promocion_cambio.currentData()
            if isinstance(dato_promo, UUID):
                promocion_id = dato_promo
            elif isinstance(dato_promo, str) and dato_promo.strip():
                try:
                    promocion_id = UUID(dato_promo.strip())
                except ValueError:
                    promocion_id = None

        try:
            actualizado = (
                self._contexto.gestion_ventas.registrar_pago_en_cambio(
                    self.cambio_en_curso.id,
                    medio_pago=medio_valor,
                    importe=importe,
                    actor_id=self._usuario.id,
                    promocion_id=promocion_id,
                )
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.cambio_en_curso = actualizado
        self.campo_importe_pago_cambio.clear()
        self._actualizar_vista_cambio(actualizado)
        ultimo_pago = actualizado.pagos[-1] if actualizado.pagos else None
        importe_mostrado = (
            ultimo_pago.importe if ultimo_pago is not None else importe
        )
        self._mostrar_exito(
            f"Pago de diferencia registrado ({etiqueta_medio_pago(medio_valor)}: "
            f"{formatear_moneda(importe_mostrado)})."
        )
        return actualizado

    def limpiar_pagos_diferencia(self) -> DatosCambioEnCurso | None:
        """Limpia los pagos cargados para la diferencia del cambio."""
        if self.cambio_en_curso is None:
            return None
        try:
            actualizado = (
                self._contexto.gestion_ventas.reemplazar_pagos_en_cambio(
                    self.cambio_en_curso.id,
                    pagos=(),
                    actor_id=self._usuario.id,
                )
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.cambio_en_curso = actualizado
        self._actualizar_vista_cambio(actualizado)
        return actualizado

    def confirmar_cambio_actual(self) -> DatosCambio | None:
        """Pasos 10 a 13: Confirma el cambio en curso."""
        return self._ejecutar_confirmacion_cambio(tipo_comprobante_forzado=None)

    def reintentar_confirmacion_cambio(self) -> DatosCambio | None:
        """Extension 10a / 11a: Reintenta emitir el comprobante fiscal en ARCA."""
        return self._ejecutar_confirmacion_cambio(tipo_comprobante_forzado=None)

    def confirmar_cambio_con_ticket_no_fiscal(self) -> DatosCambio | None:
        """Extension 11a: Emite un ticket no fiscal cuando falla la nueva Factura B."""
        indice = self.combo_comprobante_cambio.findData(
            TipoComprobanteVenta.TICKET_NO_FISCAL.value
        )
        if indice >= 0:
            self.combo_comprobante_cambio.setCurrentIndex(indice)
        return self._ejecutar_confirmacion_cambio(
            tipo_comprobante_forzado=TipoComprobanteVenta.TICKET_NO_FISCAL
        )

    def _preparar_parametros_cambio(
        self,
        *,
        tipo_comprobante_forzado: TipoComprobanteVenta | None,
    ) -> tuple[UUID, int, int, TipoComprobanteVenta] | None:
        if self.cambio_en_curso is None:
            self._mostrar_error("No hay ningun cambio en curso para confirmar.")
            return None

        datos_doc = self._leer_documento_comprador_cambio()
        if datos_doc is None:
            return None
        doc_tipo, doc_nro = datos_doc

        tipo_comp = (
            tipo_comprobante_forzado
            if tipo_comprobante_forzado is not None
            else TipoComprobanteVenta.desde_valor(
                str(
                    self.combo_comprobante_cambio.currentData()
                    or TipoComprobanteVenta.TICKET_NO_FISCAL.value
                )
            )
        )
        self.grupo_contingencia_arca_cambio.setVisible(False)
        return self.cambio_en_curso.id, doc_tipo, doc_nro, tipo_comp

    def _procesar_exito_confirmacion_cambio(
        self, resultado: DatosCambio
    ) -> DatosCambio:
        self.ultimo_cambio_confirmado = resultado
        self.cambio_en_curso = None
        self.venta_origen_encontrada = None
        self._limpiar_vista_cambio()

        detalle_nc = (
            f" | Nota de Credito #{resultado.nota_credito.numero_comprobante}"
            if resultado.nota_credito is not None
            else ""
        )
        mensaje_base = (
            f"Cambio confirmado exitosamente (Nuevo comprobante #{resultado.venta_nueva.comprobante.numero_comprobante}"
            f"{detalle_nc} | Saldo aplicado: {formatear_moneda(resultado.saldo_a_favor_aplicado)} "
            f"| Diferencia abonada: {formatear_moneda(resultado.diferencia_abonada)})."
        )
        if resultado.advertencia_impresion:
            self._mostrar_advertencia(
                f"{mensaje_base} ⚠️ ATENCIÓN — {resultado.advertencia_impresion}"
            )
        else:
            self._mostrar_exito(mensaje_base)
        self.cambio_confirmado.emit(resultado)
        return resultado

    def _procesar_error_confirmacion_cambio(self, exc: Exception) -> None:
        if isinstance(exc, ErrorEmisionNotaCreditoARCA):
            logger.warning("Falla de ARCA al emitir NC en cambio UI: %s", exc)
            self.etiqueta_contingencia_cambio.setText(str(exc))
            self.boton_reintentar_cambio_arca.setVisible(True)
            self.boton_ticket_nueva_venta_cambio.setVisible(False)
            self.grupo_contingencia_arca_cambio.setVisible(True)
            self._mostrar_error(str(exc))
        elif isinstance(exc, ErrorEmisionFacturaARCA):
            logger.warning("Falla de ARCA al emitir nueva Factura B en cambio UI: %s", exc)
            self.etiqueta_contingencia_cambio.setText(str(exc))
            self.boton_reintentar_cambio_arca.setVisible(True)
            self.boton_ticket_nueva_venta_cambio.setVisible(True)
            self.grupo_contingencia_arca_cambio.setVisible(True)
            self._mostrar_error(str(exc))
        elif isinstance(exc, (ErrorVentas, ErrorCaja, ErrorStock, ErrorUsuarios)):
            logger.warning("Rechazo al confirmar cambio en UI: %s", exc)
            self._mostrar_error(str(exc))
        else:
            logger.exception("Error inesperado al confirmar cambio en UI: %s", exc)
            self._mostrar_error(f"Error al confirmar el cambio: {exc}")

    def _disparar_cambio_ticket_contingencia(self) -> None:
        indice = self.combo_comprobante_cambio.findData(
            TipoComprobanteVenta.TICKET_NO_FISCAL.value
        )
        if indice >= 0:
            self.combo_comprobante_cambio.setCurrentIndex(indice)
        self._disparar_confirmacion_cambio(
            tipo_comprobante_forzado=TipoComprobanteVenta.TICKET_NO_FISCAL
        )

    def _disparar_confirmacion_cambio(
        self,
        *,
        tipo_comprobante_forzado: TipoComprobanteVenta | None,
    ) -> None:
        params = self._preparar_parametros_cambio(
            tipo_comprobante_forzado=tipo_comprobante_forzado
        )
        if params is None:
            return
        cambio_id, doc_tipo, doc_nro, tipo_comp = params
        actor_id = self._usuario.id
        ejecucion_sincrona = (
            None
            if self.ejecucion_asincrona is None
            else not self.ejecucion_asincrona
        )
        ejecutar_en_segundo_plano(
            lambda: self._contexto.gestion_ventas.confirmar_cambio(
                cambio_id,
                actor_id=actor_id,
                tipo_comprobante=tipo_comp,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
            ),
            al_exito=lambda r: self._procesar_exito_confirmacion_cambio(r),
            al_error=self._procesar_error_confirmacion_cambio,
            controles_a_deshabilitar=(
                self.boton_confirmar_cambio,
                self.boton_cancelar_cambio,
                self.boton_reintentar_cambio_arca,
                self.boton_ticket_nueva_venta_cambio,
            ),
            mensaje_progreso="Procesando cambio y comprobantes fiscales...",
            etiqueta_estado=self.etiqueta_estado,
            ejecucion_sincrona=ejecucion_sincrona,
        )

    def _ejecutar_confirmacion_cambio(
        self,
        *,
        tipo_comprobante_forzado: TipoComprobanteVenta | None,
    ) -> DatosCambio | None:
        params = self._preparar_parametros_cambio(
            tipo_comprobante_forzado=tipo_comprobante_forzado
        )
        if params is None:
            return None
        cambio_id, doc_tipo, doc_nro, tipo_comp = params

        try:
            resultado = self._contexto.gestion_ventas.confirmar_cambio(
                cambio_id,
                actor_id=self._usuario.id,
                tipo_comprobante=tipo_comp,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
            )
        except Exception as exc:  # noqa: BLE001
            self._procesar_error_confirmacion_cambio(exc)
            return None

        return self._procesar_exito_confirmacion_cambio(resultado)

    def cancelar_cambio_actual(self) -> None:
        """Extension *a: Cancela el cambio en curso salvo que ya se haya emitido la NC."""
        if self.cambio_en_curso is None:
            self._mostrar_error("No hay ningun cambio en curso para cancelar.")
            return

        try:
            self._contexto.gestion_ventas.cancelar_cambio(
                self.cambio_en_curso.id,
                actor_id=self._usuario.id,
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return

        self.cambio_en_curso = None
        self.grupo_contingencia_arca_cambio.setVisible(False)
        self._limpiar_vista_cambio()
        self._mostrar_exito("Cambio cancelado. No se modifico el stock.")

    def reimprimir_ultimo_comprobante_cambio(
        self,
    ) -> DatosComprobanteVenta | None:
        """Reimprime el comprobante (y Nota de Credito B si aplica) del ultimo cambio confirmado."""
        if self.ultimo_cambio_confirmado is None:
            self._mostrar_error(
                "No hay ningun cambio confirmado recientemente para reimprimir."
            )
            return None
        try:
            comp = self._contexto.gestion_ventas.reimprimir_comprobante(
                self.ultimo_cambio_confirmado.venta_nueva.id,
                actor_id=self._usuario.id,
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            logger.warning(
                "Fallo al reimprimir comprobante de cambio en UI: %s", exc
            )
            self._mostrar_error(str(exc))
            return None

        self._mostrar_exito(
            f"Comprobante #{comp.numero_comprobante} del cambio reimpreso exitosamente."
        )
        return comp

    def _actualizar_vista_cambio(self, cambio: DatosCambioEnCurso) -> None:
        self.etiqueta_saldo_favor.setText(
            f"Saldo a favor: {formatear_moneda(cambio.saldo_a_favor)}"
            + (" (Emite NC B)" if cambio.requiere_nota_credito else "")
        )

        poblar_tabla_items_venta(self.tabla_items_nuevos, cambio.items_nuevos)
        poblar_tabla_pagos_venta(self.tabla_pagos_cambio, cambio.pagos)

        segmento_recargo = (
            f"Recargo: {formatear_moneda(cambio.recargo_total)} | "
            if cambio.recargo_total > Decimal("0.00")
            else ""
        )
        self.etiqueta_resumen_cambio.setText(
            f"{segmento_recargo}"
            f"Total nuevo: {formatear_moneda(cambio.total)} | "
            f"Saldo a favor: {formatear_moneda(cambio.saldo_a_favor)} | "
            f"Diferencia a pagar: {formatear_moneda(cambio.diferencia_a_pagar)} | "
            f"Pendiente: {formatear_moneda(cambio.saldo_pendiente)}"
        )

    def _limpiar_vista_cambio(self) -> None:
        self.tabla_items_origen.setRowCount(0)
        self.tabla_items_nuevos.setRowCount(0)
        self.tabla_pagos_cambio.setRowCount(0)
        self.campo_id_venta_origen.clear()
        self.campo_nro_comprobante.clear()
        self.casilla_anterior_sistema.setChecked(False)
        self.campo_codigo_prenda_devuelta.clear()
        self.campo_codigo_nuevo.clear()
        self.campo_cantidad_nueva.setValue(1)
        self.campo_importe_pago_cambio.clear()
        self.campo_saldo_manual.clear()
        self.combo_comprobante_cambio.blockSignals(True)
        idx_ticket = self.combo_comprobante_cambio.findData(
            TipoComprobanteVenta.TICKET_NO_FISCAL.value
        )
        if idx_ticket >= 0:
            self.combo_comprobante_cambio.setCurrentIndex(idx_ticket)
        self.combo_comprobante_cambio.blockSignals(False)
        self.combo_doc_tipo_cambio.blockSignals(True)
        idx_cf = self.combo_doc_tipo_cambio.findData(DOC_TIPO_CONSUMIDOR_FINAL)
        if idx_cf >= 0:
            self.combo_doc_tipo_cambio.setCurrentIndex(idx_cf)
        self.combo_doc_tipo_cambio.blockSignals(False)
        self.campo_doc_nro_cambio.setText("0")
        self.campo_doc_nro_cambio.setEnabled(False)
        self.etiqueta_saldo_favor.setText("Saldo a favor: $ 0.00")
        self.etiqueta_resumen_cambio.setText(
            "Total nuevo: $ 0.00 | Saldo a favor: $ 0.00 | Diferencia a pagar: $ 0.00 | Pendiente: $ 0.00"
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
