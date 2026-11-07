"""Pantalla del caso de uso 6.5: Consultar productos, stock y precios."""

import logging
import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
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
        self.productos_totales: list[DatosProductoCatalogo] = []
        self.productos_mostrados: list[DatosProductoCatalogo] = []
        self.pagina_actual: int = 1
        self.tamano_pagina: int = 20
        self.total_paginas: int = 1
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()
        self.aplicar_permisos_rol()
        self._actualizar_controles_paginacion()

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

        # Barra de navegacion de paginacion
        fila_paginacion = QHBoxLayout()
        fila_paginacion.setSpacing(8)

        self.boton_primera_pagina = QPushButton("⏮ Primera", self)
        estilizar_boton(self.boton_primera_pagina, "secundario")
        self.boton_primera_pagina.setToolTip("Ir a la primera página")
        self.boton_primera_pagina.clicked.connect(self.ir_a_primera_pagina)

        self.boton_anterior_pagina = QPushButton("◀ Anterior", self)
        estilizar_boton(self.boton_anterior_pagina, "secundario")
        self.boton_anterior_pagina.setToolTip("Ir a la página anterior")
        self.boton_anterior_pagina.clicked.connect(self.ir_a_pagina_anterior)

        self.etiqueta_paginacion = QLabel("Página 1 de 1", self)
        self.etiqueta_paginacion.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.etiqueta_paginacion.setStyleSheet(
            "font-weight: 600; padding: 4px 10px; color: #1E293B;"
        )

        self.boton_siguiente_pagina = QPushButton("Siguiente ▶", self)
        estilizar_boton(self.boton_siguiente_pagina, "secundario")
        self.boton_siguiente_pagina.setToolTip("Ir a la página siguiente")
        self.boton_siguiente_pagina.clicked.connect(self.ir_a_pagina_siguiente)

        self.boton_ultima_pagina = QPushButton("Última ⏭", self)
        estilizar_boton(self.boton_ultima_pagina, "secundario")
        self.boton_ultima_pagina.setToolTip("Ir a la última página")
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

    def ir_a_primera_pagina(self) -> None:
        """Navega a la primera pagina de resultados."""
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
        """Navega a la ultima pagina de resultados."""
        self.cambiar_pagina(self.total_paginas)

    def _al_cambiar_tamano_pagina(self, texto: str) -> None:
        """Ajusta el tamano de pagina y vuelve a la primera pagina."""
        try:
            nuevo_tamano = int(texto)
            if nuevo_tamano > 0 and nuevo_tamano != self.tamano_pagina:
                self.tamano_pagina = nuevo_tamano
                self.cambiar_pagina(1)
        except ValueError:
            pass

    def cambiar_pagina(self, numero_pagina: int) -> list[DatosProductoCatalogo]:
        """Cambia a la pagina solicitada y actualiza la tabla."""
        total = len(self.productos_totales)
        if total == 0:
            self.pagina_actual = 1
            self.total_paginas = 1
            self.productos_mostrados = []
            self._poblar_tabla([])
            self._actualizar_controles_paginacion()
            return []

        self.total_paginas = max(1, math.ceil(total / self.tamano_pagina))
        self.pagina_actual = max(1, min(numero_pagina, self.total_paginas))

        inicio = (self.pagina_actual - 1) * self.tamano_pagina
        fin = inicio + self.tamano_pagina
        self.productos_mostrados = self.productos_totales[inicio:fin]
        self._poblar_tabla(self.productos_mostrados)
        self.tabla_productos.scrollToTop()
        self._actualizar_controles_paginacion()

        if total > self.tamano_pagina:
            mensaje = (
                f"Se encontraron {total} producto(s). "
                f"Mostrando página {self.pagina_actual} de {self.total_paginas}."
            )
            self.ultimo_mensaje = mensaje
            mostrar_mensaje_estado(
                self.etiqueta_estado, mensaje, es_error=False
            )

        return self.productos_mostrados

    def _actualizar_controles_paginacion(self) -> None:
        """Actualiza el estado de los botones e informacion de la paginacion."""
        total = len(self.productos_totales)
        self.total_paginas = max(1, math.ceil(total / self.tamano_pagina)) if total > 0 else 1
        self.pagina_actual = max(1, min(self.pagina_actual, self.total_paginas))

        self.etiqueta_paginacion.setText(
            f"Página {self.pagina_actual} de {self.total_paginas}"
        )
        sufijo = "producto" if total == 1 else "productos"
        self.etiqueta_conteo_total.setText(f"(Total: {total} {sufijo})")

        hay_varias_paginas = self.total_paginas > 1
        self.boton_primera_pagina.setEnabled(hay_varias_paginas and self.pagina_actual > 1)
        self.boton_anterior_pagina.setEnabled(hay_varias_paginas and self.pagina_actual > 1)
        self.boton_siguiente_pagina.setEnabled(
            hay_varias_paginas and self.pagina_actual < self.total_paginas
        )
        self.boton_ultima_pagina.setEnabled(
            hay_varias_paginas and self.pagina_actual < self.total_paginas
        )
        self.combo_tamano_pagina.setEnabled(total > 0)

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
            self.productos_totales = []
            self.productos_mostrados = []
            self.pagina_actual = 1
            self._poblar_tabla([])
            self._actualizar_controles_paginacion()
            mostrar_mensaje_estado(
                self.etiqueta_estado, str(exc), es_error=True
            )
            return []

        self.productos_totales = resultados
        self.pagina_actual = 1
        total = len(resultados)
        self.total_paginas = max(1, math.ceil(total / self.tamano_pagina)) if total > 0 else 1

        if not resultados:
            self.productos_mostrados = []
            self._poblar_tabla([])
            self._actualizar_controles_paginacion()
            mensaje = "No se encontraron productos que coincidan con la busqueda."
            self.ultimo_mensaje = mensaje
            self.ultimo_error = ""
            self.etiqueta_estado.setStyleSheet(
                "background-color: #FFFBEB; color: #B45309; "
                "border: 1.5px solid #FCD34D; border-radius: 8px; "
                "padding: 8px 12px; font-weight: 700;"
            )
            self.etiqueta_estado.setText(mensaje)
            return []

        self.productos_mostrados = resultados[: self.tamano_pagina]
        self._poblar_tabla(self.productos_mostrados)
        self.tabla_productos.scrollToTop()
        self._actualizar_controles_paginacion()

        if total > self.tamano_pagina:
            mensaje = (
                f"Se encontraron {total} producto(s). "
                f"Mostrando página 1 de {self.total_paginas}."
            )
        else:
            mensaje = f"Se encontraron {total} producto(s)."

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
