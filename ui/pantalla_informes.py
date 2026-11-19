"""Pantalla del caso de uso 6.12: Consultar informes de ventas."""

from datetime import date, datetime
import logging
from uuid import UUID

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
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
from logica.caja import ErrorCaja
from logica.informes import (
    ErrorInformes,
    InformeVentas,
    MedioPagoInforme,
    TipoMovimientoInforme,
    TipoPeriodoInforme,
)
from logica.usuarios import DatosUsuario, ErrorUsuarios
from ui.contexto import (
    ETIQUETAS_TIPO_MOVIMIENTO,
    ContextoServiciosUI,
    etiqueta_medio_pago,
    formatear_fecha_hora,
    formatear_moneda,
    parsear_uuid,
)
from ui.estilos import (
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.informes")


class PantallaConsultarInformes(QWidget):
    """Pantalla exclusiva del Administrador para consultar informes de ventas (CU 6.12)."""

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.ultimo_informe: InformeVentas | None = None
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        titulo = QLabel("Consultar informes de ventas")
        estilizar_titulo_pantalla(titulo)
        diseno.addWidget(titulo)

        # Paso 1 y 2: Seleccion de tipo de periodo, parametros y filtros
        grupo_parametros = QGroupBox("Parametros del informe", self)
        diseno_param = QVBoxLayout(grupo_parametros)

        fila_periodo = QHBoxLayout()
        self.combo_tipo_periodo = QComboBox(grupo_parametros)
        self.combo_tipo_periodo.addItem(
            "Por jornada de caja", TipoPeriodoInforme.JORNADA.value
        )
        self.combo_tipo_periodo.addItem(
            "Semanal (lunes a domingo)", TipoPeriodoInforme.SEMANAL.value
        )
        self.combo_tipo_periodo.addItem(
            "Mensual (mes calendario)", TipoPeriodoInforme.MENSUAL.value
        )

        self.campo_jornada_id = QLineEdit(grupo_parametros)
        self.campo_jornada_id.setPlaceholderText("UUID de la jornada de caja")
        self.campo_jornada_id.returnPressed.connect(self.generar_informe)
        self.boton_usar_jornada_abierta = QPushButton(
            "Usar jornada abierta", grupo_parametros
        )
        estilizar_boton(self.boton_usar_jornada_abierta, "secundario")
        self.boton_usar_jornada_abierta.clicked.connect(
            self.cargar_id_jornada_abierta
        )

        hoy = datetime.now(tz=ZONA_HORARIA).date()
        self.campo_fecha_referencia = QDateEdit(grupo_parametros)
        self.campo_fecha_referencia.setCalendarPopup(True)
        self.campo_fecha_referencia.setDate(QDate(hoy.year, hoy.month, hoy.day))

        self.campo_anio = QSpinBox(grupo_parametros)
        self.campo_anio.setMinimum(1900)
        self.campo_anio.setMaximum(9999)
        self.campo_anio.setValue(hoy.year)

        self.campo_mes = QSpinBox(grupo_parametros)
        self.campo_mes.setMinimum(1)
        self.campo_mes.setMaximum(12)
        self.campo_mes.setValue(hoy.month)

        self.etiqueta_jornada_id = QLabel("Jornada ID:", grupo_parametros)
        self.etiqueta_fecha_sem = QLabel("Fecha sem.:", grupo_parametros)
        self.etiqueta_anio = QLabel("Anio:", grupo_parametros)
        self.etiqueta_mes = QLabel("Mes:", grupo_parametros)

        fila_periodo.addWidget(QLabel("Periodo:", grupo_parametros))
        fila_periodo.addWidget(self.combo_tipo_periodo)
        fila_periodo.addWidget(self.etiqueta_jornada_id)
        fila_periodo.addWidget(self.campo_jornada_id, stretch=1)
        fila_periodo.addWidget(self.boton_usar_jornada_abierta)
        fila_periodo.addWidget(self.etiqueta_fecha_sem)
        fila_periodo.addWidget(self.campo_fecha_referencia)
        fila_periodo.addWidget(self.etiqueta_anio)
        fila_periodo.addWidget(self.campo_anio)
        fila_periodo.addWidget(self.etiqueta_mes)
        fila_periodo.addWidget(self.campo_mes)
        diseno_param.addLayout(fila_periodo)

        self.combo_tipo_periodo.currentIndexChanged.connect(
            self._actualizar_controles_periodo
        )
        self._actualizar_controles_periodo()

        fila_filtros = QHBoxLayout()
        self.combo_filtro_medio = QComboBox(grupo_parametros)
        self.combo_filtro_medio.addItem("Todos los medios de pago", "")
        for medio in MedioPagoInforme:
            self.combo_filtro_medio.addItem(
                etiqueta_medio_pago(medio), medio.value
            )

        self.combo_filtro_movimiento = QComboBox(grupo_parametros)
        self.combo_filtro_movimiento.addItem("Todos los movimientos", "")
        for tipo_mov in TipoMovimientoInforme:
            self.combo_filtro_movimiento.addItem(
                ETIQUETAS_TIPO_MOVIMIENTO.get(tipo_mov.value, tipo_mov.value),
                tipo_mov.value,
            )

        self.boton_generar_informe = QPushButton(
            "Generar informe", grupo_parametros
        )
        estilizar_boton(self.boton_generar_informe, "primario")
        self.boton_generar_informe.clicked.connect(self.generar_informe)

        fila_filtros.addWidget(QLabel("Medio de pago:", grupo_parametros))
        fila_filtros.addWidget(self.combo_filtro_medio)
        fila_filtros.addWidget(QLabel("Tipo movimiento:", grupo_parametros))
        fila_filtros.addWidget(self.combo_filtro_movimiento)
        fila_filtros.addStretch(1)
        fila_filtros.addWidget(self.boton_generar_informe)
        diseno_param.addLayout(fila_filtros)
        diseno.addWidget(grupo_parametros)

        # Paso 3 y 4: Tabla de movimientos y totales por medio de pago
        self.tabla_movimientos = QTableWidget(0, 5, self)
        self.tabla_movimientos.setHorizontalHeaderLabels(
            [
                "Fecha y hora",
                "Movimiento",
                "Comprobante",
                "Medios de pago",
                "Total",
            ]
        )
        self.tabla_movimientos.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_movimientos.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        estilizar_tabla(self.tabla_movimientos)
        diseno.addWidget(self.tabla_movimientos, stretch=2)

        grupo_totales = QGroupBox("Totales por medio de pago", self)
        diseno_totales = QVBoxLayout(grupo_totales)
        self.tabla_totales = QTableWidget(0, 2, grupo_totales)
        self.tabla_totales.setHorizontalHeaderLabels(
            ["Medio de pago", "Total acumulado"]
        )
        self.tabla_totales.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_totales.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.tabla_totales.setMaximumHeight(140)
        estilizar_tabla(self.tabla_totales)
        diseno_totales.addWidget(self.tabla_totales)

        self.etiqueta_resumen_general = QLabel(
            "Total general: $ 0.00", grupo_totales
        )
        self.etiqueta_resumen_general.setProperty("rol", "banner_totales")
        diseno_totales.addWidget(self.etiqueta_resumen_general)
        diseno.addWidget(grupo_totales, stretch=1)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def _actualizar_controles_periodo(self) -> None:
        """Habilita y muestra unicamente los parametros correspondientes al periodo elegido."""
        periodo_str = str(
            self.combo_tipo_periodo.currentData()
            or TipoPeriodoInforme.JORNADA.value
        )
        es_jornada = periodo_str == TipoPeriodoInforme.JORNADA.value
        es_semanal = periodo_str == TipoPeriodoInforme.SEMANAL.value
        es_mensual = periodo_str == TipoPeriodoInforme.MENSUAL.value

        for widget_j in (
            self.etiqueta_jornada_id,
            self.campo_jornada_id,
            self.boton_usar_jornada_abierta,
        ):
            widget_j.setEnabled(es_jornada)
            widget_j.setVisible(es_jornada)

        for widget_s in (self.etiqueta_fecha_sem, self.campo_fecha_referencia):
            widget_s.setEnabled(es_semanal)
            widget_s.setVisible(es_semanal)

        for widget_m in (
            self.etiqueta_anio,
            self.campo_anio,
            self.etiqueta_mes,
            self.campo_mes,
        ):
            widget_m.setEnabled(es_mensual)
            widget_m.setVisible(es_mensual)

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario

    def registrar_jornada_conocida(self, jornada_id: UUID) -> None:
        """Permite precargar el UUID de una jornada recien abierta o cerrada."""
        self.campo_jornada_id.setText(str(jornada_id))

    def cargar_id_jornada_abierta(self) -> UUID | None:
        """Obtiene el ID de la jornada abierta actual desde GestionCaja."""
        try:
            jornada = self._contexto.gestion_caja.obtener_jornada_abierta(
                actor_id=self._usuario.id
            )
        except (ErrorCaja, ErrorUsuarios) as exc:
            self._mostrar_error(str(exc))
            return None

        if jornada is None:
            self._mostrar_aviso("No hay una jornada de caja abierta actualmente.")
            return None

        self.campo_jornada_id.setText(str(jornada.id))
        return jornada.id

    def generar_informe(self) -> InformeVentas | None:
        """Genera el informe delegando en ConsultaInformes.consultar_informe (CU 6.12)."""
        periodo_str = str(
            self.combo_tipo_periodo.currentData()
            or TipoPeriodoInforme.JORNADA.value
        )
        periodo = TipoPeriodoInforme.desde_valor(periodo_str)

        filtro_medio = (
            str(self.combo_filtro_medio.currentData() or "") or None
        )
        filtro_mov = (
            str(self.combo_filtro_movimiento.currentData() or "") or None
        )

        jornada_uuid: UUID | None = None
        fecha_ref: date | None = None
        anio: int | None = None
        mes: int | None = None

        if periodo == TipoPeriodoInforme.JORNADA:
            texto_j = self.campo_jornada_id.text().strip()
            if not texto_j:
                jornada_uuid = self.cargar_id_jornada_abierta()
                if jornada_uuid is None:
                    self._mostrar_error(
                        "Ingrese el UUID de la jornada a consultar."
                    )
                    return None
            else:
                try:
                    jornada_uuid = parsear_uuid(texto_j, "jornada_id")
                except ValueError as exc:
                    self._mostrar_error(str(exc))
                    return None
        elif periodo == TipoPeriodoInforme.SEMANAL:
            qd = self.campo_fecha_referencia.date()
            fecha_ref = date(qd.year(), qd.month(), qd.day())
        else:
            anio = int(self.campo_anio.value())
            mes = int(self.campo_mes.value())

        try:
            informe = self._contexto.consulta_informes.consultar_informe(
                periodo,
                actor_id=self._usuario.id,
                jornada_id=jornada_uuid,
                fecha_referencia=fecha_ref,
                anio=anio,
                mes=mes,
                medio_pago=filtro_medio,
                tipo_movimiento=filtro_mov,
            )
        except (ErrorInformes, ErrorUsuarios) as exc:
            logger.warning("Rechazo al consultar informe en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.ultimo_informe = informe
        self._poblar_vista_informe(informe)
        return informe

    def _poblar_vista_informe(self, informe: InformeVentas) -> None:
        self.tabla_movimientos.setRowCount(len(informe.movimientos))
        for fila, mov in enumerate(informe.movimientos):
            comp_str = (
                f"{mov.tipo_comprobante} #{mov.numero_comprobante}"
                if mov.numero_comprobante is not None
                else "-"
            )
            medios_str = ", ".join(
                f"{etiqueta_medio_pago(p.medio_pago)}: {formatear_moneda(p.importe)}"
                for p in mov.medios_pago
            )
            if not medios_str and mov.saldo_a_favor_aplicado > 0:
                medios_str = f"Saldo a favor: {formatear_moneda(mov.saldo_a_favor_aplicado)}"

            valores = [
                formatear_fecha_hora(mov.fecha_hora),
                ETIQUETAS_TIPO_MOVIMIENTO.get(
                    mov.tipo.value, mov.tipo.value
                ),
                comp_str,
                medios_str or "-",
                formatear_moneda(mov.total),
            ]
            for col, texto in enumerate(valores):
                self.tabla_movimientos.setItem(
                    fila, col, QTableWidgetItem(texto)
                )

        self.tabla_totales.setRowCount(len(informe.totales_por_medio_pago))
        for fila, item_tot in enumerate(informe.totales_por_medio_pago):
            self.tabla_totales.setItem(
                fila,
                0,
                QTableWidgetItem(etiqueta_medio_pago(item_tot.medio_pago)),
            )
            self.tabla_totales.setItem(
                fila, 1, QTableWidgetItem(formatear_moneda(item_tot.total))
            )

        nota_parcial = " (INFORME PARCIAL - JORNADA ABIERTA)" if informe.es_parcial else ""
        self.etiqueta_resumen_general.setText(
            f"Total general: {formatear_moneda(informe.total_general)} | "
            f"Notas de credito: {formatear_moneda(informe.total_notas_credito)} | "
            f"Saldo a favor aplicado: {formatear_moneda(informe.total_saldo_a_favor_aplicado)}"
            f"{nota_parcial}"
        )

        if informe.sin_movimientos:
            self._mostrar_aviso(
                "No se registraron movimientos en el periodo seleccionado (Extension 3a)."
            )
        elif informe.es_parcial:
            self._mostrar_aviso(
                f"Informe generado ({len(informe.movimientos)} movimientos). "
                "Nota: el informe es parcial porque incluye una jornada abierta (Extension 3b)."
            )
        else:
            self._mostrar_exito(
                f"Informe generado exitosamente ({len(informe.movimientos)} movimientos)."
            )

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
