"""Pantalla del caso de uso 6.8: Registrar recepcion de mercaderia."""

from datetime import date, datetime
import logging

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDateEdit,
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

from configuracion import ZONA_HORARIA
from logica.catalogo import ErrorCatalogo
from logica.stock import (
    DatosAltaProductoRecepcion,
    DatosRecepcion,
    ErrorStock,
    EstadoProductoRecepcion,
    ItemRecepcionEntrada,
)
from logica.usuarios import DatosUsuario, ErrorUsuarios
from ui.contexto import (
    ContextoServiciosUI,
    formatear_moneda,
    normalizar_codigo_lector,
    parsear_decimal,
)
from ui.estilos import (
    configurar_formulario,
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.recepcion_mercaderia")


class PantallaRegistrarRecepcion(QWidget):
    """Pantalla para registrar la recepcion de mercaderia por boleta de proveedor (CU 6.8)."""

    recepcion_registrada = Signal(object)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.items_pendientes: list[ItemRecepcionEntrada] = []
        self._descripciones_items: list[tuple[str, str, str]] = []
        self.ultima_recepcion: DatosRecepcion | None = None
        self.codigo_pendiente_alta: str | None = None
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()
        self._configurar_atajos_teclado()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        titulo = QLabel("Registrar recepcion de mercaderia")
        estilizar_titulo_pantalla(titulo)
        diseno.addWidget(titulo)

        # Paso 2: Datos de la boleta
        grupo_boleta = QGroupBox("1. Datos de la boleta de pedido a fabrica", self)
        form_boleta = QFormLayout(grupo_boleta)
        configurar_formulario(form_boleta)

        self.campo_proveedor = QLineEdit(grupo_boleta)
        self.campo_proveedor.setPlaceholderText("Marca o proveedor")
        self.campo_numero_boleta = QLineEdit(grupo_boleta)
        self.campo_numero_boleta.setPlaceholderText("Numero de remito / boleta")

        hoy = datetime.now(tz=ZONA_HORARIA).date()
        self.campo_fecha_boleta = QDateEdit(grupo_boleta)
        self.campo_fecha_boleta.setCalendarPopup(True)
        self.campo_fecha_boleta.setDate(QDate(hoy.year, hoy.month, hoy.day))

        form_boleta.addRow("Proveedor / Marca:", self.campo_proveedor)
        form_boleta.addRow("Numero de boleta:", self.campo_numero_boleta)
        form_boleta.addRow("Fecha de boleta:", self.campo_fecha_boleta)
        diseno.addWidget(grupo_boleta)

        # Paso 3 y 4: Ingreso de items por codigo (lector HID) y cantidad
        grupo_carga = QGroupBox(
            "2. Agregar items de la boleta (lector de codigo de barras o teclado)",
            self,
        )
        fila_carga = QHBoxLayout(grupo_carga)

        self.campo_codigo_item = QLineEdit(grupo_carga)
        self.campo_codigo_item.setPlaceholderText(
            "Escanear codigo de producto (Enter)..."
        )
        self.campo_codigo_item.returnPressed.connect(
            self.identificar_y_agregar_item
        )

        self.campo_cantidad_item = QSpinBox(grupo_carga)
        self.campo_cantidad_item.setMinimum(1)
        self.campo_cantidad_item.setMaximum(99999)
        self.campo_cantidad_item.setValue(1)

        self.boton_agregar_item = QPushButton(
            "Identificar y agregar item", grupo_carga
        )
        estilizar_boton(self.boton_agregar_item, "primario")
        self.boton_agregar_item.clicked.connect(
            self.identificar_y_agregar_item
        )

        fila_carga.addWidget(QLabel("Codigo:", grupo_carga))
        fila_carga.addWidget(self.campo_codigo_item, stretch=1)
        fila_carga.addWidget(QLabel("Cantidad:", grupo_carga))
        fila_carga.addWidget(self.campo_cantidad_item)
        fila_carga.addWidget(self.boton_agregar_item)
        diseno.addWidget(grupo_carga)

        # Extension 4a: Alta en el momento de un codigo inexistente en el catalogo
        self.grupo_alta_en_recepcion = QGroupBox(
            "Extension 4a: Codigo inexistente en el catalogo - Completar datos para alta inmediata",
            self,
        )
        form_alta = QFormLayout(self.grupo_alta_en_recepcion)
        configurar_formulario(form_alta)
        self.etiqueta_codigo_nuevo = QLabel("", self.grupo_alta_en_recepcion)
        self.campo_alta_nombre = QLineEdit(self.grupo_alta_en_recepcion)
        self.campo_alta_categoria = QLineEdit(self.grupo_alta_en_recepcion)
        self.campo_alta_talle = QLineEdit(self.grupo_alta_en_recepcion)
        self.campo_alta_precio_compra = QLineEdit(self.grupo_alta_en_recepcion)
        self.campo_alta_precio_compra.setText("0.00")
        self.campo_alta_precio_venta = QLineEdit(self.grupo_alta_en_recepcion)

        self.boton_confirmar_alta_item = QPushButton(
            "Agregar item con datos de alta", self.grupo_alta_en_recepcion
        )
        estilizar_boton(self.boton_confirmar_alta_item, "advertencia")
        self.boton_confirmar_alta_item.clicked.connect(
            self.confirmar_item_con_datos_alta
        )

        form_alta.addRow("Codigo nuevo:", self.etiqueta_codigo_nuevo)
        form_alta.addRow("Nombre:", self.campo_alta_nombre)
        form_alta.addRow("Categoria:", self.campo_alta_categoria)
        form_alta.addRow("Talle:", self.campo_alta_talle)
        form_alta.addRow("Precio compra ($):", self.campo_alta_precio_compra)
        form_alta.addRow("Precio venta ($):", self.campo_alta_precio_venta)
        form_alta.addRow(self.boton_confirmar_alta_item)
        self.grupo_alta_en_recepcion.setVisible(False)
        diseno.addWidget(self.grupo_alta_en_recepcion)

        # Tabla de items de la recepcion en curso
        self.tabla_items = QTableWidget(0, 5, self)
        self.tabla_items.setHorizontalHeaderLabels(
            [
                "Codigo",
                "Producto",
                "Talle",
                "Cantidad a sumar",
                "Situacion en catalogo",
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
        self.tabla_items.itemSelectionChanged.connect(
            self._al_seleccionar_item_recepcion
        )
        diseno.addWidget(self.tabla_items, stretch=1)

        # Paso 5: Confirmar, editar renglon o cancelar recepcion
        fila_acciones = QHBoxLayout()
        fila_acciones.addWidget(QLabel("Nueva cant. renglon:", self))
        self.campo_editar_cantidad_recepcion = QSpinBox(self)
        self.campo_editar_cantidad_recepcion.setMinimum(0)
        self.campo_editar_cantidad_recepcion.setMaximum(99999)
        self.campo_editar_cantidad_recepcion.setValue(1)
        self.boton_cambiar_cantidad_recepcion = QPushButton(
            "Cambiar cantidad", self
        )
        estilizar_boton(self.boton_cambiar_cantidad_recepcion, "secundario")
        self.boton_cambiar_cantidad_recepcion.clicked.connect(
            self.cambiar_cantidad_item_pendiente_seleccionado
        )
        self.boton_quitar_item_recepcion = QPushButton(
            "Quitar ítem seleccionado (Supr)", self
        )
        estilizar_boton(self.boton_quitar_item_recepcion, "peligro")
        self.boton_quitar_item_recepcion.clicked.connect(
            self.quitar_item_pendiente_seleccionado
        )
        self.boton_confirmar_recepcion = QPushButton(
            "Confirmar recepcion y sumar stock", self
        )
        estilizar_boton(self.boton_confirmar_recepcion, "exito")
        self.boton_confirmar_recepcion.clicked.connect(
            self.confirmar_recepcion
        )
        self.boton_cancelar_recepcion = QPushButton(
            "Cancelar recepcion", self
        )
        estilizar_boton(self.boton_cancelar_recepcion, "peligro")
        self.boton_cancelar_recepcion.clicked.connect(self.cancelar_recepcion)
        fila_acciones.addWidget(self.campo_editar_cantidad_recepcion)
        fila_acciones.addWidget(self.boton_cambiar_cantidad_recepcion)
        fila_acciones.addWidget(self.boton_quitar_item_recepcion)
        fila_acciones.addStretch(1)
        fila_acciones.addWidget(self.boton_confirmar_recepcion)
        fila_acciones.addWidget(self.boton_cancelar_recepcion)
        diseno.addLayout(fila_acciones)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def _configurar_atajos_teclado(self) -> None:
        """Registra atajos de teclado para eliminar renglones pendientes de la recepcion."""
        self.atajo_supr = QShortcut(QKeySequence(Qt.Key.Key_Delete), self)
        self.atajo_supr.activated.connect(
            self.quitar_item_pendiente_seleccionado
        )

        self.atajo_backspace = QShortcut(
            QKeySequence(Qt.Key.Key_Backspace), self.tabla_items
        )
        self.atajo_backspace.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.atajo_backspace.activated.connect(
            self.quitar_item_pendiente_seleccionado
        )

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario

    def _al_seleccionar_item_recepcion(self) -> None:
        filas = self.tabla_items.selectionModel().selectedRows()
        if not filas:
            return
        indice = filas[0].row()
        if 0 <= indice < len(self.items_pendientes):
            self.campo_editar_cantidad_recepcion.setValue(
                self.items_pendientes[indice].cantidad
            )

    def quitar_item_pendiente_seleccionado(self) -> ItemRecepcionEntrada | None:
        """Quita individualmente el renglon seleccionado de la recepcion en curso."""
        if not self.items_pendientes:
            self._mostrar_error("No hay ítems cargados en la recepción.")
            return None

        filas = self.tabla_items.selectionModel().selectedRows()
        if not filas:
            fila_actual = self.tabla_items.currentRow()
            if fila_actual < 0:
                self._mostrar_error(
                    "Seleccione un ítem de la tabla para quitarlo de la recepción."
                )
                return None
            indice = fila_actual
        else:
            indice = filas[0].row()

        if not (0 <= indice < len(self.items_pendientes)):
            self._mostrar_error(
                "Seleccione un ítem válido de la tabla para quitarlo."
            )
            return None

        eliminado = self.items_pendientes.pop(indice)
        self._descripciones_items.pop(indice)
        self._refrescar_tabla_items()
        self._mostrar_exito(
            f"Ítem '{eliminado.codigo_producto}' quitado de la recepción."
        )
        return eliminado

    def cambiar_cantidad_item_pendiente_seleccionado(
        self,
    ) -> ItemRecepcionEntrada | None:
        """Actualiza la cantidad del renglon seleccionado en la recepcion (o lo quita si es 0)."""
        if not self.items_pendientes:
            self._mostrar_error("No hay ítems cargados en la recepción.")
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

        if not (0 <= indice < len(self.items_pendientes)):
            self._mostrar_error(
                "Seleccione un ítem válido de la tabla para cambiar su cantidad."
            )
            return None

        nueva_cantidad = int(self.campo_editar_cantidad_recepcion.value())
        if nueva_cantidad <= 0:
            return self.quitar_item_pendiente_seleccionado()

        actual = self.items_pendientes[indice]
        actualizado = ItemRecepcionEntrada(
            codigo_producto=actual.codigo_producto,
            cantidad=nueva_cantidad,
            datos_alta=actual.datos_alta,
        )
        self.items_pendientes[indice] = actualizado
        self._refrescar_tabla_items()
        self._mostrar_exito(
            f"Cantidad de '{actualizado.codigo_producto}' actualizada a {nueva_cantidad} u."
        )
        return actualizado

    def identificar_y_agregar_item(self) -> EstadoProductoRecepcion | None:
        """Paso 4: Identifica el producto por codigo; si no existe habilita Extension 4a."""
        codigo = normalizar_codigo_lector(self.campo_codigo_item.text())
        self.campo_codigo_item.setText(codigo)
        cantidad = int(self.campo_cantidad_item.value())

        try:
            estado = (
                self._contexto.gestion_stock.identificar_producto_recepcion(
                    codigo,
                    actor_id=self._usuario.id,
                )
            )
        except (ErrorStock, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        if not estado.existe:
            datos_alta_previos = next(
                (
                    it.datos_alta
                    for it in self.items_pendientes
                    if it.codigo_producto == estado.codigo
                    and it.datos_alta is not None
                ),
                None,
            )
            if datos_alta_previos is not None:
                self.codigo_pendiente_alta = None
                self.grupo_alta_en_recepcion.setVisible(False)
                item = ItemRecepcionEntrada(
                    codigo_producto=estado.codigo,
                    cantidad=cantidad,
                    datos_alta=datos_alta_previos,
                )
                self.items_pendientes.append(item)
                self._descripciones_items.append(
                    (
                        datos_alta_previos.nombre,
                        datos_alta_previos.talle,
                        f"Alta en el momento ({formatear_moneda(datos_alta_previos.precio_venta)})",
                    )
                )
                self._refrescar_tabla_items()
                self.campo_codigo_item.clear()
                self.campo_cantidad_item.setValue(1)
                self.campo_codigo_item.setFocus()
                self._mostrar_exito(
                    f"Producto nuevo '{estado.codigo}' ({datos_alta_previos.nombre}) agregado nuevamente ({cantidad} u.)."
                )
                return estado

            self.codigo_pendiente_alta = estado.codigo
            self.etiqueta_codigo_nuevo.setText(estado.codigo)
            self.grupo_alta_en_recepcion.setVisible(True)
            self.campo_alta_nombre.setFocus()
            self._mostrar_aviso(
                f"El codigo '{estado.codigo}' no existe en el catalogo (Extension 4a). "
                "Complete los datos del producto para darlo de alta en el momento."
            )
            return estado

        self.codigo_pendiente_alta = None
        self.grupo_alta_en_recepcion.setVisible(False)
        item = ItemRecepcionEntrada(
            codigo_producto=estado.codigo,
            cantidad=cantidad,
            datos_alta=None,
        )
        situacion = (
            f"Existente (stock actual: {estado.stock_actual})"
            if estado.activo
            else "Desactivado (se reactivara al confirmar)"
        )
        self.items_pendientes.append(item)
        self._descripciones_items.append(
            (estado.nombre or "", estado.talle or "", situacion)
        )
        self._refrescar_tabla_items()
        self.campo_codigo_item.clear()
        self.campo_cantidad_item.setValue(1)
        self.campo_codigo_item.setFocus()
        self._mostrar_exito(
            f"Producto '{estado.codigo}' ({estado.nombre}) identificado y agregado ({cantidad} u.)."
        )
        return estado

    def confirmar_item_con_datos_alta(self) -> ItemRecepcionEntrada | None:
        """Extension 4a: Agrega el item inexistente junto con sus DatosAltaProductoRecepcion."""
        codigo = normalizar_codigo_lector(
            self.codigo_pendiente_alta or self.campo_codigo_item.text()
        )
        cantidad = int(self.campo_cantidad_item.value())

        try:
            precio_compra = parsear_decimal(
                self.campo_alta_precio_compra.text().strip() or "0.00",
                "precio_compra",
            )
            precio_venta = parsear_decimal(
                self.campo_alta_precio_venta.text(),
                "precio_venta",
            )
        except ValueError as exc:
            self._mostrar_error(str(exc))
            return None

        nombre = self.campo_alta_nombre.text().strip()
        categoria = self.campo_alta_categoria.text().strip()
        talle = self.campo_alta_talle.text().strip()
        if not nombre or not categoria or not talle:
            self._mostrar_error(
                "Complete nombre, categoria y talle para el alta del producto."
            )
            return None

        datos_alta = DatosAltaProductoRecepcion(
            nombre=nombre,
            categoria=categoria,
            talle=talle,
            precio_venta=precio_venta,
            precio_compra=precio_compra,
        )
        item = ItemRecepcionEntrada(
            codigo_producto=codigo,
            cantidad=cantidad,
            datos_alta=datos_alta,
        )
        self.items_pendientes.append(item)
        self._descripciones_items.append(
            (
                nombre,
                talle,
                f"Alta en el momento ({formatear_moneda(precio_venta)})",
            )
        )
        self._refrescar_tabla_items()

        self.codigo_pendiente_alta = None
        self.grupo_alta_en_recepcion.setVisible(False)
        self.campo_alta_nombre.clear()
        self.campo_alta_categoria.clear()
        self.campo_alta_talle.clear()
        self.campo_alta_precio_compra.setText("0.00")
        self.campo_alta_precio_venta.clear()
        self.campo_codigo_item.clear()
        self.campo_cantidad_item.setValue(1)
        self.campo_codigo_item.setFocus()

        self._mostrar_exito(
            f"Codigo nuevo '{codigo}' preparado para alta en recepcion ({cantidad} u.)."
        )
        return item

    def confirmar_recepcion(self) -> DatosRecepcion | None:
        """Pasos 5 y 6: Registra la recepcion y suma el stock delegando en GestionStock."""
        qdate = self.campo_fecha_boleta.date()
        fecha_py = date(qdate.year(), qdate.month(), qdate.day())

        try:
            recepcion = self._contexto.gestion_stock.registrar_recepcion(
                proveedor=self.campo_proveedor.text(),
                numero_boleta=self.campo_numero_boleta.text(),
                fecha_boleta=fecha_py,
                items=self.items_pendientes,
                actor_id=self._usuario.id,
                catalogo=self._contexto.gestion_catalogo,
            )
        except (ErrorStock, ErrorCatalogo, ErrorUsuarios) as exc:
            logger.warning("Rechazo al registrar recepcion en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultima_recepcion = recepcion
        self._limpiar_recepcion()
        self._mostrar_exito(
            f"Recepcion registrada exitosamente (Boleta #{recepcion.numero_boleta} "
            f"- {recepcion.proveedor}, {len(recepcion.items)} item(s) sumados al stock)."
        )
        self.recepcion_registrada.emit(recepcion)
        return recepcion

    def cancelar_recepcion(self) -> None:
        """Extension 5a: Cancela la recepcion en curso sin sumar stock."""
        self._limpiar_recepcion()
        self._mostrar_exito("Recepcion cancelada. No se modifico el stock.")

    def _refrescar_tabla_items(self) -> None:
        self.tabla_items.setRowCount(len(self.items_pendientes))
        for fila, (item, desc) in enumerate(
            zip(self.items_pendientes, self._descripciones_items, strict=False)
        ):
            nombre, talle, situacion = desc
            valores = [
                item.codigo_producto,
                nombre,
                talle,
                str(item.cantidad),
                situacion,
            ]
            for col, texto in enumerate(valores):
                self.tabla_items.setItem(fila, col, QTableWidgetItem(texto))

    def _limpiar_recepcion(self) -> None:
        self.items_pendientes.clear()
        self._descripciones_items.clear()
        self.codigo_pendiente_alta = None
        self.grupo_alta_en_recepcion.setVisible(False)
        self.tabla_items.setRowCount(0)
        self.campo_proveedor.clear()
        self.campo_numero_boleta.clear()
        self.campo_codigo_item.clear()
        self.campo_cantidad_item.setValue(1)

    def _mostrar_error(self, mensaje: str) -> None:
        self.ultimo_error = mensaje
        self.ultimo_mensaje = ""
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=True)

    def _mostrar_aviso(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        self.etiqueta_estado.setStyleSheet(
            "background-color: #FFFBEB; color: #B45309; "
            "border: 1.5px solid #FCD34D; border-radius: 8px; "
            "padding: 8px 12px; font-weight: 700;"
        )
        self.etiqueta_estado.setText(mensaje)

    def _mostrar_exito(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=False)
