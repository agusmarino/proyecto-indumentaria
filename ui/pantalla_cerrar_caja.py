"""Pantalla del caso de uso 6.4: Cerrar caja y realizar arqueo por medio de pago."""

from collections.abc import Callable
from decimal import Decimal
import logging

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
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

from logica.caja import (
    MEDIOS_PAGO_ARQUEO_BASE,
    DatosJornadaCaja,
    ErrorCaja,
    MedioPago,
    ResumenArqueoCaja,
)
from logica.usuarios import DatosUsuario, ErrorUsuarios
from ui.contexto import (
    ContextoServiciosUI,
    etiqueta_medio_pago,
    formatear_moneda,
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

logger = logging.getLogger("indumentaria.ui.cerrar_caja")


class PantallaCerrarCaja(QWidget):
    """Pantalla para realizar el arqueo y cerrar la jornada de caja (CU 6.4)."""

    caja_cerrada = Signal(object)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.esperados_actuales: dict[MedioPago, Decimal] = {}
        self.ultimo_resumen_arqueo: ResumenArqueoCaja | None = None
        self.ultima_jornada_cerrada: DatosJornadaCaja | None = None
        self.confirmador_accion: Callable[[str, str], bool] | None = None
        self.requerir_confirmacion_modal: bool = False
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        titulo = QLabel("Cerrar caja y arqueo por medio de pago")
        estilizar_titulo_pantalla(titulo)
        diseno.addWidget(titulo)

        fila_superior = QHBoxLayout()
        self.boton_calcular_esperado = QPushButton(
            "1. Cargar totales esperados de la jornada", self
        )
        estilizar_boton(self.boton_calcular_esperado, "primario")
        self.boton_calcular_esperado.clicked.connect(
            self.cargar_esperado_arqueo
        )
        self.boton_autocompletar_esperado = QPushButton(
            "Copiar esperado a contado", self
        )
        estilizar_boton(self.boton_autocompletar_esperado, "secundario")
        self.boton_autocompletar_esperado.clicked.connect(
            self.autocompletar_con_esperado
        )
        fila_superior.addWidget(self.boton_calcular_esperado)
        fila_superior.addWidget(self.boton_autocompletar_esperado)
        fila_superior.addStretch(1)
        diseno.addLayout(fila_superior)

        grupo_contado = QGroupBox(
            "2. Ingresar montos contados por medio de pago", self
        )
        formulario = QFormLayout(grupo_contado)
        configurar_formulario(formulario)
        self.campos_contado: dict[MedioPago, QLineEdit] = {}
        self.etiquetas_esperado: dict[MedioPago, QLabel] = {}

        for medio in MEDIOS_PAGO_ARQUEO_BASE:
            fila_medio = QHBoxLayout()
            campo = QLineEdit(grupo_contado)
            campo.setPlaceholderText("0.00")
            campo.setText("0.00")
            etiqueta_esp = QLabel("Esperado: -", grupo_contado)
            etiqueta_esp.setMinimumWidth(150)
            fila_medio.addWidget(campo, stretch=1)
            fila_medio.addWidget(etiqueta_esp)
            formulario.addRow(f"{etiqueta_medio_pago(medio)} ($):", fila_medio)
            self.campos_contado[medio] = campo
            self.etiquetas_esperado[medio] = etiqueta_esp

        diseno.addWidget(grupo_contado)

        fila_acciones = QHBoxLayout()
        self.boton_previsualizar = QPushButton(
            "3. Previsualizar diferencias", self
        )
        estilizar_boton(self.boton_previsualizar, "primario")
        self.boton_previsualizar.clicked.connect(self.previsualizar_arqueo)
        self.boton_confirmar_cierre = QPushButton(
            "4. Confirmar cierre de caja", self
        )
        estilizar_boton(self.boton_confirmar_cierre, "exito")
        self.boton_confirmar_cierre.clicked.connect(self.confirmar_cierre_caja)
        fila_acciones.addWidget(self.boton_previsualizar)
        fila_acciones.addWidget(self.boton_confirmar_cierre)
        fila_acciones.addStretch(1)
        diseno.addLayout(fila_acciones)

        self.tabla_arqueo = QTableWidget(0, 4, self)
        self.tabla_arqueo.setHorizontalHeaderLabels(
            ["Medio de pago", "Monto esperado", "Monto contado", "Diferencia"]
        )
        self.tabla_arqueo.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_arqueo.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        estilizar_tabla(self.tabla_arqueo)
        self.tabla_arqueo.setMinimumHeight(140)
        diseno.addWidget(self.tabla_arqueo, stretch=1)

        self.etiqueta_totales = QLabel("", self)
        self.etiqueta_totales.setProperty("rol", "banner_totales")
        self.etiqueta_totales.setWordWrap(True)
        diseno.addWidget(self.etiqueta_totales)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario

    def configurar_estado_caja(self, caja_abierta: bool) -> None:
        """Habilita o deshabilita los controles de arqueo segun si la caja esta abierta o cerrada."""
        self.boton_calcular_esperado.setEnabled(caja_abierta)
        self.boton_autocompletar_esperado.setEnabled(caja_abierta)
        self.boton_previsualizar.setEnabled(caja_abierta)
        self.boton_confirmar_cierre.setEnabled(caja_abierta)
        for campo in self.campos_contado.values():
            campo.setEnabled(caja_abierta)

        if not caja_abierta:
            self.esperados_actuales = {}
            for etiqueta in self.etiquetas_esperado.values():
                etiqueta.setText("Esperado: -")
            self._mostrar_aviso(
                "No hay una caja abierta actualmente. Para poder operar y realizar arqueos, "
                "debe abrir una jornada desde el menú 'Abrir caja'."
            )

    def cargar_esperado_arqueo(self) -> dict[MedioPago, Decimal] | None:
        """Calcula y muestra el monto esperado por cada medio de pago (CU 6.4 paso 2)."""
        try:
            esperados = self._contexto.gestion_caja.calcular_esperado_arqueo(
                actor_id=self._usuario.id
            )
        except (ErrorCaja, ErrorUsuarios) as exc:
            logger.warning("No se pudo calcular esperado de arqueo en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None
        except Exception as exc:
            logger.exception("Error inesperado al calcular esperado de arqueo en UI: %s", exc)
            self._mostrar_error(f"Error al calcular esperado de arqueo: {exc}")
            return None

        self.esperados_actuales = esperados
        for medio, etiqueta in self.etiquetas_esperado.items():
            monto = esperados.get(medio, Decimal("0.00"))
            etiqueta.setText(f"Esperado: {formatear_moneda(monto)}")

        self._mostrar_exito(
            "Totales esperados calculados. Ingrese los montos contados."
        )
        return esperados

    def autocompletar_con_esperado(self) -> None:
        """Rellena los campos de monto contado con los montos esperados actuales."""
        if not self.esperados_actuales:
            self.cargar_esperado_arqueo()
        for medio, campo in self.campos_contado.items():
            monto = self.esperados_actuales.get(medio, Decimal("0.00"))
            campo.setText(f"{monto.quantize(Decimal('0.01')):.2f}")

    def _leer_montos_contados(self) -> dict[MedioPago, Decimal] | None:
        montos: dict[MedioPago, Decimal] = {}
        for medio, campo in self.campos_contado.items():
            texto = campo.text().strip() or "0.00"
            try:
                montos[medio] = parsear_decimal(
                    texto, f"monto contado ({etiqueta_medio_pago(medio)})"
                )
            except ValueError as exc:
                self._mostrar_error(str(exc))
                return None
        return montos

    def previsualizar_arqueo(self) -> ResumenArqueoCaja | None:
        """Calcula y muestra las diferencias sin cerrar la caja (CU 6.4 pasos 2 a 4)."""
        montos = self._leer_montos_contados()
        if montos is None:
            return None

        try:
            resumen = self._contexto.gestion_caja.previsualizar_arqueo(
                montos,
                actor_id=self._usuario.id,
            )
        except (ErrorCaja, ErrorUsuarios) as exc:
            logger.warning("Rechazo al previsualizar arqueo en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultimo_resumen_arqueo = resumen
        self._poblar_tabla_arqueo(resumen.arqueos)
        self.etiqueta_totales.setText(
            f"Total esperado: {formatear_moneda(resumen.total_esperado)} | "
            f"Total contado: {formatear_moneda(resumen.total_contado)} | "
            f"Diferencia total: {formatear_moneda(resumen.diferencia_total)}"
        )

        if resumen.tiene_diferencias:
            self._mostrar_aviso(
                "Arqueo previsualizado: se detectaron diferencias entre lo esperado y lo contado."
            )
        else:
            self._mostrar_exito(
                "Arqueo previsualizado sin diferencias. Puede confirmar el cierre."
            )
        return resumen

    def confirmar_cierre_caja(self) -> DatosJornadaCaja | None:
        """Confirma el cierre de la jornada actual y registra el arqueo (CU 6.4 pasos 5 y 6)."""
        montos = self._leer_montos_contados()
        if montos is None:
            return None

        total_contado = sum(montos.values(), Decimal("0.00"))
        confirmado = solicitar_confirmacion_accion(
            self,
            "Confirmar cierre de caja",
            f"¿Está seguro de que desea cerrar la jornada de caja actual "
            f"(Total contado: {formatear_moneda(total_contado)})?",
            confirmador=self.confirmador_accion,
            exigir_dialogo_modal=self.requerir_confirmacion_modal,
        )
        if not confirmado:
            self._mostrar_exito("Cierre de caja cancelado por el usuario.")
            return None

        try:
            jornada_cerrada = self._contexto.gestion_caja.cerrar_caja(
                montos,
                actor_id=self._usuario.id,
            )
        except (ErrorCaja, ErrorUsuarios) as exc:
            logger.warning("Rechazo de cierre de caja en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None
        except Exception as exc:
            logger.exception("Error inesperado al cerrar caja en UI: %s", exc)
            self._mostrar_error(f"Error al cerrar caja: {exc}")
            return None

        self.ultima_jornada_cerrada = jornada_cerrada
        self._poblar_tabla_arqueo(jornada_cerrada.arqueos)

        if jornada_cerrada.tiene_diferencias:
            self._mostrar_aviso(
                f"Caja cerrada con diferencias registradas (Jornada {jornada_cerrada.id})."
            )
        else:
            self._mostrar_exito(
                f"Caja cerrada exitosamente sin diferencias (Jornada {jornada_cerrada.id})."
            )

        self.caja_cerrada.emit(jornada_cerrada)
        self.configurar_estado_caja(False)
        return jornada_cerrada

    def _poblar_tabla_arqueo(self, arqueos: tuple) -> None:
        self.tabla_arqueo.setRowCount(len(arqueos))
        for fila, arq in enumerate(arqueos):
            valores = [
                etiqueta_medio_pago(arq.medio_pago),
                formatear_moneda(arq.monto_esperado),
                formatear_moneda(arq.monto_contado),
                formatear_moneda(arq.diferencia),
            ]
            for col, texto in enumerate(valores):
                self.tabla_arqueo.setItem(fila, col, QTableWidgetItem(texto))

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
