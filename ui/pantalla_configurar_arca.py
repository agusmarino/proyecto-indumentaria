"""Pantalla de configuracion del sistema: Datos del negocio para tickets e integracion con ARCA."""

from decimal import Decimal, InvalidOperation
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from configuracion import (
    ENTORNO_ARCA_HOMOLOGACION,
    ENTORNO_ARCA_PRODUCCION,
    ModoImpresion,
    cargar_configuracion,
    copiar_certificado_a_directorio_datos,
    guardar_valores_env,
    obtener_directorio_datos_aplicacion,
)
from logica import (
    DatosNegocioConfiguracion,
    aplicar_datos_negocio_en_configuracion,
    crear_respaldo_base_datos,
    guardar_datos_negocio,
    obtener_datos_negocio,
)
from logica.usuarios import DatosUsuario, Permiso
from ui.contexto import ContextoServiciosUI
from ui.estilos import (
    configurar_formulario,
    estilizar_boton,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)
from ui.trabajadores import ejecutar_en_segundo_plano

logger = logging.getLogger("indumentaria.ui.configurar_arca")


class PantallaConfigurarARCA(QWidget):
    """Pantalla exclusiva del Administrador para configurar datos del negocio para tickets y credenciales ARCA."""

    configuracion_guardada = Signal(object)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario
        self.ultimo_error: str = ""
        self.ultimo_mensaje: str = ""
        self.ultimo_resultado_prueba: tuple[bool, str] | None = None
        self.ejecucion_asincrona: bool | None = None

        self._construir_interfaz()
        self.cargar_datos_actuales()

    def actualizar_usuario(self, nuevo_usuario: DatosUsuario) -> None:
        """Actualiza el usuario autenticado actualmente."""
        self._usuario = nuevo_usuario

    def _construir_interfaz(self) -> None:
        diseno_principal = QVBoxLayout(self)
        diseno_principal.setContentsMargins(14, 12, 14, 12)
        diseno_principal.setSpacing(10)

        # Encabezado principal
        fila_cabecera = QHBoxLayout()
        titulo = QLabel("Configuración del Sistema")
        estilizar_titulo_pantalla(titulo)
        fila_cabecera.addWidget(titulo)
        fila_cabecera.addStretch(1)

        self.boton_restaurar = QPushButton("🔄 Restaurar todos los valores", self)
        estilizar_boton(self.boton_restaurar, "secundario")
        self.boton_restaurar.clicked.connect(self.cargar_datos_actuales)
        fila_cabecera.addWidget(self.boton_restaurar)
        diseno_principal.addLayout(fila_cabecera)

        subtitulo = QLabel(
            "Administre los datos del negocio que se imprimen en los tickets de venta y las credenciales fiscales de ARCA.",
            self,
        )
        subtitulo.setWordWrap(True)
        subtitulo.setStyleSheet("color: #475569; font-size: 13px; margin-bottom: 6px;")
        diseno_principal.addWidget(subtitulo)

        # Contenedor de pestanas para organizar el menu de configuracion
        self.pestanas = QTabWidget(self)
        self.pestanas.setObjectName("pestanas_configuracion")

        # Pestaña 1: Datos del Negocio e Impresión de Tickets
        self.pestana_negocio = self._crear_pestana_negocio()
        self.pestanas.addTab(self.pestana_negocio, "🧾  Datos del Negocio (Tickets)")

        # Pestaña 2: Facturación Electrónica ARCA
        self.pestana_arca = self._crear_pestana_arca()
        self.pestanas.addTab(self.pestana_arca, "🏛️  Facturación Electrónica ARCA")

        diseno_principal.addWidget(self.pestanas, stretch=1)

    def _crear_pestana_negocio(self) -> QWidget:
        """Construye la vista para editar los datos del negocio y la ticketera termica."""
        contenedor = QWidget()
        diseno = QHBoxLayout(contenedor)
        diseno.setContentsMargins(8, 10, 8, 8)
        diseno.setSpacing(14)

        # Panel izquierdo con scroll para adaptarse a pantallas compactas
        area_scroll_negocio = QScrollArea(contenedor)
        area_scroll_negocio.setWidgetResizable(True)
        area_scroll_negocio.setFrameShape(QFrame.Shape.NoFrame)

        panel_izquierdo = QWidget()
        diseno_form = QVBoxLayout(panel_izquierdo)
        diseno_form.setContentsMargins(0, 0, 8, 0)
        diseno_form.setSpacing(10)

        # Grupo 1: Datos comerciales
        grupo_datos = QGroupBox(
            "1. Datos Comerciales para Tickets y Facturas (Base de Datos)",
            panel_izquierdo,
        )
        layout_form = QFormLayout(grupo_datos)
        layout_form.setContentsMargins(14, 14, 14, 14)
        configurar_formulario(layout_form)

        self.campo_nombre_fantasia = QLineEdit(grupo_datos)
        self.campo_nombre_fantasia.setPlaceholderText("Ej: TIENDA DE INDUMENTARIA")
        self.campo_nombre_fantasia.textChanged.connect(self.actualizar_vista_previa_ticket)
        layout_form.addRow("Nombre de Fantasía / Marca:", self.campo_nombre_fantasia)

        self.campo_razon_social = QLineEdit(grupo_datos)
        self.campo_razon_social.setPlaceholderText("Ej: Tienda de Indumentaria S.R.L.")
        self.campo_razon_social.textChanged.connect(self.actualizar_vista_previa_ticket)
        layout_form.addRow("Razón Social:", self.campo_razon_social)

        self.campo_cuit_comercio = QLineEdit(grupo_datos)
        self.campo_cuit_comercio.setPlaceholderText("Ej: 30-00000000-0 o 20-30405060-9")
        self.campo_cuit_comercio.textChanged.connect(self.actualizar_vista_previa_ticket)
        layout_form.addRow("CUIT Comercial:", self.campo_cuit_comercio)

        self.campo_ingresos_brutos = QLineEdit(grupo_datos)
        self.campo_ingresos_brutos.setPlaceholderText("Ej: 30-71234567-9 o No Contribuyente")
        self.campo_ingresos_brutos.textChanged.connect(self.actualizar_vista_previa_ticket)
        layout_form.addRow("Ingresos Brutos (IIBB):", self.campo_ingresos_brutos)

        self.campo_inicio_actividades = QLineEdit(grupo_datos)
        self.campo_inicio_actividades.setPlaceholderText("Ej: 01/03/2020")
        self.campo_inicio_actividades.textChanged.connect(self.actualizar_vista_previa_ticket)
        layout_form.addRow("Inicio de Actividades:", self.campo_inicio_actividades)

        self.campo_domicilio = QLineEdit(grupo_datos)
        self.campo_domicilio.setPlaceholderText("Ej: Av. Santa Fe 1234, Local 5")
        self.campo_domicilio.textChanged.connect(self.actualizar_vista_previa_ticket)
        layout_form.addRow("Domicilio del Local:", self.campo_domicilio)

        self.combo_condicion_iva = QComboBox(grupo_datos)
        self.combo_condicion_iva.addItems([
            "IVA Responsable Inscripto",
            "Responsable Monotributo",
            "IVA Exento",
        ])
        self.combo_condicion_iva.currentTextChanged.connect(self.actualizar_vista_previa_ticket)
        self.combo_condicion_iva.currentTextChanged.connect(self._actualizar_aviso_condicion_iva)
        layout_form.addRow("Condición frente al IVA:", self.combo_condicion_iva)

        self.etiqueta_aviso_condicion_iva = QLabel(
            "⚠️ Aviso fiscal: la facturación electrónica integrada con ARCA emite únicamente "
            "Factura B y Nota de Crédito B (IVA 21% - Responsable Inscripto). "
            "Para Monotributo o Exento utilice únicamente Tickets No Fiscales.",
            grupo_datos,
        )
        self.etiqueta_aviso_condicion_iva.setWordWrap(True)
        self.etiqueta_aviso_condicion_iva.setStyleSheet(
            "background-color: #FFFBEB; color: #92400E; border: 1px solid #FCD34D; "
            "border-radius: 6px; padding: 6px 8px; font-size: 11px;"
        )
        self.etiqueta_aviso_condicion_iva.setVisible(False)
        layout_form.addRow("", self.etiqueta_aviso_condicion_iva)

        self.campo_leyenda_pie = QLineEdit(grupo_datos)
        self.campo_leyenda_pie.setPlaceholderText(
            "Ej: Gracias por su compra - Cambios dentro de los 30 días con etiqueta"
        )
        self.campo_leyenda_pie.textChanged.connect(self.actualizar_vista_previa_ticket)
        layout_form.addRow("Leyenda al pie del ticket:", self.campo_leyenda_pie)

        self.spin_ancho_columnas = QSpinBox(grupo_datos)
        self.spin_ancho_columnas.setRange(24, 80)
        self.spin_ancho_columnas.setValue(48)
        self.spin_ancho_columnas.setSuffix(" columnas (Rollo 80mm)")
        self.spin_ancho_columnas.valueChanged.connect(self.actualizar_vista_previa_ticket)
        layout_form.addRow("Ancho de Impresión:", self.spin_ancho_columnas)

        diseno_form.addWidget(grupo_datos)

        # Grupo 2: Ticketera Térmica (Windows RAW, USB o Red)
        grupo_impresora = QGroupBox("2. Conexión de Impresora Térmica (ESC/POS)", panel_izquierdo)
        self.layout_impresora = QFormLayout(grupo_impresora)
        self.layout_impresora.setContentsMargins(14, 14, 14, 14)
        configurar_formulario(self.layout_impresora)

        self.combo_modo_impresion = QComboBox(grupo_impresora)
        self.combo_modo_impresion.addItem(
            "Simulación en memoria (Sin ticketera física)",
            ModoImpresion.SIMULACION.value,
        )
        self.combo_modo_impresion.addItem(
            "Impresora Térmica USB directa (libusb / Zadig)",
            ModoImpresion.USB.value,
        )
        self.combo_modo_impresion.addItem(
            "Impresora Térmica de Red / Ethernet / Wi-Fi (ESC/POS)",
            ModoImpresion.RED.value,
        )
        self.combo_modo_impresion.addItem(
            "Impresora de Windows (Recomendado - Spooler RAW, sin Zadig)",
            ModoImpresion.WINDOWS.value,
        )
        self.combo_modo_impresion.currentIndexChanged.connect(self._al_cambiar_modo_impresion)
        self.layout_impresora.addRow("Modo de Impresión:", self.combo_modo_impresion)

        self.contenedor_impresora_windows = QWidget(grupo_impresora)
        fila_impresora_win = QHBoxLayout(self.contenedor_impresora_windows)
        fila_impresora_win.setContentsMargins(0, 0, 0, 0)
        fila_impresora_win.setSpacing(6)
        self.combo_impresora_windows = QComboBox(self.contenedor_impresora_windows)
        self.combo_impresora_windows.setEditable(True)
        editor_win = self.combo_impresora_windows.lineEdit()
        if editor_win is not None:
            editor_win.setPlaceholderText(
                "Nombre de impresora en Windows (vacío = predeterminada)"
            )
        self.boton_refrescar_impresoras_windows = QPushButton(
            "↻ Detectar", self.contenedor_impresora_windows
        )
        estilizar_boton(self.boton_refrescar_impresoras_windows, "secundario")
        self.boton_refrescar_impresoras_windows.clicked.connect(
            self._recargar_impresoras_windows
        )
        fila_impresora_win.addWidget(self.combo_impresora_windows, stretch=1)
        fila_impresora_win.addWidget(self.boton_refrescar_impresoras_windows)
        self.layout_impresora.addRow(
            "Impresora de Windows:", self.contenedor_impresora_windows
        )
        self._recargar_impresoras_windows()

        self.campo_usb_vendor = QLineEdit(grupo_impresora)
        self.campo_usb_vendor.setPlaceholderText("Ej: 0x04b8 (Epson) o 1208")
        self.layout_impresora.addRow("ID Vendor (Fabricante):", self.campo_usb_vendor)

        self.campo_usb_product = QLineEdit(grupo_impresora)
        self.campo_usb_product.setPlaceholderText("Ej: 0x0e15 o 3605")
        self.layout_impresora.addRow("ID Product (Modelo):", self.campo_usb_product)

        self.campo_usb_in_ep = QLineEdit(grupo_impresora)
        self.campo_usb_in_ep.setPlaceholderText("0x82 (por defecto)")
        self.campo_usb_in_ep.setText("0x82")
        self.layout_impresora.addRow("Endpoint IN (Lectura):", self.campo_usb_in_ep)

        self.campo_usb_out_ep = QLineEdit(grupo_impresora)
        self.campo_usb_out_ep.setPlaceholderText("0x01 (por defecto)")
        self.campo_usb_out_ep.setText("0x01")
        self.layout_impresora.addRow("Endpoint OUT (Escritura):", self.campo_usb_out_ep)

        self.campo_red_host = QLineEdit(grupo_impresora)
        self.campo_red_host.setPlaceholderText("Ej: 192.168.1.100 o ticketera.local")
        self.layout_impresora.addRow("IP o Host de Impresora:", self.campo_red_host)

        self.spin_red_puerto = QSpinBox(grupo_impresora)
        self.spin_red_puerto.setRange(1, 65535)
        self.spin_red_puerto.setValue(9100)
        self.layout_impresora.addRow("Puerto TCP (ESC/POS):", self.spin_red_puerto)

        fila_prueba_impresora = QHBoxLayout()
        fila_prueba_impresora.setSpacing(8)
        self.boton_probar_ticketera = QPushButton("🧪 Probar conexión", grupo_impresora)
        estilizar_boton(self.boton_probar_ticketera, "secundario")
        self.boton_probar_ticketera.clicked.connect(self._disparar_prueba_ticketera)
        self.boton_imprimir_ticket_prueba = QPushButton(
            "🖨️ Imprimir ticket de prueba", grupo_impresora
        )
        estilizar_boton(self.boton_imprimir_ticket_prueba, "primario")
        self.boton_imprimir_ticket_prueba.clicked.connect(
            self._disparar_impresion_ticket_prueba
        )
        fila_prueba_impresora.addWidget(self.boton_probar_ticketera)
        fila_prueba_impresora.addWidget(self.boton_imprimir_ticket_prueba)
        fila_prueba_impresora.addStretch(1)
        self.layout_impresora.addRow("", fila_prueba_impresora)

        diseno_form.addWidget(grupo_impresora)

        # Grupo 3: Respaldo de Base de Datos Local
        grupo_respaldo = QGroupBox("3. Respaldo de Base de Datos Local", panel_izquierdo)
        layout_respaldo = QVBoxLayout(grupo_respaldo)
        layout_respaldo.setContentsMargins(14, 14, 14, 14)
        layout_respaldo.setSpacing(8)

        lbl_ruta_backups = QLabel(
            f"Carpeta de respaldos: {obtener_directorio_datos_aplicacion() / 'backups'} "
            "(se conservan los últimos 14 archivos .dump).",
            grupo_respaldo,
        )
        lbl_ruta_backups.setWordWrap(True)
        lbl_ruta_backups.setStyleSheet("color: #64748B; font-size: 11px;")
        layout_respaldo.addWidget(lbl_ruta_backups)

        fila_respaldo = QHBoxLayout()
        self.boton_respaldar_bd = QPushButton(
            "🗄️ Crear respaldo de BD ahora", grupo_respaldo
        )
        estilizar_boton(self.boton_respaldar_bd, "secundario")
        self.boton_respaldar_bd.clicked.connect(self._disparar_respaldo_bd)
        fila_respaldo.addWidget(self.boton_respaldar_bd)
        fila_respaldo.addStretch(1)
        layout_respaldo.addLayout(fila_respaldo)

        diseno_form.addWidget(grupo_respaldo)

        fila_botones = QHBoxLayout()
        self.boton_guardar_negocio = QPushButton("💾 Guardar datos y ticketera", panel_izquierdo)
        estilizar_boton(self.boton_guardar_negocio, "exito")
        self.boton_guardar_negocio.clicked.connect(self.ejecutar_guardado_datos_negocio)

        self.boton_restaurar_negocio = QPushButton("🔄 Descartar cambios", panel_izquierdo)
        estilizar_boton(self.boton_restaurar_negocio, "secundario")
        self.boton_restaurar_negocio.clicked.connect(self.cargar_datos_actuales)

        fila_botones.addWidget(self.boton_guardar_negocio)
        fila_botones.addWidget(self.boton_restaurar_negocio)
        fila_botones.addStretch(1)
        diseno_form.addLayout(fila_botones)

        self.etiqueta_estado_negocio = QLabel("", panel_izquierdo)
        self.etiqueta_estado_negocio.setWordWrap(True)
        self.etiqueta_estado_negocio.setVisible(False)
        diseno_form.addWidget(self.etiqueta_estado_negocio)

        diseno_form.addStretch(1)
        area_scroll_negocio.setWidget(panel_izquierdo)
        diseno.addWidget(area_scroll_negocio, stretch=3)

        # Panel derecho: Vista previa en vivo del ticket térmico
        panel_derecho = QGroupBox("Vista Previa del Ticket (Rollo Térmico)", contenedor)
        layout_preview = QVBoxLayout(panel_derecho)
        layout_preview.setContentsMargins(12, 12, 12, 12)
        layout_preview.setSpacing(8)

        lbl_ayuda = QLabel(
            "Simulación en tiempo real del comprobante impreso según los datos ingresados a la izquierda:",
            panel_derecho,
        )
        lbl_ayuda.setStyleSheet("color: #64748B; font-size: 11px;")
        lbl_ayuda.setWordWrap(True)
        layout_preview.addWidget(lbl_ayuda)

        self.vista_previa_ticket = QTextEdit(panel_derecho)
        self.vista_previa_ticket.setReadOnly(True)
        self.vista_previa_ticket.setFont(QFont("Courier New", 10))
        self.vista_previa_ticket.setStyleSheet(
            "background-color: #FAFAF9; color: #1C1917; border: 1.5px solid #E2E8F0; "
            "border-radius: 8px; padding: 10px; line-height: 1.2;"
        )
        layout_preview.addWidget(self.vista_previa_ticket, stretch=1)

        diseno.addWidget(panel_derecho, stretch=2)
        return contenedor

    def _modo_impresion_actual(self) -> str:
        """Devuelve el identificador del modo de impresion seleccionado en el combo."""
        return str(
            self.combo_modo_impresion.currentData() or ModoImpresion.SIMULACION.value
        )

    def _recargar_impresoras_windows(self) -> None:
        """Actualiza el desplegable con las impresoras instaladas en Windows preservando la seleccion."""
        actual = self.combo_impresora_windows.currentText().strip()
        listar = getattr(
            self._contexto.gestion_ventas, "listar_impresoras_windows", None
        )
        nombres: list[str] = []
        if callable(listar):
            try:
                nombres = list(listar())
            except Exception:
                logger.debug(
                    "No se pudieron listar las impresoras de Windows.", exc_info=True
                )

        self.combo_impresora_windows.blockSignals(True)
        self.combo_impresora_windows.clear()
        for nombre in nombres:
            self.combo_impresora_windows.addItem(nombre)
        if actual:
            idx = self.combo_impresora_windows.findText(actual)
            if idx >= 0:
                self.combo_impresora_windows.setCurrentIndex(idx)
            else:
                self.combo_impresora_windows.setEditText(actual)
        else:
            self.combo_impresora_windows.setEditText("")
        self.combo_impresora_windows.blockSignals(False)

    def _al_cambiar_modo_impresion(self, index: int) -> None:
        """Muestra y habilita los campos de configuracion de ticketera Windows, USB o red segun el modo."""
        modo = str(
            self.combo_modo_impresion.itemData(index)
            or ModoImpresion.SIMULACION.value
        )
        es_windows = modo == ModoImpresion.WINDOWS.value
        es_usb = modo == ModoImpresion.USB.value
        es_red = modo == ModoImpresion.RED.value

        self.combo_impresora_windows.setEnabled(es_windows)
        self.boton_refrescar_impresoras_windows.setEnabled(es_windows)
        self.layout_impresora.setRowVisible(
            self.contenedor_impresora_windows, es_windows
        )

        for campo_usb in (
            self.campo_usb_vendor,
            self.campo_usb_product,
            self.campo_usb_in_ep,
            self.campo_usb_out_ep,
        ):
            campo_usb.setEnabled(es_usb)
            self.layout_impresora.setRowVisible(campo_usb, es_usb)

        for campo_red in (
            self.campo_red_host,
            self.spin_red_puerto,
        ):
            campo_red.setEnabled(es_red)
            self.layout_impresora.setRowVisible(campo_red, es_red)

        habilitar_pruebas = es_windows or es_usb or es_red
        self.boton_probar_ticketera.setEnabled(habilitar_pruebas)
        self.boton_imprimir_ticket_prueba.setEnabled(habilitar_pruebas)

    def _preparar_parametros_usb(self) -> tuple[int, int, int, int] | None:
        vendor_raw = self.campo_usb_vendor.text().strip()
        product_raw = self.campo_usb_product.text().strip()
        if not vendor_raw or not product_raw:
            msg = "Debe indicar el ID Vendor y el ID Product para probar la ticketera USB."
            mostrar_mensaje_estado(self.etiqueta_estado_negocio, msg, es_error=True)
            self.etiqueta_estado_negocio.setVisible(True)
            return None

        try:
            id_vendor = int(vendor_raw, 0)
            id_product = int(product_raw, 0)
        except ValueError:
            msg = f"ID Vendor '{vendor_raw}' o ID Product '{product_raw}' inválido. Use formato hexadecimal (0x04b8) o decimal."
            mostrar_mensaje_estado(self.etiqueta_estado_negocio, msg, es_error=True)
            self.etiqueta_estado_negocio.setVisible(True)
            return None

        in_ep_raw = self.campo_usb_in_ep.text().strip() or "0x82"
        out_ep_raw = self.campo_usb_out_ep.text().strip() or "0x01"
        try:
            in_ep = int(in_ep_raw, 0)
            out_ep = int(out_ep_raw, 0)
        except ValueError:
            in_ep = 0x82
            out_ep = 0x01
        return id_vendor, id_product, in_ep, out_ep

    def _preparar_parametros_red(self) -> tuple[str, int] | None:
        host = self.campo_red_host.text().strip()
        if not host:
            msg = "Debe indicar la dirección IP o host para probar la ticketera de red."
            mostrar_mensaje_estado(self.etiqueta_estado_negocio, msg, es_error=True)
            self.etiqueta_estado_negocio.setVisible(True)
            return None
        return host, self.spin_red_puerto.value()

    def _construir_prueba_ticketera(
        self,
    ) -> tuple[str, object] | None:
        """Valida parametros segun el modo y devuelve (mensaje_progreso, callable_prueba)."""
        modo = self._modo_impresion_actual()
        if modo == ModoImpresion.WINDOWS.value:
            nombre_win = self.combo_impresora_windows.currentText().strip() or None
            return (
                "Probando impresora de Windows...",
                lambda: self._contexto.gestion_ventas.probar_impresora_windows(
                    nombre_impresora=nombre_win
                ),
            )
        if modo == ModoImpresion.USB.value:
            params_usb = self._preparar_parametros_usb()
            if params_usb is None:
                return None
            id_vendor, id_product, in_ep, out_ep = params_usb
            return (
                "Probando conexión USB con la ticketera...",
                lambda: self._contexto.gestion_ventas.probar_impresora_usb(
                    id_vendor=id_vendor,
                    id_product=id_product,
                    in_ep=in_ep,
                    out_ep=out_ep,
                ),
            )
        if modo == ModoImpresion.RED.value:
            params_red = self._preparar_parametros_red()
            if params_red is None:
                return None
            host, puerto = params_red
            timeout = (
                self._contexto.configuracion.impresora_red_timeout
                if self._contexto.configuracion is not None
                else 5.0
            )
            return (
                f"Probando conexión de red con la ticketera ({host}:{puerto})...",
                lambda: self._contexto.gestion_ventas.probar_impresora_red(
                    host=host,
                    port=puerto,
                    timeout=timeout,
                ),
            )

        msg = "Seleccione modo Windows, USB o Red para probar la conexión con la ticketera."
        mostrar_mensaje_estado(self.etiqueta_estado_negocio, msg, es_error=True)
        self.etiqueta_estado_negocio.setVisible(True)
        return None

    def _aplicar_resultado_prueba_ticketera(
        self, exito: bool, mensaje: str
    ) -> tuple[bool, str]:
        mostrar_mensaje_estado(
            self.etiqueta_estado_negocio, mensaje, es_error=not exito
        )
        self.etiqueta_estado_negocio.setVisible(True)
        return exito, mensaje

    def _disparar_prueba_ticketera(self) -> None:
        preparado = self._construir_prueba_ticketera()
        if preparado is None:
            return
        mensaje_progreso, tarea_prueba = preparado
        ejecucion_sincrona = (
            None
            if self.ejecucion_asincrona is None
            else not self.ejecucion_asincrona
        )
        ejecutar_en_segundo_plano(
            tarea_prueba,  # type: ignore[arg-type]
            al_exito=lambda res: self._aplicar_resultado_prueba_ticketera(
                res[0], res[1]
            ),
            al_error=lambda exc: self._aplicar_resultado_prueba_ticketera(
                False, f"Fallo al conectar con la impresora: {exc}"
            ),
            controles_a_deshabilitar=(
                self.boton_probar_ticketera,
                self.boton_imprimir_ticket_prueba,
            ),
            mensaje_progreso=mensaje_progreso,
            etiqueta_estado=self.etiqueta_estado_negocio,
            ejecucion_sincrona=ejecucion_sincrona,
        )

    def ejecutar_prueba_ticketera(self) -> tuple[bool, str]:
        """Prueba la conexión Windows, USB o de red con la ticketera térmica especificada."""
        preparado = self._construir_prueba_ticketera()
        if preparado is None:
            return False, self.etiqueta_estado_negocio.text()
        _, tarea_prueba = preparado
        exito, mensaje = tarea_prueba()  # type: ignore[operator]
        return self._aplicar_resultado_prueba_ticketera(exito, mensaje)

    def _construir_impresion_ticket_prueba(
        self,
    ) -> tuple[str, object] | None:
        """Valida parametros e arma la tarea para imprimir un ticket de prueba fisico."""
        modo = self._modo_impresion_actual()
        windows_nombre: str | None = None
        id_vendor: int | None = None
        id_product: int | None = None
        in_ep = 0x82
        out_ep = 0x01
        red_host: str | None = None
        red_puerto = 9100
        red_timeout = (
            self._contexto.configuracion.impresora_red_timeout
            if self._contexto.configuracion is not None
            else 5.0
        )

        if modo == ModoImpresion.WINDOWS.value:
            windows_nombre = self.combo_impresora_windows.currentText().strip() or None
            mensaje_prog = "Imprimiendo ticket de prueba en impresora de Windows..."
        elif modo == ModoImpresion.USB.value:
            params_usb = self._preparar_parametros_usb()
            if params_usb is None:
                return None
            id_vendor, id_product, in_ep, out_ep = params_usb
            mensaje_prog = "Imprimiendo ticket de prueba por USB..."
        elif modo == ModoImpresion.RED.value:
            params_red = self._preparar_parametros_red()
            if params_red is None:
                return None
            red_host, red_puerto = params_red
            mensaje_prog = f"Imprimiendo ticket de prueba en {red_host}:{red_puerto}..."
        else:
            msg = "Seleccione modo Windows, USB o Red para imprimir un ticket de prueba."
            mostrar_mensaje_estado(self.etiqueta_estado_negocio, msg, es_error=True)
            self.etiqueta_estado_negocio.setVisible(True)
            return None

        datos_comercio = self._recopilar_valores_comercio()
        ancho_columnas = self.spin_ancho_columnas.value()

        return (
            mensaje_prog,
            lambda: self._contexto.gestion_ventas.imprimir_ticket_prueba(
                modo=modo,
                nombre_comercio=datos_comercio["COMERCIO_NOMBRE"],
                razon_social=datos_comercio["COMERCIO_RAZON_SOCIAL"],
                cuit=datos_comercio["COMERCIO_CUIT"],
                domicilio=datos_comercio["COMERCIO_DOMICILIO"],
                condicion_iva=datos_comercio["COMERCIO_CONDICION_IVA"],
                leyenda_pie=datos_comercio["COMERCIO_LEYENDA_PIE"],
                ancho_columnas=ancho_columnas,
                ingresos_brutos=datos_comercio["COMERCIO_INGRESOS_BRUTOS"],
                inicio_actividades=datos_comercio["COMERCIO_INICIO_ACTIVIDADES"],
                windows_nombre=windows_nombre,
                id_vendor=id_vendor,
                id_product=id_product,
                in_ep=in_ep,
                out_ep=out_ep,
                red_host=red_host,
                red_puerto=red_puerto,
                red_timeout=red_timeout,
            ),
        )

    def _disparar_impresion_ticket_prueba(self) -> None:
        preparado = self._construir_impresion_ticket_prueba()
        if preparado is None:
            return
        mensaje_progreso, tarea = preparado
        ejecucion_sincrona = (
            None
            if self.ejecucion_asincrona is None
            else not self.ejecucion_asincrona
        )
        ejecutar_en_segundo_plano(
            tarea,  # type: ignore[arg-type]
            al_exito=lambda res: self._aplicar_resultado_prueba_ticketera(
                res[0], res[1]
            ),
            al_error=lambda exc: self._aplicar_resultado_prueba_ticketera(
                False, f"Fallo al imprimir el ticket de prueba: {exc}"
            ),
            controles_a_deshabilitar=(
                self.boton_probar_ticketera,
                self.boton_imprimir_ticket_prueba,
            ),
            mensaje_progreso=mensaje_progreso,
            etiqueta_estado=self.etiqueta_estado_negocio,
            ejecucion_sincrona=ejecucion_sincrona,
        )

    def ejecutar_impresion_ticket_prueba(self) -> tuple[bool, str]:
        """Imprime el ticket de prueba en la impresora seleccionada de forma sincrona."""
        preparado = self._construir_impresion_ticket_prueba()
        if preparado is None:
            return False, self.etiqueta_estado_negocio.text()
        _, tarea = preparado
        exito, mensaje = tarea()  # type: ignore[operator]
        return self._aplicar_resultado_prueba_ticketera(exito, mensaje)

    def _aplicar_resultado_respaldo_bd(
        self, exito: bool, mensaje: str
    ) -> tuple[bool, str]:
        if exito:
            self.ultimo_error = ""
            self.ultimo_mensaje = mensaje
        else:
            self.ultimo_error = mensaje
            self.ultimo_mensaje = ""
        mostrar_mensaje_estado(
            self.etiqueta_estado_negocio, mensaje, es_error=not exito
        )
        self.etiqueta_estado_negocio.setVisible(True)
        return exito, mensaje

    def _ejecutar_tarea_respaldo_bd(self) -> tuple[bool, str]:
        self._contexto.gestion_usuarios.exigir_permiso(
            self._usuario.id, Permiso.CONFIGURAR_ARCA
        )
        cfg = self._contexto.configuracion
        if cfg is None:
            cfg = cargar_configuracion(self._contexto.ruta_env)
        if not cfg.url_bd_local:
            return False, "No hay una URL de base de datos local configurada en .env."
        archivo = crear_respaldo_base_datos(cfg.url_bd_local)
        return True, f"Respaldo generado exitosamente en: {archivo}"

    def _disparar_respaldo_bd(self) -> None:
        ejecucion_sincrona = (
            None
            if self.ejecucion_asincrona is None
            else not self.ejecucion_asincrona
        )
        ejecutar_en_segundo_plano(
            self._ejecutar_tarea_respaldo_bd,
            al_exito=lambda res: self._aplicar_resultado_respaldo_bd(
                res[0], res[1]
            ),
            al_error=lambda exc: self._aplicar_resultado_respaldo_bd(
                False, f"No se pudo crear el respaldo de la base de datos: {exc}"
            ),
            controles_a_deshabilitar=(self.boton_respaldar_bd,),
            mensaje_progreso="Generando respaldo de PostgreSQL local...",
            etiqueta_estado=self.etiqueta_estado_negocio,
            ejecucion_sincrona=ejecucion_sincrona,
        )

    def ejecutar_respaldo_bd(self) -> tuple[bool, str]:
        """Ejecuta de forma sincrona el respaldo de la base de datos local."""
        try:
            exito, mensaje = self._ejecutar_tarea_respaldo_bd()
        except Exception as exc:
            return self._aplicar_resultado_respaldo_bd(
                False, f"No se pudo crear el respaldo de la base de datos: {exc}"
            )
        return self._aplicar_resultado_respaldo_bd(exito, mensaje)

    def _crear_pestana_arca(self) -> QWidget:
        """Construye la vista para configurar credenciales, certificados y conexión con ARCA."""
        area_scroll = QScrollArea()
        area_scroll.setWidgetResizable(True)
        area_scroll.setFrameShape(QFrame.Shape.NoFrame)

        contenedor = QWidget()
        diseno = QVBoxLayout(contenedor)
        diseno.setContentsMargins(8, 10, 8, 8)
        diseno.setSpacing(14)

        # Grupo 1: Datos Fiscales ARCA
        grupo_fiscal = QGroupBox("1. Identificación Fiscal y Punto de Venta en ARCA", contenedor)
        layout_fiscal = QFormLayout(grupo_fiscal)
        layout_fiscal.setContentsMargins(14, 14, 14, 14)
        configurar_formulario(layout_fiscal)

        self.campo_cuit = QLineEdit(grupo_fiscal)
        self.campo_cuit.setPlaceholderText("Ej: 20-30405060-9 o 20304050609")
        layout_fiscal.addRow("CUIT en ARCA (Contribuyente):", self.campo_cuit)

        self.spin_punto_venta = QSpinBox(grupo_fiscal)
        self.spin_punto_venta.setRange(1, 99999)
        self.spin_punto_venta.setValue(1)
        layout_fiscal.addRow("Punto de Venta Habilitado:", self.spin_punto_venta)

        self.combo_entorno = QComboBox(grupo_fiscal)
        self.combo_entorno.addItem(
            "Homologación (Pruebas AFIP / ARCA)", ENTORNO_ARCA_HOMOLOGACION
        )
        self.combo_entorno.addItem(
            "Producción (Comprobantes Fiscales Reales)", ENTORNO_ARCA_PRODUCCION
        )
        self.combo_entorno.currentIndexChanged.connect(self._actualizar_aviso_entorno_arca)
        layout_fiscal.addRow("Entorno de Conexión:", self.combo_entorno)

        self.etiqueta_aviso_produccion = QLabel(
            "⚠️ Atención: en entorno PRODUCCIÓN los comprobantes son fiscales reales ante ARCA "
            "(Factura B / Nota de Crédito B con IVA 21%) y requieren certificados de producción válidos.",
            grupo_fiscal,
        )
        self.etiqueta_aviso_produccion.setWordWrap(True)
        self.etiqueta_aviso_produccion.setStyleSheet(
            "background-color: #FEF2F2; color: #991B1B; border: 1px solid #FCA5A5; "
            "border-radius: 6px; padding: 6px 8px; font-size: 11px; font-weight: 600;"
        )
        self.etiqueta_aviso_produccion.setVisible(False)
        layout_fiscal.addRow("", self.etiqueta_aviso_produccion)

        self.campo_tope_sin_identificar = QLineEdit(grupo_fiscal)
        self.campo_tope_sin_identificar.setPlaceholderText(
            "Ej: 10000000.00 (RG 5700/2025; vacío = sin límite)"
        )
        layout_fiscal.addRow("Tope Consumidor Final ($):", self.campo_tope_sin_identificar)

        ayuda_tope = QLabel(
            "ℹ️  Monto máximo para Factura B a Consumidor Final anónimo sin exigir DNI/CUIT (Resolución ARCA).",
            grupo_fiscal,
        )
        ayuda_tope.setWordWrap(True)
        ayuda_tope.setStyleSheet("color: #64748B; font-size: 11px; font-style: italic;")
        layout_fiscal.addRow("", ayuda_tope)

        diseno.addWidget(grupo_fiscal)

        # Grupo 2: Certificados Digitales
        grupo_cert = QGroupBox("2. Certificados Digitales (WSAA)", contenedor)
        layout_cert = QFormLayout(grupo_cert)
        layout_cert.setContentsMargins(14, 14, 14, 14)
        configurar_formulario(layout_cert)

        # Certificado .crt
        contenedor_cert = QWidget(grupo_cert)
        fila_cert = QHBoxLayout(contenedor_cert)
        fila_cert.setContentsMargins(0, 0, 0, 0)
        fila_cert.setSpacing(8)
        self.campo_cert = QLineEdit(contenedor_cert)
        self.campo_cert.setPlaceholderText("Seleccione archivo de certificado (.crt / .pem)...")
        self.boton_examinar_cert = QPushButton("Examinar...", contenedor_cert)
        estilizar_boton(self.boton_examinar_cert, "secundario")
        self.boton_examinar_cert.clicked.connect(self.seleccionar_archivo_certificado)
        fila_cert.addWidget(self.campo_cert, stretch=1)
        fila_cert.addWidget(self.boton_examinar_cert)
        layout_cert.addRow("Certificado Digital (.crt):", contenedor_cert)

        # Clave privada .key
        contenedor_key = QWidget(grupo_cert)
        fila_key = QHBoxLayout(contenedor_key)
        fila_key.setContentsMargins(0, 0, 0, 0)
        fila_key.setSpacing(8)
        self.campo_key = QLineEdit(contenedor_key)
        self.campo_key.setPlaceholderText("Seleccione archivo de clave privada (.key)...")
        self.boton_examinar_key = QPushButton("Examinar...", contenedor_key)
        estilizar_boton(self.boton_examinar_key, "secundario")
        self.boton_examinar_key.clicked.connect(self.seleccionar_archivo_clave_privada)
        fila_key.addWidget(self.campo_key, stretch=1)
        fila_key.addWidget(self.boton_examinar_key)
        layout_cert.addRow("Clave Privada (.key):", contenedor_key)

        ayuda_cert = QLabel(
            "ℹ️  Al guardar, los certificados seleccionados se resguardarán en la carpeta de datos del sistema: "
            f"{obtener_directorio_datos_aplicacion() / 'certificados'}",
            grupo_cert,
        )
        ayuda_cert.setWordWrap(True)
        ayuda_cert.setStyleSheet("color: #64748B; font-size: 12px; font-style: italic;")
        layout_cert.addRow("", ayuda_cert)

        diseno.addWidget(grupo_cert)

        # Grupo 3: Diagnóstico y Guardado de ARCA
        grupo_acciones = QGroupBox("3. Diagnóstico y Guardado de ARCA", contenedor)
        layout_acciones = QVBoxLayout(grupo_acciones)
        layout_acciones.setContentsMargins(14, 14, 14, 14)
        layout_acciones.setSpacing(10)

        fila_botones = QHBoxLayout()
        self.boton_probar_conexion = QPushButton("🔍 Probar conexión con ARCA", grupo_acciones)
        estilizar_boton(self.boton_probar_conexion, "primario")
        self.boton_probar_conexion.clicked.connect(self._disparar_prueba_conexion)

        self.boton_guardar = QPushButton("💾 Guardar credenciales de ARCA", grupo_acciones)
        estilizar_boton(self.boton_guardar, "exito")
        self.boton_guardar.clicked.connect(self.ejecutar_guardado_configuracion)

        fila_botones.addWidget(self.boton_probar_conexion)
        fila_botones.addStretch(1)
        fila_botones.addWidget(self.boton_guardar)
        layout_acciones.addLayout(fila_botones)

        self.etiqueta_estado = QLabel("", grupo_acciones)
        self.etiqueta_estado.setWordWrap(True)
        self.etiqueta_estado.setVisible(False)
        layout_acciones.addWidget(self.etiqueta_estado)

        self.panel_diagnostico = QTextEdit(grupo_acciones)
        self.panel_diagnostico.setReadOnly(True)
        self.panel_diagnostico.setPlaceholderText(
            "El resultado de la autenticación WSAA y consulta WSFE se mostrará aquí."
        )
        self.panel_diagnostico.setMaximumHeight(130)
        self.panel_diagnostico.setStyleSheet(
            "background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px; "
            "font-family: monospace; font-size: 12px; padding: 6px;"
        )
        layout_acciones.addWidget(self.panel_diagnostico)

        diseno.addWidget(grupo_acciones)
        diseno.addStretch(1)

        area_scroll.setWidget(contenedor)
        return area_scroll

    def _persistencia_datos_negocio(self) -> Any | None:
        """Devuelve la persistencia activa si soporta lectura y escritura de datos_negocio."""
        persistencia = self._contexto.persistencia
        if persistencia is None:
            return None
        if callable(getattr(persistencia, "sesion_lectura", None)) and callable(
            getattr(persistencia, "ejecutar_escritura", None)
        ):
            return persistencia
        return None

    def cargar_datos_actuales(self) -> None:
        """Carga en los campos de ambas pestañas la configuración actualmente activa en el sistema."""
        cfg = self._contexto.configuracion
        if cfg is None:
            try:
                cfg = cargar_configuracion(self._contexto.ruta_env)
            except Exception as exc:
                logger.warning("No se pudo cargar la configuracion previa: %s", exc)
                return

        persistencia = self._persistencia_datos_negocio()
        if persistencia is not None:
            try:
                datos_bd = obtener_datos_negocio(persistencia)
            except Exception as exc:
                logger.warning(
                    "No se pudieron leer los datos del negocio desde la base de datos: %s",
                    exc,
                )
                datos_bd = None
            if datos_bd is not None:
                cfg = aplicar_datos_negocio_en_configuracion(cfg, datos_bd)
                self._contexto.configuracion = cfg

        # Pestaña Datos del Negocio (Tickets)
        self.campo_nombre_fantasia.setText(cfg.comercio_nombre)
        self.campo_razon_social.setText(cfg.comercio_razon_social)
        self.campo_cuit_comercio.setText(cfg.comercio_cuit or cfg.arca_cuit or "")
        self.campo_ingresos_brutos.setText(cfg.comercio_ingresos_brutos)
        self.campo_inicio_actividades.setText(cfg.comercio_inicio_actividades)
        self.campo_domicilio.setText(cfg.comercio_domicilio)

        idx_iva = self.combo_condicion_iva.findText(cfg.comercio_condicion_iva)
        if idx_iva >= 0:
            self.combo_condicion_iva.setCurrentIndex(idx_iva)

        self.campo_leyenda_pie.setText(cfg.comercio_leyenda_pie)
        self.spin_ancho_columnas.setValue(cfg.impresora_ancho_columnas or 48)

        # Conexión de ticketera (Simulación, Windows, USB o Red)
        idx_modo = self.combo_modo_impresion.findData(cfg.impresora_modo.value)
        self.combo_modo_impresion.setCurrentIndex(idx_modo if idx_modo >= 0 else 0)

        self._recargar_impresoras_windows()
        nombre_win = cfg.impresora_windows_nombre or ""
        if nombre_win:
            idx_win = self.combo_impresora_windows.findText(nombre_win)
            if idx_win >= 0:
                self.combo_impresora_windows.setCurrentIndex(idx_win)
            else:
                self.combo_impresora_windows.setEditText(nombre_win)
        else:
            self.combo_impresora_windows.setEditText("")

        if cfg.impresora_usb_id_vendor is not None and cfg.impresora_usb_id_product is not None:
            self.campo_usb_vendor.setText(f"0x{cfg.impresora_usb_id_vendor:04x}")
            self.campo_usb_product.setText(f"0x{cfg.impresora_usb_id_product:04x}")
            self.campo_usb_in_ep.setText(
                f"0x{cfg.impresora_usb_in_ep:02x}" if cfg.impresora_usb_in_ep else "0x82"
            )
            self.campo_usb_out_ep.setText(
                f"0x{cfg.impresora_usb_out_ep:02x}" if cfg.impresora_usb_out_ep else "0x01"
            )
        else:
            self.campo_usb_vendor.clear()
            self.campo_usb_product.clear()
            self.campo_usb_in_ep.setText("0x82")
            self.campo_usb_out_ep.setText("0x01")

        self.campo_red_host.setText(cfg.impresora_red_host or "")
        self.spin_red_puerto.setValue(cfg.impresora_red_puerto or 9100)
        self._al_cambiar_modo_impresion(self.combo_modo_impresion.currentIndex())

        # Pestaña Facturación ARCA
        self.campo_cuit.setText(cfg.arca_cuit or cfg.comercio_cuit or "")
        self.spin_punto_venta.setValue(cfg.arca_punto_venta or 1)

        idx_entorno = self.combo_entorno.findData(cfg.arca_entorno)
        if idx_entorno >= 0:
            self.combo_entorno.setCurrentIndex(idx_entorno)

        if cfg.arca_monto_tope_sin_identificar is not None:
            self.campo_tope_sin_identificar.setText(str(cfg.arca_monto_tope_sin_identificar))
        else:
            self.campo_tope_sin_identificar.clear()

        self.campo_cert.setText(str(cfg.arca_ruta_certificado) if cfg.arca_ruta_certificado else "")
        self.campo_key.setText(str(cfg.arca_ruta_clave_privada) if cfg.arca_ruta_clave_privada else "")

        # Estados y previsualización
        self.etiqueta_estado.setVisible(False)
        self.etiqueta_estado_negocio.setVisible(False)
        self.panel_diagnostico.clear()
        self._actualizar_aviso_condicion_iva()
        self._actualizar_aviso_entorno_arca()
        self.actualizar_vista_previa_ticket()

    def _actualizar_aviso_condicion_iva(self) -> None:
        """Muestra una advertencia si la condicion IVA no corresponde a Factura B (Responsable Inscripto)."""
        condicion = self.combo_condicion_iva.currentText().strip()
        self.etiqueta_aviso_condicion_iva.setVisible(
            condicion != "IVA Responsable Inscripto"
        )

    def _actualizar_aviso_entorno_arca(self) -> None:
        """Muestra una advertencia destacada cuando se selecciona el entorno de Produccion de ARCA."""
        entorno = str(
            self.combo_entorno.currentData() or ENTORNO_ARCA_HOMOLOGACION
        )
        self.etiqueta_aviso_produccion.setVisible(
            entorno == ENTORNO_ARCA_PRODUCCION
        )

    def actualizar_vista_previa_ticket(self) -> None:
        """Actualiza el cuadro de vista previa de ticket térmico en tiempo real."""
        nombre_comercio = self.campo_nombre_fantasia.text().strip() or "TIENDA DE INDUMENTARIA"
        razon_social = self.campo_razon_social.text().strip() or "Tienda de Indumentaria S.R.L."
        cuit = self.campo_cuit_comercio.text().strip() or "30-00000000-0"
        ingresos_brutos = self.campo_ingresos_brutos.text().strip()
        inicio_actividades = self.campo_inicio_actividades.text().strip()
        domicilio = self.campo_domicilio.text().strip() or "Local Comercial"
        condicion_iva = self.combo_condicion_iva.currentText()
        leyenda_pie = (
            self.campo_leyenda_pie.text().strip()
            or "Gracias por su compra - Cambios con etiqueta y comprobante"
        )
        ancho_columnas = self.spin_ancho_columnas.value()

        try:
            preview = self._contexto.gestion_ventas.generar_vista_previa_ticket(
                nombre_comercio=nombre_comercio,
                razon_social=razon_social,
                cuit=cuit,
                domicilio=domicilio,
                condicion_iva=condicion_iva,
                leyenda_pie=leyenda_pie,
                ancho_columnas=ancho_columnas,
                ingresos_brutos=ingresos_brutos,
                inicio_actividades=inicio_actividades,
            )
            self.vista_previa_ticket.setText(preview)
        except Exception:
            sep = "=" * ancho_columnas
            sep_guion = "-" * ancho_columnas
            extras_emisor = ""
            if ingresos_brutos:
                extras_emisor += f"Ing. Brutos: {ingresos_brutos}\n"
            if inicio_actividades:
                extras_emisor += f"INICIO DE ACTIVIDADES: {inicio_actividades}\n"
            texto = (
                f"{sep}\n"
                f"{nombre_comercio.center(ancho_columnas)}\n"
                f"{razon_social.center(ancho_columnas)}\n"
                f"CUIT: {cuit}\n"
                f"Domicilio: {domicilio}\n"
                f"Cond. IVA: {condicion_iva}\n"
                f"{extras_emisor}"
                f"{sep_guion}\n"
                f"{'TICKET DE VENTA (EJEMPLO)'.center(ancho_columnas)}\n"
                f"{sep_guion}\n"
                f"{leyenda_pie.center(ancho_columnas)}\n"
                f"{sep}\n"
            )
            self.vista_previa_ticket.setText(texto)

    def seleccionar_archivo_certificado(self) -> None:
        """Abre un diálogo de selección para el archivo de certificado digital (.crt)."""
        ruta, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar Certificado Digital de ARCA",
            "",
            "Certificados (*.crt *.pem *.cer);;Todos los archivos (*.*)",
        )
        if ruta:
            self.campo_cert.setText(ruta)

    def seleccionar_archivo_clave_privada(self) -> None:
        """Abre un diálogo de selección para el archivo de clave privada (.key)."""
        ruta, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar Clave Privada de ARCA",
            "",
            "Claves Privadas (*.key *.pem);;Todos los archivos (*.*)",
        )
        if ruta:
            self.campo_key.setText(ruta)

    def _aplicar_resultado_prueba_arca(
        self, exito: bool, mensaje: str
    ) -> tuple[bool, str]:
        self.ultimo_resultado_prueba = (exito, mensaje)
        self.panel_diagnostico.setText(mensaje)

        if exito:
            mostrar_mensaje_estado(
                self.etiqueta_estado,
                "✓ Verificación exitosa: Conexión con ARCA confirmada.",
                es_error=False,
            )
        else:
            mostrar_mensaje_estado(
                self.etiqueta_estado,
                "✕ La prueba de conexión falló. Revise los datos o certificados.",
                es_error=True,
            )
        self.etiqueta_estado.setVisible(True)
        return exito, mensaje

    def _disparar_prueba_conexion(self) -> None:
        cuit_raw = self.campo_cuit.text().strip()
        punto_venta = self.spin_punto_venta.value()
        entorno = self.combo_entorno.currentData() or ENTORNO_ARCA_HOMOLOGACION
        ruta_cert = self.campo_cert.text().strip() or None
        ruta_key = self.campo_key.text().strip() or None

        self.panel_diagnostico.setText(
            "Probando conexión con servidores de ARCA (WSAA y WSFE)..."
        )
        ejecucion_sincrona = (
            None
            if self.ejecucion_asincrona is None
            else not self.ejecucion_asincrona
        )
        ejecutar_en_segundo_plano(
            lambda: self._contexto.gestion_ventas.probar_conexion_arca(
                cuit=cuit_raw,
                ruta_certificado=ruta_cert,
                ruta_clave_privada=ruta_key,
                entorno=entorno,
                punto_venta=punto_venta,
            ),
            al_exito=lambda res: self._aplicar_resultado_prueba_arca(
                res[0], res[1]
            ),
            al_error=lambda exc: self._aplicar_resultado_prueba_arca(
                False, f"Error inesperado al probar conexión con ARCA: {exc}"
            ),
            controles_a_deshabilitar=(
                self.boton_probar_conexion,
                self.boton_guardar,
            ),
            mensaje_progreso="Conectando con servidores de ARCA...",
            etiqueta_estado=self.etiqueta_estado,
            ejecucion_sincrona=ejecucion_sincrona,
        )

    def ejecutar_prueba_conexion(self) -> tuple[bool, str]:
        """Prueba la conexión a ARCA con los valores ingresados en el formulario."""
        cuit_raw = self.campo_cuit.text().strip()
        punto_venta = self.spin_punto_venta.value()
        entorno = self.combo_entorno.currentData() or ENTORNO_ARCA_HOMOLOGACION
        ruta_cert = self.campo_cert.text().strip() or None
        ruta_key = self.campo_key.text().strip() or None

        self.panel_diagnostico.setText("Probando conexión con servidores de ARCA (WSAA y WSFE)...")

        exito, mensaje = self._contexto.gestion_ventas.probar_conexion_arca(
            cuit=cuit_raw,
            ruta_certificado=ruta_cert,
            ruta_clave_privada=ruta_key,
            entorno=entorno,
            punto_venta=punto_venta,
        )
        return self._aplicar_resultado_prueba_arca(exito, mensaje)

    def _recopilar_valores_comercio(self, *, cuit_respaldo: str = "") -> dict[str, str]:
        """Construye el diccionario de variables .env para los datos comerciales del ticket."""
        nombre_fantasia = self.campo_nombre_fantasia.text().strip() or "TIENDA DE INDUMENTARIA"
        razon_social = self.campo_razon_social.text().strip() or "Tienda de Indumentaria S.R.L."
        cuit_raw = self.campo_cuit_comercio.text().strip()
        domicilio = self.campo_domicilio.text().strip() or "Local Comercial"
        condicion_iva = self.combo_condicion_iva.currentText()
        leyenda_pie = (
            self.campo_leyenda_pie.text().strip()
            or "Gracias por su compra - Cambios con etiqueta y comprobante"
        )

        cuit_limpio = "".join(c for c in cuit_raw if c.isdigit())
        cuit_formateado = (
            f"{cuit_limpio[:2]}-{cuit_limpio[2:10]}-{cuit_limpio[10:]}"
            if len(cuit_limpio) == 11
            else (cuit_raw or cuit_respaldo or "30-00000000-0")
        )

        return {
            "COMERCIO_NOMBRE": nombre_fantasia,
            "COMERCIO_RAZON_SOCIAL": razon_social,
            "COMERCIO_CUIT": cuit_formateado,
            "COMERCIO_INGRESOS_BRUTOS": self.campo_ingresos_brutos.text().strip(),
            "COMERCIO_INICIO_ACTIVIDADES": self.campo_inicio_actividades.text().strip(),
            "COMERCIO_DOMICILIO": domicilio,
            "COMERCIO_CONDICION_IVA": condicion_iva,
            "COMERCIO_LEYENDA_PIE": leyenda_pie,
        }

    def _recopilar_valores_impresora(
        self,
        *,
        exigir_campos_activos: bool,
        etiqueta_destino: QLabel,
    ) -> dict[str, str] | None:
        """Valida y serializa a variables .env la configuracion de la impresora (Simulacion, USB o Red)."""
        modo = self._modo_impresion_actual()
        valores: dict[str, str] = {
            "IMPRESORA_MODO": modo,
            "IMPRESORA_ANCHO_COLUMNAS": str(self.spin_ancho_columnas.value()),
        }

        if modo == ModoImpresion.WINDOWS.value:
            valores["IMPRESORA_WINDOWS_NOMBRE"] = (
                self.combo_impresora_windows.currentText().strip()
            )
        elif modo == ModoImpresion.USB.value:
            vendor_raw = self.campo_usb_vendor.text().strip()
            product_raw = self.campo_usb_product.text().strip()
            in_ep_raw = self.campo_usb_in_ep.text().strip() or "0x82"
            out_ep_raw = self.campo_usb_out_ep.text().strip() or "0x01"

            if not vendor_raw or not product_raw:
                if exigir_campos_activos:
                    self.ultimo_error = (
                        "En modo Impresora USB debe ingresar el ID Vendor y el ID Product."
                    )
                    mostrar_mensaje_estado(etiqueta_destino, self.ultimo_error, es_error=True)
                    etiqueta_destino.setVisible(True)
                    return None
                return valores

            try:
                id_v = int(vendor_raw, 0)
                id_p = int(product_raw, 0)
                int(in_ep_raw, 0)
                int(out_ep_raw, 0)
            except ValueError as exc:
                self.ultimo_error = (
                    f"Valores de conexión USB inválidos: {exc}. Use formato 0x... o decimal."
                )
                mostrar_mensaje_estado(etiqueta_destino, self.ultimo_error, es_error=True)
                etiqueta_destino.setVisible(True)
                return None

            valores["IMPRESORA_USB_ID_VENDOR"] = f"0x{id_v:04x}"
            valores["IMPRESORA_USB_ID_PRODUCT"] = f"0x{id_p:04x}"
            valores["IMPRESORA_USB_IN_EP"] = in_ep_raw
            valores["IMPRESORA_USB_OUT_EP"] = out_ep_raw
        elif modo == ModoImpresion.RED.value:
            host = self.campo_red_host.text().strip()
            if not host:
                if exigir_campos_activos:
                    self.ultimo_error = (
                        "En modo Impresora de Red debe ingresar la dirección IP o host."
                    )
                    mostrar_mensaje_estado(etiqueta_destino, self.ultimo_error, es_error=True)
                    etiqueta_destino.setVisible(True)
                    return None
                return valores

            valores["IMPRESORA_RED_HOST"] = host
            valores["IMPRESORA_RED_PUERTO"] = str(self.spin_red_puerto.value())

        return valores

    @staticmethod
    def _dict_a_datos_negocio(
        valores_comercio: dict[str, str],
    ) -> DatosNegocioConfiguracion:
        return DatosNegocioConfiguracion(
            nombre_comercio=valores_comercio["COMERCIO_NOMBRE"],
            razon_social=valores_comercio["COMERCIO_RAZON_SOCIAL"],
            cuit=valores_comercio["COMERCIO_CUIT"],
            ingresos_brutos=valores_comercio["COMERCIO_INGRESOS_BRUTOS"],
            inicio_actividades=valores_comercio["COMERCIO_INICIO_ACTIVIDADES"],
            domicilio=valores_comercio["COMERCIO_DOMICILIO"],
            condicion_iva=valores_comercio["COMERCIO_CONDICION_IVA"],
            leyenda_pie=valores_comercio["COMERCIO_LEYENDA_PIE"],
        )

    def ejecutar_guardado_datos_negocio(self) -> bool:
        """Guarda los datos comerciales en base de datos y la configuracion de impresora en .env."""
        self.ultimo_error = ""
        self.ultimo_mensaje = ""

        try:
            self._contexto.gestion_usuarios.exigir_permiso(
                self._usuario.id, Permiso.CONFIGURAR_ARCA
            )
        except Exception as exc:
            self.ultimo_error = f"Permiso denegado: {exc}"
            mostrar_mensaje_estado(self.etiqueta_estado_negocio, self.ultimo_error, es_error=True)
            self.etiqueta_estado_negocio.setVisible(True)
            return False

        valores_impresora = self._recopilar_valores_impresora(
            exigir_campos_activos=True,
            etiqueta_destino=self.etiqueta_estado_negocio,
        )
        if valores_impresora is None:
            return False

        valores_comercio = self._recopilar_valores_comercio()
        persistencia = self._persistencia_datos_negocio()

        try:
            datos_guardados: DatosNegocioConfiguracion | None = None
            if persistencia is not None:
                datos_guardados = guardar_datos_negocio(
                    persistencia, self._dict_a_datos_negocio(valores_comercio)
                )
                nuevos_valores: dict[str, str] = {**valores_impresora}
            else:
                nuevos_valores = {
                    **valores_comercio,
                    **valores_impresora,
                }

            ruta_env_guardada = guardar_valores_env(
                nuevos_valores, ruta_env=self._contexto.ruta_env
            )
            nueva_config = cargar_configuracion(ruta_env=ruta_env_guardada, override=True)
            if datos_guardados is not None:
                nueva_config = aplicar_datos_negocio_en_configuracion(
                    nueva_config, datos_guardados
                )
            self._contexto.configuracion = nueva_config

            # Actualizar proveedor de impresion en tiempo de ejecucion
            self._contexto.gestion_ventas.reconfigurar_impresion(nueva_config)

            self.ultimo_mensaje = (
                "Datos comerciales guardados en la base de datos e impresión aplicada exitosamente."
                if datos_guardados is not None
                else "Datos comerciales e impresión de tickets guardados y aplicados exitosamente."
            )
            mostrar_mensaje_estado(self.etiqueta_estado_negocio, self.ultimo_mensaje, es_error=False)
            self.etiqueta_estado_negocio.setVisible(True)

            self.configuracion_guardada.emit(nueva_config)
            self.actualizar_vista_previa_ticket()
            logger.info("Datos del negocio guardados exitosamente en %s", ruta_env_guardada)
            return True
        except Exception as exc:
            logger.exception("Error al guardar datos comerciales del ticket")
            self.ultimo_error = f"Error al guardar datos comerciales: {exc}"
            mostrar_mensaje_estado(self.etiqueta_estado_negocio, self.ultimo_error, es_error=True)
            self.etiqueta_estado_negocio.setVisible(True)
            return False

    def ejecutar_guardado_configuracion(self) -> bool:
        """Valida, copia certificados y persiste tanto datos de ARCA como del negocio en .env."""
        self.ultimo_error = ""
        self.ultimo_mensaje = ""

        try:
            self._contexto.gestion_usuarios.exigir_permiso(
                self._usuario.id, Permiso.CONFIGURAR_ARCA
            )
        except Exception as exc:
            self.ultimo_error = f"Permiso denegado: {exc}"
            mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_error, es_error=True)
            self.etiqueta_estado.setVisible(True)
            return False

        cuit_limpio = "".join(c for c in self.campo_cuit.text() if c.isdigit())
        if len(cuit_limpio) != 11:
            self.ultimo_error = (
                f"El CUIT informado no es válido. Debe contener exactamente 11 dígitos numéricos "
                f"(ingresado: '{self.campo_cuit.text()}')."
            )
            mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_error, es_error=True)
            self.etiqueta_estado.setVisible(True)
            return False

        punto_venta = self.spin_punto_venta.value()
        if punto_venta <= 0:
            self.ultimo_error = "El punto de venta debe ser un número entero mayor a 0."
            mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_error, es_error=True)
            self.etiqueta_estado.setVisible(True)
            return False

        ruta_cert_str = self.campo_cert.text().strip()
        ruta_key_str = self.campo_key.text().strip()

        destino_cert_str = ""
        if ruta_cert_str:
            p_cert = Path(ruta_cert_str)
            if not p_cert.is_file():
                self.ultimo_error = f"El archivo de certificado no existe en la ruta: '{ruta_cert_str}'."
                mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_error, es_error=True)
                self.etiqueta_estado.setVisible(True)
                return False
            try:
                cert_copiado = copiar_certificado_a_directorio_datos(p_cert)
                destino_cert_str = str(cert_copiado)
                self.campo_cert.setText(destino_cert_str)
            except Exception as exc:
                self.ultimo_error = f"Error al copiar el certificado: {exc}"
                mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_error, es_error=True)
                self.etiqueta_estado.setVisible(True)
                return False

        tope_raw = self.campo_tope_sin_identificar.text().strip()
        tope_str = ""
        if tope_raw:
            try:
                tope_val = Decimal(tope_raw.replace(",", "."))
                if tope_val < 0:
                    raise ValueError("El monto tope no puede ser negativo.")
                tope_str = str(tope_val)
            except (InvalidOperation, ValueError) as exc:
                self.ultimo_error = f"El monto tope de consumidor final no es un número válido: {exc}"
                mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_error, es_error=True)
                self.etiqueta_estado.setVisible(True)
                return False

        destino_key_str = ""
        if ruta_key_str:
            p_key = Path(ruta_key_str)
            if not p_key.is_file():
                self.ultimo_error = f"El archivo de clave privada no existe en la ruta: '{ruta_key_str}'."
                mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_error, es_error=True)
                self.etiqueta_estado.setVisible(True)
                return False
            try:
                key_copiada = copiar_certificado_a_directorio_datos(p_key)
                destino_key_str = str(key_copiada)
                self.campo_key.setText(destino_key_str)
            except Exception as exc:
                self.ultimo_error = f"Error al copiar la clave privada: {exc}"
                mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_error, es_error=True)
                self.etiqueta_estado.setVisible(True)
                return False

        entorno = str(
            self.combo_entorno.currentData() or ENTORNO_ARCA_HOMOLOGACION
        )
        if entorno == ENTORNO_ARCA_PRODUCCION:
            if not destino_cert_str or not destino_key_str:
                self.ultimo_error = (
                    "Para habilitar ARCA en PRODUCCIÓN debe cargar el certificado digital (.crt) "
                    "y la clave privada (.key)."
                )
                mostrar_mensaje_estado(
                    self.etiqueta_estado, self.ultimo_error, es_error=True
                )
                self.etiqueta_estado.setVisible(True)
                return False
            condicion_iva_actual = self.combo_condicion_iva.currentText().strip()
            if condicion_iva_actual != "IVA Responsable Inscripto":
                self.ultimo_error = (
                    "La facturación electrónica con ARCA en producción solo soporta Factura B / "
                    "Nota de Crédito B (IVA Responsable Inscripto). "
                    f"Condición actual: '{condicion_iva_actual}'."
                )
                mostrar_mensaje_estado(
                    self.etiqueta_estado, self.ultimo_error, es_error=True
                )
                self.etiqueta_estado.setVisible(True)
                return False

        habilitar_produccion = (
            "true" if entorno == ENTORNO_ARCA_PRODUCCION else "false"
        )
        cuit_arca_formateado = f"{cuit_limpio[:2]}-{cuit_limpio[2:10]}-{cuit_limpio[10:]}"
        valores_impresora = self._recopilar_valores_impresora(
            exigir_campos_activos=False,
            etiqueta_destino=self.etiqueta_estado,
        )
        if valores_impresora is None:
            return False

        valores_comercio = self._recopilar_valores_comercio(
            cuit_respaldo=cuit_arca_formateado
        )
        persistencia = self._persistencia_datos_negocio()
        nuevos_valores: dict[str, str] = {
            "ARCA_CUIT": cuit_limpio,
            "ARCA_PUNTO_VENTA": str(punto_venta),
            "ARCA_ENTORNO": entorno,
            "ARCA_HABILITAR_PRODUCCION": habilitar_produccion,
            "ARCA_RUTA_CERTIFICADO": destino_cert_str,
            "ARCA_RUTA_CLAVE_PRIVADA": destino_key_str,
            "ARCA_MONTO_TOPE_SIN_IDENTIFICAR": tope_str,
            **valores_impresora,
        }
        if persistencia is None:
            nuevos_valores.update(valores_comercio)

        try:
            datos_guardados: DatosNegocioConfiguracion | None = None
            if persistencia is not None:
                datos_guardados = guardar_datos_negocio(
                    persistencia, self._dict_a_datos_negocio(valores_comercio)
                )

            ruta_env_guardada = guardar_valores_env(
                nuevos_valores, ruta_env=self._contexto.ruta_env
            )
            nueva_config = cargar_configuracion(ruta_env=ruta_env_guardada, override=True)
            if datos_guardados is not None:
                nueva_config = aplicar_datos_negocio_en_configuracion(
                    nueva_config, datos_guardados
                )
            self._contexto.configuracion = nueva_config

            # Recargar ARCA e impresion en tiempo de ejecucion
            self._contexto.gestion_ventas.reconfigurar_arca(nueva_config)
            self._contexto.gestion_ventas.reconfigurar_impresion(nueva_config)

            self.ultimo_mensaje = "Configuración del sistema guardada y aplicada exitosamente."
            mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_mensaje, es_error=False)
            self.etiqueta_estado.setVisible(True)

            self.configuracion_guardada.emit(nueva_config)
            self.actualizar_vista_previa_ticket()
            logger.info("Configuracion guardada exitosamente en %s", ruta_env_guardada)
            return True
        except Exception as exc:
            logger.exception("Error al guardar la configuracion")
            self.ultimo_error = f"Error al guardar configuración: {exc}"
            mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_error, es_error=True)
            self.etiqueta_estado.setVisible(True)
            return False
