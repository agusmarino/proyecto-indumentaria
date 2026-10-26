"""Pantalla del caso de uso 6.4: Cerrar caja y realizar arqueo por medio de pago."""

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
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)

        titulo = QLabel("Cerrar caja y arqueo por medio de pago")
        titulo.setStyleSheet("font-size: 16px; font-weight: bold;")
        diseno.addWidget(titulo)

        fila_superior = QHBoxLayout()
        self.boton_calcular_esperado = QPushButton(
            "1. Cargar totales esperados de la jornada", self
        )
        self.boton_calcular_esperado.clicked.connect(
            self.cargar_esperado_arqueo
        )
        self.boton_autocompletar_esperado = QPushButton(
            "Copiar esperado a contado", self
        )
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
        self.campos_contado: dict[MedioPago, QLineEdit] = {}
        self.etiquetas_esperado: dict[MedioPago, QLabel] = {}

        for medio in MEDIOS_PAGO_ARQUEO_BASE:
            fila_medio = QHBoxLayout()
            campo = QLineEdit(grupo_contado)
            campo.setPlaceholderText("0.00")
            campo.setText("0.00")
            etiqueta_esp = QLabel("Esperado: -", grupo_contado)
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
        self.boton_previsualizar.clicked.connect(self.previsualizar_arqueo)
        self.boton_confirmar_cierre = QPushButton(
            "4. Confirmar cierre de caja", self
        )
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
        diseno.addWidget(self.tabla_arqueo, stretch=1)

        self.etiqueta_totales = QLabel("", self)
        diseno.addWidget(self.etiqueta_totales)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario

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

        try:
            jornada_cerrada = self._contexto.gestion_caja.cerrar_caja(
                montos,
                actor_id=self._usuario.id,
            )
        except (ErrorCaja, ErrorUsuarios) as exc:
            logger.warning("Rechazo de cierre de caja en UI: %s", exc)
            self._mostrar_error(str(exc))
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
        self.etiqueta_estado.setStyleSheet("color: #b91c1c; font-weight: bold;")
        self.etiqueta_estado.setText(mensaje)

    def _mostrar_aviso(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        self.etiqueta_estado.setStyleSheet("color: #b45309; font-weight: bold;")
        self.etiqueta_estado.setText(mensaje)

    def _mostrar_exito(self, mensaje: str) -> None:
        self.ultimo_error = ""
        self.ultimo_mensaje = mensaje
        self.etiqueta_estado.setStyleSheet("color: #15803d; font-weight: bold;")
        self.etiqueta_estado.setText(mensaje)
