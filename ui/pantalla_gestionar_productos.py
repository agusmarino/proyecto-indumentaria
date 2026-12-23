"""Pantalla del caso de uso 6.7: Gestionar productos (alta, modificacion y desactivacion)."""

from collections.abc import Callable
import logging
import math

from PySide6.QtCore import Qt, Signal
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
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from logica.catalogo import DatosProductoCatalogo, ErrorCatalogo
from logica.usuarios import DatosUsuario, ErrorUsuarios
from ui.contexto import (
    ContextoServiciosUI,
    consultar_catalogo_paginado_ui,
    formatear_moneda,
    normalizar_codigo_lector,
    parsear_decimal,
    solicitar_confirmacion_accion,
)
from ui.estilos import (
    configurar_formulario,
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.gestionar_productos")


class PantallaGestionarProductos(QWidget):
    """Pantalla para alta, modificacion, desactivacion y reactivacion de productos (CU 6.7)."""

    catalogo_actualizado = Signal(object)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.productos_listados: list[DatosProductoCatalogo] = []
        self.total_productos: int = 0
        self.pagina_actual: int = 1
        self.tamano_pagina: int = 20
        self.total_paginas: int = 1
        self.ultimo_producto_operado: DatosProductoCatalogo | None = None
        self.confirmador_accion: Callable[[str, str], bool] | None = None
        self.requerir_confirmacion_modal: bool = False
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()
        self._actualizar_controles_paginacion()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        titulo = QLabel("Gestionar productos del catalogo")
        estilizar_titulo_pantalla(titulo)
        diseno.addWidget(titulo)

        # Busqueda y listado
        fila_filtro = QHBoxLayout()
        self.campo_filtro = QLineEdit(self)
        self.campo_filtro.setPlaceholderText(
            "Filtrar por codigo, nombre o categoria..."
        )
        self.campo_filtro.returnPressed.connect(
            lambda: self.cargar_catalogo(reiniciar_pagina=True)
        )
        self.casilla_ver_desactivados = QCheckBox(
            "Ver productos desactivados", self
        )
        self.casilla_ver_desactivados.setChecked(True)
        self.casilla_ver_desactivados.toggled.connect(
            lambda _checked=False: self.cargar_catalogo(reiniciar_pagina=True)
        )
        self.boton_refrescar = QPushButton("Actualizar listado", self)
        estilizar_boton(self.boton_refrescar, "primario")
        self.boton_refrescar.clicked.connect(
            lambda _checked=False: self.cargar_catalogo()
        )

        fila_filtro.addWidget(self.campo_filtro, stretch=1)
        fila_filtro.addWidget(self.casilla_ver_desactivados)
        fila_filtro.addWidget(self.boton_refrescar)
        diseno.addLayout(fila_filtro)

        self.tabla_productos = QTableWidget(0, 7, self)
        self.tabla_productos.setHorizontalHeaderLabels(
            [
                "Codigo",
                "Nombre",
                "Categoria",
                "Talle",
                "Precio compra",
                "Precio venta",
                "Stock / Estado",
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
        self.tabla_productos.setMinimumHeight(150)
        self.tabla_productos.itemSelectionChanged.connect(
            self._al_seleccionar_producto
        )
        diseno.addWidget(self.tabla_productos, stretch=1)

        # Barra de navegacion de paginacion SQL
        fila_paginacion = QHBoxLayout()
        fila_paginacion.setSpacing(8)

        self.boton_primera_pagina = QPushButton("⏮ Primera", self)
        estilizar_boton(self.boton_primera_pagina, "secundario")
        self.boton_primera_pagina.clicked.connect(self.ir_a_primera_pagina)

        self.boton_anterior_pagina = QPushButton("◀ Anterior", self)
        estilizar_boton(self.boton_anterior_pagina, "secundario")
        self.boton_anterior_pagina.clicked.connect(self.ir_a_pagina_anterior)

        self.etiqueta_paginacion = QLabel("Página 1 de 1", self)
        self.etiqueta_paginacion.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.etiqueta_paginacion.setStyleSheet(
            "font-weight: 600; padding: 4px 10px; color: #1E293B;"
        )

        self.boton_siguiente_pagina = QPushButton("Siguiente ▶", self)
        estilizar_boton(self.boton_siguiente_pagina, "secundario")
        self.boton_siguiente_pagina.clicked.connect(self.ir_a_pagina_siguiente)

        self.boton_ultima_pagina = QPushButton("Última ⏭", self)
        estilizar_boton(self.boton_ultima_pagina, "secundario")
        self.boton_ultima_pagina.clicked.connect(self.ir_a_ultima_pagina)

        fila_paginacion.addWidget(self.boton_primera_pagina)
        fila_paginacion.addWidget(self.boton_anterior_pagina)
        fila_paginacion.addWidget(self.etiqueta_paginacion)
        fila_paginacion.addWidget(self.boton_siguiente_pagina)
        fila_paginacion.addWidget(self.boton_ultima_pagina)
        fila_paginacion.addStretch(1)

        etiqueta_por_pagina = QLabel("Filas por página:", self)
        self.combo_tamano_pagina = QComboBox(self)
        self.combo_tamano_pagina.addItems(["10", "20", "50", "100"])
        self.combo_tamano_pagina.setCurrentText("20")
        self.combo_tamano_pagina.currentTextChanged.connect(
            self._al_cambiar_tamano_pagina
        )
        self.etiqueta_conteo_total = QLabel("(Total: 0 productos)", self)
        self.etiqueta_conteo_total.setStyleSheet(
            "color: #475569; font-weight: 500; margin-left: 6px;"
        )
        fila_paginacion.addWidget(etiqueta_por_pagina)
        fila_paginacion.addWidget(self.combo_tamano_pagina)
        fila_paginacion.addWidget(self.etiqueta_conteo_total)
        diseno.addLayout(fila_paginacion)

        # Formulario de Alta / Modificacion / Desactivacion
        grupo_form = QGroupBox(
            "Datos del producto (Variante A: Alta | Variante B: Modificacion | Variante C: Desactivacion)",
            self,
        )
        formulario = QFormLayout(grupo_form)
        configurar_formulario(formulario)

        self.campo_codigo = QLineEdit(grupo_form)
        self.campo_codigo.setPlaceholderText("Codigo unico (producto + talle)")
        self.campo_nombre = QLineEdit(grupo_form)
        self.campo_nombre.setPlaceholderText("Nombre del producto")
        self.campo_categoria = QLineEdit(grupo_form)
        self.campo_categoria.setPlaceholderText("Categoria")
        self.campo_talle = QLineEdit(grupo_form)
        self.campo_talle.setPlaceholderText("Talle")
        self.campo_precio_compra = QLineEdit(grupo_form)
        self.campo_precio_compra.setPlaceholderText("0.00")
        self.campo_precio_venta = QLineEdit(grupo_form)
        self.campo_precio_venta.setPlaceholderText("0.00")

        formulario.addRow("Codigo:", self.campo_codigo)
        formulario.addRow("Nombre:", self.campo_nombre)
        formulario.addRow("Categoria:", self.campo_categoria)
        formulario.addRow("Talle:", self.campo_talle)
        formulario.addRow("Precio compra ($):", self.campo_precio_compra)
        formulario.addRow("Precio venta ($):", self.campo_precio_venta)

        fila_botones = QHBoxLayout()
        fila_botones.setSpacing(8)
        self.boton_crear = QPushButton("Dar de alta", grupo_form)
        estilizar_boton(self.boton_crear, "exito")
        self.boton_crear.clicked.connect(self.ejecutar_alta_producto)

        self.boton_modificar = QPushButton("Guardar cambios", grupo_form)
        estilizar_boton(self.boton_modificar, "primario")
        self.boton_modificar.clicked.connect(
            self.ejecutar_modificacion_producto
        )

        self.boton_desactivar = QPushButton("Desactivar", grupo_form)
        estilizar_boton(self.boton_desactivar, "peligro")
        self.boton_desactivar.clicked.connect(
            self.ejecutar_desactivacion_producto
        )

        self.boton_reactivar = QPushButton("Reactivar", grupo_form)
        estilizar_boton(self.boton_reactivar, "advertencia")
        self.boton_reactivar.clicked.connect(
            self.ejecutar_reactivacion_producto
        )

        self.boton_limpiar = QPushButton("Limpiar", grupo_form)
        estilizar_boton(self.boton_limpiar, "secundario")
        self.boton_limpiar.clicked.connect(self.limpiar_formulario)

        fila_botones.addWidget(self.boton_crear)
        fila_botones.addWidget(self.boton_modificar)
        fila_botones.addWidget(self.boton_desactivar)
        fila_botones.addWidget(self.boton_reactivar)
        fila_botones.addWidget(self.boton_limpiar)
        fila_botones.addStretch(1)
        formulario.addRow(fila_botones)
        diseno.addWidget(grupo_form)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario

    def ir_a_primera_pagina(self) -> None:
        """Navega a la primera pagina de productos."""
        self.cambiar_pagina(1)

    def ir_a_pagina_anterior(self) -> None:
        """Navega a la pagina anterior si existe."""
        if self.pagina_actual > 1:
            self.cambiar_pagina(self.pagina_actual - 1)

    def ir_a_pagina_siguiente(self) -> None:
        """Navega a la pagina siguiente si existe."""
        if self.pagina_actual < self.total_paginas:
            self.cambiar_pagina(self.pagina_actual + 1)

    def ir_a_ultima_pagina(self) -> None:
        """Navega a la ultima pagina de productos."""
        self.cambiar_pagina(self.total_paginas)

    def _al_cambiar_tamano_pagina(self, texto: str) -> None:
        try:
            nuevo_tamano = int(texto)
        except ValueError:
            return
        if nuevo_tamano > 0 and nuevo_tamano != self.tamano_pagina:
            self.tamano_pagina = nuevo_tamano
            self.cambiar_pagina(1)

    def cambiar_pagina(self, numero_pagina: int) -> list[DatosProductoCatalogo]:
        """Consulta y muestra la pagina indicada mediante paginacion SQL."""
        self.pagina_actual = max(1, int(numero_pagina))
        return self.cargar_catalogo()

    def _actualizar_controles_paginacion(self) -> None:
        total = self.total_productos
        self.total_paginas = (
            max(1, math.ceil(total / self.tamano_pagina)) if total > 0 else 1
        )
        self.pagina_actual = max(1, min(self.pagina_actual, self.total_paginas))
        self.etiqueta_paginacion.setText(
            f"Página {self.pagina_actual} de {self.total_paginas}"
        )
        sufijo = "producto" if total == 1 else "productos"
        self.etiqueta_conteo_total.setText(f"(Total: {total} {sufijo})")
        hay_varias = self.total_paginas > 1
        self.boton_primera_pagina.setEnabled(
            hay_varias and self.pagina_actual > 1
        )
        self.boton_anterior_pagina.setEnabled(
            hay_varias and self.pagina_actual > 1
        )
        self.boton_siguiente_pagina.setEnabled(
            hay_varias and self.pagina_actual < self.total_paginas
        )
        self.boton_ultima_pagina.setEnabled(
            hay_varias and self.pagina_actual < self.total_paginas
        )
        self.combo_tamano_pagina.setEnabled(total > 0)

    def cargar_catalogo(
        self, *, reiniciar_pagina: bool = False
    ) -> list[DatosProductoCatalogo]:
        """Carga una pagina del catalogo en la tabla mediante SQL (LIMIT/OFFSET)."""
        if reiniciar_pagina:
            self.pagina_actual = 1
        criterio = normalizar_codigo_lector(self.campo_filtro.text())
        self.campo_filtro.setText(criterio)
        try:
            pagina_resultado = consultar_catalogo_paginado_ui(
                self._contexto.gestion_catalogo,
                criterio=criterio,
                actor_id=self._usuario.id,
                incluir_desactivados=self.casilla_ver_desactivados.isChecked(),
                pagina=self.pagina_actual,
                tamano_pagina=self.tamano_pagina,
            )
        except (ErrorCatalogo, ErrorUsuarios) as exc:
            self.total_productos = 0
            self.productos_listados = []
            self.pagina_actual = 1
            self.total_paginas = 1
            self.tabla_productos.setRowCount(0)
            self._actualizar_controles_paginacion()
            self._mostrar_error(str(exc))
            return []

        productos = list(pagina_resultado.items)
        self.total_productos = pagina_resultado.total
        self.pagina_actual = pagina_resultado.pagina
        self.total_paginas = (
            max(1, math.ceil(self.total_productos / self.tamano_pagina))
            if self.total_productos > 0
            else 1
        )
        self.productos_listados = productos
        self.tabla_productos.setRowCount(len(productos))
        for fila, prod in enumerate(productos):
            estado_str = (
                f"{prod.stock} (Activo)"
                if prod.activo
                else f"{prod.stock} (Desactivado)"
            )
            valores = [
                prod.codigo,
                prod.nombre,
                prod.categoria,
                prod.talle,
                formatear_moneda(prod.precio_compra),
                formatear_moneda(prod.precio_venta),
                estado_str,
            ]
            for col, texto in enumerate(valores):
                self.tabla_productos.setItem(
                    fila, col, QTableWidgetItem(texto)
                )
        self.tabla_productos.scrollToTop()
        self._actualizar_controles_paginacion()
        return productos

    def _al_seleccionar_producto(self) -> None:
        filas = self.tabla_productos.selectionModel().selectedRows()
        if not filas:
            return
        indice = filas[0].row()
        if 0 <= indice < len(self.productos_listados):
            self.cargar_producto_en_formulario(self.productos_listados[indice])

    def cargar_producto_en_formulario(
        self, prod: DatosProductoCatalogo
    ) -> None:
        """Rellena los campos del formulario con los datos de un producto."""
        self.campo_codigo.setText(prod.codigo)
        self.campo_nombre.setText(prod.nombre)
        self.campo_categoria.setText(prod.categoria)
        self.campo_talle.setText(prod.talle)
        self.campo_precio_compra.setText(
            f"{prod.precio_compra:.2f}" if prod.precio_compra is not None else "0.00"
        )
        self.campo_precio_venta.setText(f"{prod.precio_venta:.2f}")

    def limpiar_formulario(self) -> None:
        """Cancela la edicion actual y limpia los campos."""
        self.campo_codigo.clear()
        self.campo_nombre.clear()
        self.campo_categoria.clear()
        self.campo_talle.clear()
        self.campo_precio_compra.clear()
        self.campo_precio_venta.clear()
        self.tabla_productos.clearSelection()

    def ejecutar_alta_producto(self) -> DatosProductoCatalogo | None:
        """Variante A: Da de alta un producto nuevo con stock cero."""
        try:
            precio_compra = parsear_decimal(
                self.campo_precio_compra.text(), "precio_compra"
            )
            precio_venta = parsear_decimal(
                self.campo_precio_venta.text(), "precio_venta"
            )
        except ValueError as exc:
            self._mostrar_error(str(exc))
            return None

        codigo = normalizar_codigo_lector(self.campo_codigo.text())
        self.campo_codigo.setText(codigo)
        try:
            creado = self._contexto.gestion_catalogo.crear_producto(
                codigo=codigo,
                nombre=self.campo_nombre.text(),
                categoria=self.campo_categoria.text(),
                talle=self.campo_talle.text(),
                precio_compra=precio_compra,
                precio_venta=precio_venta,
                actor_id=self._usuario.id,
            )
        except (ErrorCatalogo, ErrorUsuarios) as exc:
            logger.warning("Rechazo de alta de producto en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultimo_producto_operado = creado
        self.cargar_catalogo()
        self._mostrar_exito(
            f"Producto '{creado.codigo}' ({creado.nombre}) creado con stock {creado.stock}."
        )
        self.catalogo_actualizado.emit(creado)
        return creado

    def ejecutar_modificacion_producto(self) -> DatosProductoCatalogo | None:
        """Variante B: Modifica los datos y precios de un producto existente."""
        try:
            precio_compra = parsear_decimal(
                self.campo_precio_compra.text(), "precio_compra"
            )
            precio_venta = parsear_decimal(
                self.campo_precio_venta.text(), "precio_venta"
            )
        except ValueError as exc:
            self._mostrar_error(str(exc))
            return None

        codigo = normalizar_codigo_lector(self.campo_codigo.text())
        self.campo_codigo.setText(codigo)
        try:
            modificado = self._contexto.gestion_catalogo.modificar_producto(
                codigo=codigo,
                actor_id=self._usuario.id,
                nombre=self.campo_nombre.text(),
                categoria=self.campo_categoria.text(),
                talle=self.campo_talle.text(),
                precio_compra=precio_compra,
                precio_venta=precio_venta,
            )
        except (ErrorCatalogo, ErrorUsuarios) as exc:
            logger.warning("Rechazo de modificacion de producto en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultimo_producto_operado = modificado
        self.cargar_catalogo()
        self._mostrar_exito(
            f"Producto '{modificado.codigo}' modificado. Nuevo precio venta: "
            f"{formatear_moneda(modificado.precio_venta)}."
        )
        self.catalogo_actualizado.emit(modificado)
        return modificado

    def ejecutar_desactivacion_producto(self) -> DatosProductoCatalogo | None:
        """Variante C: Desactiva el producto y pone su stock en cero."""
        codigo = normalizar_codigo_lector(self.campo_codigo.text())
        self.campo_codigo.setText(codigo)
        if codigo:
            confirmado = solicitar_confirmacion_accion(
                self,
                "Confirmar desactivación de producto",
                f"¿Está seguro de que desea desactivar el producto '{codigo}'?\n"
                "Esta acción pondrá su stock en 0.",
                confirmador=self.confirmador_accion,
                exigir_dialogo_modal=self.requerir_confirmacion_modal,
            )
            if not confirmado:
                self._mostrar_exito("Desactivación cancelada por el usuario.")
                return None

        try:
            desactivado = self._contexto.gestion_catalogo.desactivar_producto(
                codigo=codigo,
                actor_id=self._usuario.id,
            )
        except (ErrorCatalogo, ErrorUsuarios) as exc:
            logger.warning("Rechazo de desactivacion de producto en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultimo_producto_operado = desactivado
        self.cargar_catalogo()
        self._mostrar_exito(
            f"Producto '{desactivado.codigo}' desactivado (stock puesto en {desactivado.stock})."
        )
        self.catalogo_actualizado.emit(desactivado)
        return desactivado

    def ejecutar_reactivacion_producto(self) -> DatosProductoCatalogo | None:
        """Reactiva un producto previamente desactivado manteniendo su stock en cero."""
        codigo = normalizar_codigo_lector(self.campo_codigo.text())
        self.campo_codigo.setText(codigo)
        try:
            reactivado = self._contexto.gestion_catalogo.reactivar_producto(
                codigo=codigo,
                actor_id=self._usuario.id,
            )
        except (ErrorCatalogo, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.ultimo_producto_operado = reactivado
        self.cargar_catalogo()
        self._mostrar_exito(
            f"Producto '{reactivado.codigo}' reactivado (stock actual: {reactivado.stock})."
        )
        self.catalogo_actualizado.emit(reactivado)
        return reactivado

    def _mostrar_error(self, mensaje: str) -> None:
        self.ultimo_error = mensaje
        self.ultimo_mensaje = ""
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=True)

    def _mostrar_exito(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=False)
