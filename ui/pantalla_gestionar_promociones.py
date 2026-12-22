"""Pantalla del caso de uso 6.11: Gestionar promociones."""

from datetime import date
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

from logica.caja import MedioPago
from logica.usuarios import DatosUsuario, ErrorUsuarios
from logica.ventas import (
    CUOTAS_PROMOCION_VALIDAS,
    DatosPromocion,
    ErrorVentas,
)
from ui.contexto import (
    ContextoServiciosUI,
    etiqueta_medio_pago,
    formatear_fecha_hora,
    parsear_decimal,
)
from ui.estilos import (
    configurar_formulario,
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.gestionar_promociones")


def _parsear_fecha_opcional(texto: str) -> date | None:
    """Convierte una cadena AAAA-MM-DD opcional en date o None."""
    limpio = texto.strip()
    if not limpio:
        return None
    try:
        return date.fromisoformat(limpio)
    except ValueError as exc:
        raise ValueError(
            "El campo 'fecha_limite' debe tener formato AAAA-MM-DD (ej: 2026-12-31)."
        ) from exc


def _texto_estado_promocion(promo: DatosPromocion) -> str:
    """Devuelve la descripcion legible del estado de vigencia de una promocion."""
    if not promo.activa:
        return "Desactivada"
    if not promo.vigente:
        return "Vencida"
    return "Vigente"


class PantallaGestionarPromociones(QWidget):
    """Pantalla exclusiva del Administrador para alta, modificacion y desactivacion de promociones en cuotas (CU 6.11)."""

    promociones_actualizadas = Signal(object)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.promociones_listadas: list[DatosPromocion] = []
        self.promocion_seleccionada: DatosPromocion | None = None
        self.ultima_promocion_operada: DatosPromocion | None = None
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        fila_cab = QHBoxLayout()
        titulo = QLabel("Gestionar promociones de venta en cuotas")
        estilizar_titulo_pantalla(titulo)
        self.boton_refrescar = QPushButton("Actualizar listado", self)
        estilizar_boton(self.boton_refrescar, "primario")
        self.boton_refrescar.clicked.connect(self.cargar_promociones)
        fila_cab.addWidget(titulo)
        fila_cab.addStretch(1)
        fila_cab.addWidget(self.boton_refrescar)
        diseno.addLayout(fila_cab)

        self.tabla_promociones = QTableWidget(0, 6, self)
        self.tabla_promociones.setHorizontalHeaderLabels(
            [
                "Nombre",
                "Medio de pago",
                "Cuotas",
                "Recargo (%)",
                "Fecha limite",
                "Estado",
            ]
        )
        self.tabla_promociones.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_promociones.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.tabla_promociones.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        estilizar_tabla(self.tabla_promociones)
        self.tabla_promociones.setMinimumHeight(140)
        self.tabla_promociones.itemSelectionChanged.connect(
            self._al_seleccionar_promocion
        )
        diseno.addWidget(self.tabla_promociones, stretch=1)

        grupo_form = QGroupBox(
            "Operaciones: Crear, Modificar o Desactivar promocion (2, 3, 4 o 6 cuotas)",
            self,
        )
        formulario = QFormLayout(grupo_form)
        configurar_formulario(formulario)

        self.campo_nombre = QLineEdit(grupo_form)
        self.campo_nombre.setPlaceholderText(
            "Nombre de la promocion (ej: Visa 3 cuotas)"
        )

        self.combo_medio_pago = QComboBox(grupo_form)
        self.combo_medio_pago.addItem(
            etiqueta_medio_pago(MedioPago.CREDITO_CUOTAS),
            MedioPago.CREDITO_CUOTAS.value,
        )

        self.combo_cuotas = QComboBox(grupo_form)
        for cant_cuotas in CUOTAS_PROMOCION_VALIDAS:
            self.combo_cuotas.addItem(f"{cant_cuotas} cuotas", cant_cuotas)

        self.campo_porcentaje_recargo = QLineEdit(grupo_form)
        self.campo_porcentaje_recargo.setPlaceholderText(
            "Porcentaje de recargo (ej: 15.00 o 0.00)"
        )

        self.campo_fecha_limite = QLineEdit(grupo_form)
        self.campo_fecha_limite.setPlaceholderText(
            "Opcional: AAAA-MM-DD (vacio = sin fecha limite)"
        )

        formulario.addRow("Nombre:", self.campo_nombre)
        formulario.addRow("Medio de pago:", self.combo_medio_pago)
        formulario.addRow("Cantidad de cuotas:", self.combo_cuotas)
        formulario.addRow("Recargo (%):", self.campo_porcentaje_recargo)
        formulario.addRow("Fecha limite:", self.campo_fecha_limite)

        fila_botones = QHBoxLayout()
        self.boton_crear = QPushButton("Crear promocion", grupo_form)
        estilizar_boton(self.boton_crear, "exito")
        self.boton_crear.clicked.connect(self.ejecutar_alta_promocion)

        self.boton_modificar = QPushButton("Guardar modificacion", grupo_form)
        estilizar_boton(self.boton_modificar, "primario")
        self.boton_modificar.clicked.connect(
            self.ejecutar_modificacion_promocion
        )

        self.boton_desactivar = QPushButton("Desactivar promocion", grupo_form)
        estilizar_boton(self.boton_desactivar, "peligro")
        self.boton_desactivar.clicked.connect(
            self.ejecutar_desactivacion_promocion
        )

        self.boton_reactivar = QPushButton("Reactivar promocion", grupo_form)
        estilizar_boton(self.boton_reactivar, "advertencia")
        self.boton_reactivar.clicked.connect(
            self.ejecutar_reactivacion_promocion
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

    def cargar_promociones(self) -> list[DatosPromocion]:
        """Paso 1: Lista las promociones registradas delegando en GestionVentas.listar_promociones."""
        try:
            promociones = self._contexto.gestion_ventas.listar_promociones(
                actor_id=self._usuario.id,
                solo_vigentes=False,
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return []

        self.promociones_listadas = promociones
        self.tabla_promociones.setRowCount(len(promociones))
        for fila, promo in enumerate(promociones):
            valores = [
                promo.nombre,
                etiqueta_medio_pago(promo.medio_pago),
                f"{promo.cuotas} cuotas",
                f"{promo.porcentaje_recargo:.2f} %",
                formatear_fecha_hora(promo.fecha_limite)
                if promo.fecha_limite is not None
                else "Sin limite",
                _texto_estado_promocion(promo),
            ]
            for col, texto in enumerate(valores):
                self.tabla_promociones.setItem(
                    fila, col, QTableWidgetItem(texto)
                )
        return promociones

    def _al_seleccionar_promocion(self) -> None:
        filas = self.tabla_promociones.selectionModel().selectedRows()
        if not filas:
            return
        indice = filas[0].row()
        if 0 <= indice < len(self.promociones_listadas):
            self.seleccionar_promocion_para_edicion(
                self.promociones_listadas[indice]
            )

    def seleccionar_promocion_para_edicion(
        self, promo: DatosPromocion
    ) -> None:
        """Carga los datos de la promocion seleccionada en el formulario."""
        self.promocion_seleccionada = promo
        self.campo_nombre.setText(promo.nombre)
        idx_cuotas = self.combo_cuotas.findData(promo.cuotas)
        if idx_cuotas >= 0:
            self.combo_cuotas.setCurrentIndex(idx_cuotas)
        self.campo_porcentaje_recargo.setText(
            f"{promo.porcentaje_recargo:.2f}"
        )
        self.campo_fecha_limite.setText(
            promo.fecha_limite.isoformat()
            if promo.fecha_limite is not None
            else ""
        )

    def limpiar_formulario(self) -> None:
        """Cancela la operacion en curso y limpia el formulario."""
        self.promocion_seleccionada = None
        self.campo_nombre.clear()
        self.combo_cuotas.setCurrentIndex(0)
        self.campo_porcentaje_recargo.clear()
        self.campo_fecha_limite.clear()
        self.tabla_promociones.clearSelection()

    def ejecutar_alta_promocion(self) -> DatosPromocion | None:
        """Pasos 2 a 4 (Alta): Crea y activa una nueva promocion en cuotas."""
        try:
            porcentaje = parsear_decimal(
                self.campo_porcentaje_recargo.text(), "porcentaje_recargo"
            )
            fecha_limite = _parsear_fecha_opcional(
                self.campo_fecha_limite.text()
            )
        except ValueError as exc:
            self._mostrar_error(str(exc))
            return None

        cuotas = int(self.combo_cuotas.currentData() or 2)
        medio_val = str(
            self.combo_medio_pago.currentData()
            or MedioPago.CREDITO_CUOTAS.value
        )

        try:
            creada = self._contexto.gestion_ventas.crear_promocion(
                nombre=self.campo_nombre.text(),
                cuotas=cuotas,
                porcentaje_recargo=porcentaje,
                medio_pago=medio_val,
                fecha_limite=fecha_limite,
                actor_id=self._usuario.id,
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            logger.warning("Rechazo de alta de promocion en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultima_promocion_operada = creada
        self.promocion_seleccionada = creada
        self.cargar_promociones()
        self._mostrar_exito(
            f"Promocion '{creada.nombre}' ({creada.cuotas} cuotas, {creada.porcentaje_recargo:.2f}%) creada y activa."
        )
        self.promociones_actualizadas.emit(creada)
        return creada

    def ejecutar_modificacion_promocion(self) -> DatosPromocion | None:
        """Pasos 2 a 4 (Modificacion): Modifica la promocion seleccionada."""
        if self.promocion_seleccionada is None:
            self._mostrar_error(
                "Seleccione una promocion de la tabla para modificar."
            )
            return None

        try:
            porcentaje = parsear_decimal(
                self.campo_porcentaje_recargo.text(), "porcentaje_recargo"
            )
            fecha_limite = _parsear_fecha_opcional(
                self.campo_fecha_limite.text()
            )
        except ValueError as exc:
            self._mostrar_error(str(exc))
            return None

        cuotas = int(self.combo_cuotas.currentData() or 2)
        limpiar_fecha = fecha_limite is None

        try:
            modificada = self._contexto.gestion_ventas.modificar_promocion(
                self.promocion_seleccionada.id,
                actor_id=self._usuario.id,
                nombre=self.campo_nombre.text(),
                cuotas=cuotas,
                porcentaje_recargo=porcentaje,
                fecha_limite=fecha_limite,
                limpiar_fecha_limite=limpiar_fecha,
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            logger.warning(
                "Rechazo de modificacion de promocion en UI: %s", exc
            )
            self._mostrar_error(str(exc))
            return None

        self.ultima_promocion_operada = modificada
        self.promocion_seleccionada = modificada
        self.cargar_promociones()
        self._mostrar_exito(
            f"Promocion '{modificada.nombre}' ({modificada.cuotas} cuotas) modificada."
        )
        self.promociones_actualizadas.emit(modificada)
        return modificada

    def ejecutar_desactivacion_promocion(self) -> DatosPromocion | None:
        """Pasos 2 a 4 (Desactivacion): Desactiva manualmente la promocion seleccionada."""
        if self.promocion_seleccionada is None:
            self._mostrar_error(
                "Seleccione una promocion de la tabla para desactivar."
            )
            return None

        try:
            desactivada = self._contexto.gestion_ventas.desactivar_promocion(
                self.promocion_seleccionada.id,
                actor_id=self._usuario.id,
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            logger.warning(
                "Rechazo de desactivacion de promocion en UI: %s", exc
            )
            self._mostrar_error(str(exc))
            return None

        self.ultima_promocion_operada = desactivada
        self.promocion_seleccionada = desactivada
        self.cargar_promociones()
        self._mostrar_exito(
            f"Promocion '{desactivada.nombre}' desactivada."
        )
        self.promociones_actualizadas.emit(desactivada)
        return desactivada

    def ejecutar_reactivacion_promocion(self) -> DatosPromocion | None:
        """Reactiva una promocion previamente desactivada."""
        if self.promocion_seleccionada is None:
            self._mostrar_error(
                "Seleccione una promocion de la tabla para reactivar."
            )
            return None

        try:
            reactivada = self._contexto.gestion_ventas.reactivar_promocion(
                self.promocion_seleccionada.id,
                actor_id=self._usuario.id,
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        self.ultima_promocion_operada = reactivada
        self.promocion_seleccionada = reactivada
        self.cargar_promociones()
        self._mostrar_exito(
            f"Promocion '{reactivada.nombre}' reactivada."
        )
        self.promociones_actualizadas.emit(reactivada)
        return reactivada

    def _mostrar_error(self, mensaje: str) -> None:
        self.ultimo_error = mensaje
        self.ultimo_mensaje = ""
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=True)

    def _mostrar_exito(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        mostrar_mensaje_estado(self.etiqueta_estado, mensaje, es_error=False)
