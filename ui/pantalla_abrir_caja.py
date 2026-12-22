"""Pantalla del caso de uso 6.3: Abrir caja."""

from decimal import Decimal
import logging

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from logica.caja import DatosJornadaCaja, ErrorCaja
from logica.usuarios import DatosUsuario, ErrorUsuarios
from ui.contexto import (
    ContextoServiciosUI,
    formatear_fecha_hora,
    formatear_moneda,
    parsear_decimal,
)
from ui.estilos import (
    configurar_formulario,
    estilizar_boton,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.abrir_caja")


class PantallaAbrirCaja(QWidget):
    """Pantalla para abrir la jornada de caja (CU 6.3)."""

    caja_abierta = Signal(object)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.jornada_actual: DatosJornadaCaja | None = None
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(12)

        titulo = QLabel("Abrir caja")
        estilizar_titulo_pantalla(titulo)
        diseno.addWidget(titulo)

        grupo_estado = QGroupBox("Estado actual de la caja", self)
        diseno_estado = QVBoxLayout(grupo_estado)
        self.etiqueta_jornada_actual = QLabel("Sin verificar", grupo_estado)
        self.etiqueta_jornada_actual.setProperty("rol", "banner_totales")
        self.boton_refrescar_estado = QPushButton(
            "Actualizar estado de caja", grupo_estado
        )
        estilizar_boton(self.boton_refrescar_estado, "secundario")
        self.boton_refrescar_estado.clicked.connect(self.refrescar_estado_caja)
        diseno_estado.addWidget(self.etiqueta_jornada_actual)
        diseno_estado.addWidget(self.boton_refrescar_estado)
        diseno.addWidget(grupo_estado)

        grupo_apertura = QGroupBox("Nueva jornada de caja", self)
        formulario = QFormLayout(grupo_apertura)
        configurar_formulario(formulario)

        self.campo_monto_inicial = QLineEdit(grupo_apertura)
        self.campo_monto_inicial.setPlaceholderText("0.00 (opcional)")
        self.campo_monto_inicial.returnPressed.connect(self.ejecutar_apertura)
        formulario.addRow(
            "Monto inicial en efectivo ($):", self.campo_monto_inicial
        )

        fila_botones = QHBoxLayout()
        self.boton_abrir_caja = QPushButton("Abrir caja", grupo_apertura)
        estilizar_boton(self.boton_abrir_caja, "exito")
        self.boton_abrir_caja.clicked.connect(self.ejecutar_apertura)
        fila_botones.addWidget(self.boton_abrir_caja)
        fila_botones.addStretch(1)
        formulario.addRow(fila_botones)
        diseno.addWidget(grupo_apertura)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)
        diseno.addStretch(1)

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario

    def refrescar_estado_caja(self) -> DatosJornadaCaja | None:
        """Consulta en GestionCaja si existe una jornada abierta actualmente."""
        try:
            jornada = self._contexto.gestion_caja.obtener_jornada_abierta(
                actor_id=self._usuario.id
            )
        except (ErrorCaja, ErrorUsuarios, Exception) as exc:
            self._mostrar_error(str(exc))
            return None

        self.jornada_actual = jornada
        esta_abierta = jornada is not None and bool(getattr(jornada, "abierta", False))
        self.campo_monto_inicial.setEnabled(not esta_abierta)
        self.boton_abrir_caja.setEnabled(not esta_abierta)

        if jornada is None or not getattr(jornada, "abierta", False):
            self.etiqueta_jornada_actual.setText(
                "Estado: Caja cerrada (lista para abrir una nueva jornada)."
            )
            if not self.ultimo_error:
                self.etiqueta_estado.setText("")
        else:
            self.etiqueta_jornada_actual.setText(
                f"Estado: Caja ABIERTA (ID: {jornada.id} | "
                f"Apertura: {formatear_fecha_hora(jornada.fecha_apertura)} | "
                f"Monto inicial: {formatear_moneda(jornada.monto_inicial_efectivo)})"
            )
            self._mostrar_aviso(
                "Ya existe una jornada de caja abierta. Para cerrarla o ver arqueo, vaya a 'Cerrar caja'."
            )
        return jornada

    def ejecutar_apertura(self) -> DatosJornadaCaja | None:
        """Abre la caja delegando en GestionCaja.abrir_caja (CU 6.3)."""
        texto_monto = self.campo_monto_inicial.text().strip()
        monto_inicial: Decimal | None = None
        if texto_monto:
            try:
                monto_inicial = parsear_decimal(
                    texto_monto, "monto_inicial_efectivo"
                )
            except ValueError as exc:
                self._mostrar_error(str(exc))
                return None

        try:
            jornada = self._contexto.gestion_caja.abrir_caja(
                actor_id=self._usuario.id,
                monto_inicial_efectivo=monto_inicial,
            )
        except (ErrorCaja, ErrorUsuarios) as exc:
            logger.warning("Rechazo de apertura de caja en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None
        except Exception as exc:
            logger.exception("Error inesperado al abrir caja en UI: %s", exc)
            self._mostrar_error(f"Error al abrir caja: {exc}")
            return None

        self.jornada_actual = jornada
        self.campo_monto_inicial.clear()
        self.refrescar_estado_caja()
        self._mostrar_exito(
            f"Caja abierta exitosamente (Jornada {jornada.id}). "
            f"Monto inicial: {formatear_moneda(jornada.monto_inicial_efectivo)}."
        )
        self.caja_abierta.emit(jornada)
        return jornada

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
