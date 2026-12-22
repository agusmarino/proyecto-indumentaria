"""Pantalla del caso de uso 6.10: Anular una venta."""

from collections.abc import Callable
import logging
from uuid import UUID

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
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

from logica.caja import ErrorCaja
from logica.stock import ErrorStock
from logica.usuarios import DatosUsuario, ErrorUsuarios
from logica.ventas import (
    DatosAnulacionVenta,
    DatosComprobanteVenta,
    DatosVenta,
    ErrorEmisionNotaCreditoARCA,
    ErrorVentas,
    TipoComprobanteVenta,
)
from ui.contexto import (
    ETIQUETAS_TIPO_COMPROBANTE,
    ContextoServiciosUI,
    etiqueta_medio_pago,
    formatear_fecha_hora,
    formatear_moneda,
    parsear_entero,
    parsear_uuid,
    solicitar_confirmacion_accion,
)
from ui.estilos import (
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)
from ui.trabajadores import ejecutar_en_segundo_plano

logger = logging.getLogger("indumentaria.ui.anular_venta")


class PantallaAnularVenta(QWidget):
    """Pantalla exclusiva del Administrador para anular una venta (CU 6.10)."""

    venta_anulada = Signal(object)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.venta_seleccionada: DatosVenta | None = None
        self.ultima_anulacion: DatosAnulacionVenta | None = None
        self.confirmador_accion: Callable[[str, str], bool] | None = None
        self.requerir_confirmacion_modal: bool = False
        self.ejecucion_asincrona: bool | None = None
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""

        self._construir_interfaz()

    def _construir_interfaz(self) -> None:
        diseno = QVBoxLayout(self)
        diseno.setSpacing(10)

        titulo = QLabel("Anular una venta")
        estilizar_titulo_pantalla(titulo)
        diseno.addWidget(titulo)

        # Paso 2: Buscar venta
        grupo_busqueda = QGroupBox("1. Buscar venta a anular", self)
        fila_busq = QHBoxLayout(grupo_busqueda)

        self.combo_tipo_comprobante = QComboBox(grupo_busqueda)
        self.combo_tipo_comprobante.addItem("Cualquier comprobante", "")
        for tipo in TipoComprobanteVenta:
            self.combo_tipo_comprobante.addItem(
                ETIQUETAS_TIPO_COMPROBANTE.get(tipo.value, tipo.value),
                tipo.value,
            )

        self.campo_nro_comprobante = QLineEdit(grupo_busqueda)
        self.campo_nro_comprobante.setPlaceholderText("Numero de comprobante")
        self.campo_nro_comprobante.returnPressed.connect(self.buscar_venta)

        self.campo_id_venta = QLineEdit(grupo_busqueda)
        self.campo_id_venta.setPlaceholderText("O ID de venta (UUID)")
        self.campo_id_venta.returnPressed.connect(self.buscar_venta)

        self.boton_buscar = QPushButton("Buscar venta", grupo_busqueda)
        estilizar_boton(self.boton_buscar, "primario")
        self.boton_buscar.clicked.connect(self.buscar_venta)

        fila_busq.addWidget(self.combo_tipo_comprobante)
        fila_busq.addWidget(self.campo_nro_comprobante)
        fila_busq.addWidget(self.campo_id_venta, stretch=1)
        fila_busq.addWidget(self.boton_buscar)
        diseno.addWidget(grupo_busqueda)

        # Paso 3: Detalle de la venta
        grupo_detalle = QGroupBox("2. Detalle de la venta encontrada", self)
        diseno_detalle = QVBoxLayout(grupo_detalle)

        self.etiqueta_cabecera_venta = QLabel(
            "Ninguna venta seleccionada.", grupo_detalle
        )
        self.etiqueta_cabecera_venta.setProperty("rol", "banner_totales")
        diseno_detalle.addWidget(self.etiqueta_cabecera_venta)

        self.tabla_items = QTableWidget(0, 5, grupo_detalle)
        self.tabla_items.setHorizontalHeaderLabels(
            ["Codigo", "Producto", "Talle", "Cantidad", "Subtotal"]
        )
        self.tabla_items.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tabla_items.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        estilizar_tabla(self.tabla_items)
        diseno_detalle.addWidget(self.tabla_items)

        self.etiqueta_pagos_venta = QLabel("Pagos: -", grupo_detalle)
        diseno_detalle.addWidget(self.etiqueta_pagos_venta)
        diseno.addWidget(grupo_detalle, stretch=1)

        # Extension 5a: Contingencia ARCA al emitir Nota de Credito B
        self.grupo_contingencia_nc = QGroupBox(
            "Extension 5a: Falla de ARCA al emitir Nota de Credito B", self
        )
        fila_nc = QHBoxLayout(self.grupo_contingencia_nc)
        self.etiqueta_falla_nc = QLabel("", self.grupo_contingencia_nc)
        self.etiqueta_falla_nc.setWordWrap(True)
        self.boton_reintentar_nc = QPushButton(
            "Reintentar emision de Nota de Credito B",
            self.grupo_contingencia_nc,
        )
        estilizar_boton(self.boton_reintentar_nc, "advertencia")
        self.boton_reintentar_nc.clicked.connect(self._disparar_anulacion)
        fila_nc.addWidget(self.etiqueta_falla_nc, stretch=1)
        fila_nc.addWidget(self.boton_reintentar_nc)
        self.grupo_contingencia_nc.setVisible(False)
        diseno.addWidget(self.grupo_contingencia_nc)

        # Paso 4: Confirmar o cancelar anulacion
        fila_acciones = QHBoxLayout()
        self.boton_confirmar_anulacion = QPushButton(
            "Confirmar anulacion de venta", self
        )
        estilizar_boton(self.boton_confirmar_anulacion, "peligro")
        self.boton_confirmar_anulacion.clicked.connect(
            self._disparar_anulacion
        )
        self.boton_cancelar = QPushButton("Cancelar / Limpiar", self)
        estilizar_boton(self.boton_cancelar, "secundario")
        self.boton_cancelar.clicked.connect(self.limpiar_seleccion)
        self.boton_reimprimir_nc = QPushButton(
            "Reimprimir Nota de Credito B", self
        )
        estilizar_boton(self.boton_reimprimir_nc, "secundario")
        self.boton_reimprimir_nc.clicked.connect(
            self.reimprimir_nota_credito_anulacion
        )
        fila_acciones.addStretch(1)
        fila_acciones.addWidget(self.boton_confirmar_anulacion)
        fila_acciones.addWidget(self.boton_reimprimir_nc)
        fila_acciones.addWidget(self.boton_cancelar)
        diseno.addLayout(fila_acciones)

        self.etiqueta_estado = QLabel("", self)
        self.etiqueta_estado.setWordWrap(True)
        diseno.addWidget(self.etiqueta_estado)

    def actualizar_usuario(self, usuario: DatosUsuario) -> None:
        """Actualiza el usuario activo en la pantalla."""
        self._usuario = usuario

    def buscar_venta(self) -> DatosVenta | None:
        """Paso 2: Busca una venta registrada por comprobante o por ID."""
        self.grupo_contingencia_nc.setVisible(False)
        texto_id = self.campo_id_venta.text().strip()
        texto_nro = self.campo_nro_comprobante.text().strip()
        tipo_filtro = (
            str(self.combo_tipo_comprobante.currentData() or "") or None
        )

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
            logger.warning("Venta no encontrada para anular en UI: %s", exc)
            self._mostrar_error(str(exc))
            return None

        self.venta_seleccionada = venta
        self._mostrar_detalle_venta(venta)
        self._mostrar_exito(
            f"Venta localizada (Estado: {venta.estado}). Verifique el detalle antes de confirmar."
        )
        return venta

    def _preparar_anulacion(self) -> UUID | None:
        if self.venta_seleccionada is None:
            self._mostrar_error("Busque y seleccione una venta antes de anular.")
            return None

        comp = self.venta_seleccionada.comprobante
        aviso_fiscal = (
            "\nSe emitirá una Nota de Crédito B irreversible ante ARCA."
            if str(comp.tipo_comprobante) == TipoComprobanteVenta.FACTURA_B.value
            else ""
        )
        confirmado = solicitar_confirmacion_accion(
            self,
            "Confirmar anulación de venta",
            f"¿Está seguro de que desea anular la venta Comprobante #{comp.numero_comprobante} "
            f"por {formatear_moneda(self.venta_seleccionada.total)}?"
            f"{aviso_fiscal}",
            confirmador=self.confirmador_accion,
            exigir_dialogo_modal=self.requerir_confirmacion_modal,
        )
        if not confirmado:
            self._mostrar_exito("Anulación cancelada por el usuario.")
            return None

        self.grupo_contingencia_nc.setVisible(False)
        return self.venta_seleccionada.id

    def _procesar_exito_anulacion(
        self, resultado: DatosAnulacionVenta
    ) -> DatosAnulacionVenta:
        self.ultima_anulacion = resultado
        self.venta_seleccionada = resultado.venta
        self._mostrar_detalle_venta(resultado.venta)

        detalle_nc = (
            f" | Nota de Credito B #{resultado.nota_credito.numero_comprobante} (CAE: {resultado.nota_credito.cae})"
            if resultado.nota_credito is not None
            else ""
        )
        mensaje_base = (
            f"Venta anulada exitosamente (ID: {resultado.venta.id}{detalle_nc}). "
            "Stock repuesto e importe reflejado como negativo en la jornada actual."
        )
        if resultado.advertencia_impresion:
            self._mostrar_advertencia(
                f"{mensaje_base} ⚠️ ATENCIÓN — {resultado.advertencia_impresion}"
            )
        else:
            self._mostrar_exito(mensaje_base)
        self.venta_anulada.emit(resultado)
        return resultado

    def _procesar_error_anulacion(self, exc: Exception) -> None:
        if isinstance(exc, ErrorEmisionNotaCreditoARCA):
            logger.warning(
                "Falla de ARCA al emitir NC en anulacion UI: %s", exc
            )
            self.etiqueta_falla_nc.setText(str(exc))
            self.grupo_contingencia_nc.setVisible(True)
            self._mostrar_error(str(exc))
        elif isinstance(exc, (ErrorVentas, ErrorCaja, ErrorStock, ErrorUsuarios)):
            logger.warning("Rechazo de anulacion de venta en UI: %s", exc)
            self._mostrar_error(str(exc))
        else:
            logger.exception("Error inesperado al anular venta en UI: %s", exc)
            self._mostrar_error(f"Error al anular la venta: {exc}")

    def _disparar_anulacion(self) -> None:
        venta_id = self._preparar_anulacion()
        if venta_id is None:
            return
        actor_id = self._usuario.id
        ejecucion_sincrona = (
            None
            if self.ejecucion_asincrona is None
            else not self.ejecucion_asincrona
        )
        ejecutar_en_segundo_plano(
            lambda: self._contexto.gestion_ventas.anular_venta(
                venta_id,
                actor_id=actor_id,
            ),
            al_exito=lambda r: self._procesar_exito_anulacion(r),
            al_error=self._procesar_error_anulacion,
            controles_a_deshabilitar=(
                self.boton_confirmar_anulacion,
                self.boton_reintentar_nc,
                self.boton_cancelar,
            ),
            mensaje_progreso="Anulando venta y comunicando con ARCA...",
            etiqueta_estado=self.etiqueta_estado,
            ejecucion_sincrona=ejecucion_sincrona,
        )

    def confirmar_anulacion(self) -> DatosAnulacionVenta | None:
        """Pasos 4 a 6: Confirma la anulacion de la venta seleccionada."""
        venta_id = self._preparar_anulacion()
        if venta_id is None:
            return None

        try:
            resultado = self._contexto.gestion_ventas.anular_venta(
                venta_id,
                actor_id=self._usuario.id,
            )
        except Exception as exc:  # noqa: BLE001
            self._procesar_error_anulacion(exc)
            return None

        return self._procesar_exito_anulacion(resultado)

    def limpiar_seleccion(self) -> None:
        """Extension *a: Descarta la operacion sin anular la venta."""
        self.venta_seleccionada = None
        self.grupo_contingencia_nc.setVisible(False)
        self.campo_nro_comprobante.clear()
        self.campo_id_venta.clear()
        self.tabla_items.setRowCount(0)
        self.etiqueta_cabecera_venta.setText("Ninguna venta seleccionada.")
        self.etiqueta_pagos_venta.setText("Pagos: -")
        self._mostrar_exito("Operacion cancelada. No se modifico ninguna venta.")

    def reimprimir_nota_credito_anulacion(
        self,
    ) -> DatosComprobanteVenta | None:
        """Reimprime la Nota de Credito B emitida en la ultima anulacion."""
        if (
            self.ultima_anulacion is None
            or self.ultima_anulacion.nota_credito is None
        ):
            self._mostrar_error(
                "No hay ninguna Nota de Credito B de anulacion reciente para reimprimir."
            )
            return None
        try:
            comp = self._contexto.gestion_ventas.reimprimir_comprobante(
                self.ultima_anulacion.venta.id,
                actor_id=self._usuario.id,
                tipo_comprobante="nota_credito_b",
            )
        except (ErrorVentas, ErrorUsuarios) as exc:
            logger.warning(
                "Fallo al reimprimir Nota de Credito B en UI: %s", exc
            )
            self._mostrar_error(str(exc))
            return None

        self._mostrar_exito(
            f"Nota de Credito B #{comp.numero_comprobante} reimpresa exitosamente."
        )
        return comp

    def _mostrar_detalle_venta(self, venta: DatosVenta) -> None:
        comp = venta.comprobante
        self.etiqueta_cabecera_venta.setText(
            f"Venta ID: {venta.id} | Fecha: {formatear_fecha_hora(venta.fecha_hora)} | "
            f"Estado: {venta.estado.upper()} | "
            f"Comprobante: {ETIQUETAS_TIPO_COMPROBANTE.get(str(comp.tipo_comprobante), str(comp.tipo_comprobante))} "
            f"#{comp.numero_comprobante} | Total: {formatear_moneda(venta.total)}"
        )

        self.tabla_items.setRowCount(len(venta.items))
        for fila, item in enumerate(venta.items):
            valores = [
                item.codigo_producto,
                item.nombre,
                item.talle,
                str(item.cantidad),
                formatear_moneda(item.subtotal),
            ]
            for col, texto in enumerate(valores):
                self.tabla_items.setItem(fila, col, QTableWidgetItem(texto))

        pagos_str = ", ".join(
            f"{etiqueta_medio_pago(p.medio_pago)}: {formatear_moneda(p.importe)}"
            for p in venta.pagos
        )
        self.etiqueta_pagos_venta.setText(f"Pagos registrados: {pagos_str}")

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
