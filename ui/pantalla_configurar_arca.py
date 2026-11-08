"""Pantalla de configuracion de integracion con ARCA y datos comerciales."""

import logging
from pathlib import Path

from PySide6.QtCore import Qt, Signal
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
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from configuracion import (
    ENTORNO_ARCA_HOMOLOGACION,
    Configuracion,
    cargar_configuracion,
    copiar_certificado_a_directorio_datos,
    guardar_valores_env,
    obtener_directorio_datos_aplicacion,
)
from logica.usuarios import DatosUsuario, Permiso
from ui.contexto import ContextoServiciosUI
from ui.estilos import (
    estilizar_boton,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)

logger = logging.getLogger("indumentaria.ui.configurar_arca")


class PantallaConfigurarARCA(QWidget):
    """Pantalla exclusiva del Administrador para configurar credenciales de ARCA y datos comerciales."""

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

        self._construir_interfaz()
        self.cargar_datos_actuales()

    def actualizar_usuario(self, nuevo_usuario: DatosUsuario) -> None:
        """Actualiza el usuario autenticado actualmente."""
        self._usuario = nuevo_usuario

    def _construir_interfaz(self) -> None:
        diseno_principal = QVBoxLayout(self)
        diseno_principal.setContentsMargins(10, 10, 10, 10)
        diseno_principal.setSpacing(10)

        # Encabezado
        fila_cabecera = QHBoxLayout()
        titulo = QLabel("Configuración de ARCA y Facturación Electrónica")
        estilizar_titulo_pantalla(titulo)
        fila_cabecera.addWidget(titulo)
        fila_cabecera.addStretch(1)

        self.boton_restaurar = QPushButton("🔄 Restaurar valores", self)
        estilizar_boton(self.boton_restaurar, "secundario")
        self.boton_restaurar.clicked.connect(self.cargar_datos_actuales)
        fila_cabecera.addWidget(self.boton_restaurar)
        diseno_principal.addLayout(fila_cabecera)

        subtitulo = QLabel(
            "Configure el CUIT del contribuyente, punto de venta, certificados digitales (.crt y .key) "
            "y datos comerciales para la emisión de comprobantes fiscales.",
            self,
        )
        subtitulo.setWordWrap(True)
        subtitulo.setStyleSheet("color: #475569; font-size: 13px; margin-bottom: 4px;")
        diseno_principal.addWidget(subtitulo)

        # Area scrolleable para albergar cómodamente los formularios
        area_scroll = QScrollArea(self)
        area_scroll.setWidgetResizable(True)
        area_scroll.setFrameShape(QFrame.Shape.NoFrame)

        contenedor_scroll = QWidget()
        diseno_scroll = QVBoxLayout(contenedor_scroll)
        diseno_scroll.setContentsMargins(4, 4, 4, 4)
        diseno_scroll.setSpacing(14)

        # --- Grupo 1: Datos Fiscales ARCA ---
        grupo_fiscal = QGroupBox("1. Identificación Fiscal y Punto de Venta en ARCA", contenedor_scroll)
        layout_fiscal = QFormLayout(grupo_fiscal)
        layout_fiscal.setContentsMargins(14, 14, 14, 14)
        layout_fiscal.setSpacing(10)

        self.campo_cuit = QLineEdit(grupo_fiscal)
        self.campo_cuit.setPlaceholderText("Ej: 20-30405060-9 o 20304050609")
        layout_fiscal.addRow("CUIT del Titular / Comercio:", self.campo_cuit)

        self.spin_punto_venta = QSpinBox(grupo_fiscal)
        self.spin_punto_venta.setRange(1, 9999)
        self.spin_punto_venta.setValue(1)
        layout_fiscal.addRow("Punto de Venta Habilitado:", self.spin_punto_venta)

        self.combo_entorno = QComboBox(grupo_fiscal)
        self.combo_entorno.addItem("Homologación (Pruebas AFIP / ARCA)", ENTORNO_ARCA_HOMOLOGACION)
        self.combo_entorno.setEnabled(False)  # Fijado a homologacion por normativa de la etapa
        layout_fiscal.addRow("Entorno ARCA:", self.combo_entorno)

        diseno_scroll.addWidget(grupo_fiscal)

        # --- Grupo 2: Certificados Digitales ---
        grupo_cert = QGroupBox("2. Certificados Digitales (Autenticación WSAA)", contenedor_scroll)
        layout_cert = QFormLayout(grupo_cert)
        layout_cert.setContentsMargins(14, 14, 14, 14)
        layout_cert.setSpacing(10)

        # Certificado .crt
        contenedor_fila_cert = QWidget(grupo_cert)
        fila_cert = QHBoxLayout(contenedor_fila_cert)
        fila_cert.setContentsMargins(0, 0, 0, 0)
        fila_cert.setSpacing(8)
        self.campo_cert = QLineEdit(contenedor_fila_cert)
        self.campo_cert.setPlaceholderText("Seleccione archivo de certificado (.crt / .pem)...")
        self.boton_examinar_cert = QPushButton("Examinar...", contenedor_fila_cert)
        estilizar_boton(self.boton_examinar_cert, "secundario")
        self.boton_examinar_cert.clicked.connect(self.seleccionar_archivo_certificado)
        fila_cert.addWidget(self.campo_cert, stretch=1)
        fila_cert.addWidget(self.boton_examinar_cert)
        layout_cert.addRow("Certificado Digital (.crt):", contenedor_fila_cert)

        # Clave privada .key
        contenedor_fila_key = QWidget(grupo_cert)
        fila_key = QHBoxLayout(contenedor_fila_key)
        fila_key.setContentsMargins(0, 0, 0, 0)
        fila_key.setSpacing(8)
        self.campo_key = QLineEdit(contenedor_fila_key)
        self.campo_key.setPlaceholderText("Seleccione archivo de clave privada (.key)...")
        self.boton_examinar_key = QPushButton("Examinar...", contenedor_fila_key)
        estilizar_boton(self.boton_examinar_key, "secundario")
        self.boton_examinar_key.clicked.connect(self.seleccionar_archivo_clave_privada)
        fila_key.addWidget(self.campo_key, stretch=1)
        fila_key.addWidget(self.boton_examinar_key)
        layout_cert.addRow("Clave Privada (.key):", contenedor_fila_key)

        ayuda_cert = QLabel(
            "ℹ️  Al guardar, los archivos seleccionados se copiarán automáticamente a la carpeta segura "
            f"de datos del sistema: {obtener_directorio_datos_aplicacion() / 'certificados'}",
            grupo_cert,
        )
        ayuda_cert.setWordWrap(True)
        ayuda_cert.setStyleSheet("color: #64748B; font-size: 12px; font-style: italic;")
        layout_cert.addRow("", ayuda_cert)

        diseno_scroll.addWidget(grupo_cert)

        # --- Grupo 3: Datos Comerciales para Comprobantes ---
        grupo_comercio = QGroupBox("3. Datos del Comercio para Encabezado de Comprobantes", contenedor_scroll)
        layout_comercio = QFormLayout(grupo_comercio)
        layout_comercio.setContentsMargins(14, 14, 14, 14)
        layout_comercio.setSpacing(10)

        self.campo_razon_social = QLineEdit(grupo_comercio)
        self.campo_razon_social.setPlaceholderText("Ej: Tienda de Indumentaria S.R.L.")
        layout_comercio.addRow("Razón Social:", self.campo_razon_social)

        self.campo_nombre_fantasia = QLineEdit(grupo_comercio)
        self.campo_nombre_fantasia.setPlaceholderText("Ej: TIENDA DE INDUMENTARIA")
        layout_comercio.addRow("Nombre de Fantasía:", self.campo_nombre_fantasia)

        self.campo_domicilio = QLineEdit(grupo_comercio)
        self.campo_domicilio.setPlaceholderText("Ej: Av. Santa Fe 1234, CABA")
        layout_comercio.addRow("Domicilio Comercial:", self.campo_domicilio)

        self.combo_condicion_iva = QComboBox(grupo_comercio)
        self.combo_condicion_iva.addItems([
            "IVA Responsable Inscripto",
            "Responsable Monotributo",
            "IVA Exento",
        ])
        layout_comercio.addRow("Condición frente al IVA:", self.combo_condicion_iva)

        self.campo_leyenda_pie = QLineEdit(grupo_comercio)
        self.campo_leyenda_pie.setPlaceholderText("Ej: Gracias por su compra - Cambios dentro de los 30 días")
        layout_comercio.addRow("Leyenda al pie del ticket:", self.campo_leyenda_pie)

        diseno_scroll.addWidget(grupo_comercio)

        # --- Grupo 4: Acciones y Diagnóstico ---
        grupo_acciones = QGroupBox("4. Diagnóstico y Guardado", contenedor_scroll)
        layout_acciones = QVBoxLayout(grupo_acciones)
        layout_acciones.setContentsMargins(14, 14, 14, 14)
        layout_acciones.setSpacing(10)

        fila_botones = QHBoxLayout()
        self.boton_probar_conexion = QPushButton("🔍 Probar conexión con ARCA", grupo_acciones)
        estilizar_boton(self.boton_probar_conexion, "primario")
        self.boton_probar_conexion.clicked.connect(self.ejecutar_prueba_conexion)

        self.boton_guardar = QPushButton("💾 Guardar configuración", grupo_acciones)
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
        self.panel_diagnostico.setPlaceholderText("El resultado del diagnóstico y prueba de conexión se mostrará aquí.")
        self.panel_diagnostico.setMaximumHeight(140)
        self.panel_diagnostico.setStyleSheet(
            "background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px; "
            "font-family: monospace; font-size: 12px; padding: 6px;"
        )
        layout_acciones.addWidget(self.panel_diagnostico)

        diseno_scroll.addWidget(grupo_acciones)

        area_scroll.setWidget(contenedor_scroll)
        diseno_principal.addWidget(area_scroll)

    def cargar_datos_actuales(self) -> None:
        """Carga en los campos de la interfaz la configuración actualmente activa en el sistema."""
        cfg = self._contexto.configuracion
        if cfg is None:
            try:
                cfg = cargar_configuracion(self._contexto.ruta_env)
            except Exception as exc:
                logger.warning("No se pudo cargar la configuracion previa: %s", exc)
                return

        self.campo_cuit.setText(cfg.arca_cuit or cfg.comercio_cuit or "")
        self.spin_punto_venta.setValue(cfg.arca_punto_venta or 1)

        idx_entorno = self.combo_entorno.findData(cfg.arca_entorno)
        if idx_entorno >= 0:
            self.combo_entorno.setCurrentIndex(idx_entorno)

        self.campo_cert.setText(str(cfg.arca_ruta_certificado) if cfg.arca_ruta_certificado else "")
        self.campo_key.setText(str(cfg.arca_ruta_clave_privada) if cfg.arca_ruta_clave_privada else "")

        self.campo_razon_social.setText(cfg.comercio_razon_social)
        self.campo_nombre_fantasia.setText(cfg.comercio_nombre)
        self.campo_domicilio.setText(cfg.comercio_domicilio)

        idx_iva = self.combo_condicion_iva.findText(cfg.comercio_condicion_iva)
        if idx_iva >= 0:
            self.combo_condicion_iva.setCurrentIndex(idx_iva)

        self.campo_leyenda_pie.setText(cfg.comercio_leyenda_pie)
        self.etiqueta_estado.setVisible(False)
        self.panel_diagnostico.clear()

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

    def ejecutar_guardado_configuracion(self) -> bool:
        """Valida, copia certificados a la carpeta del sistema y persiste la configuración en .env."""
        self.ultimo_error = ""
        self.ultimo_mensaje = ""

        # Verificar permisos del actor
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

        # Copiar certificados a la carpeta segura de datos si se especificaron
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

        razon_social = self.campo_razon_social.text().strip() or "Tienda de Indumentaria S.R.L."
        nombre_fantasia = self.campo_nombre_fantasia.text().strip() or "TIENDA DE INDUMENTARIA"
        domicilio = self.campo_domicilio.text().strip() or "Local Comercial"
        condicion_iva = self.combo_condicion_iva.currentText()
        leyenda_pie = (
            self.campo_leyenda_pie.text().strip()
            or "Gracias por su compra - Cambios con etiqueta y comprobante"
        )
        entorno = self.combo_entorno.currentData() or ENTORNO_ARCA_HOMOLOGACION

        cuit_formateado = (
            f"{cuit_limpio[:2]}-{cuit_limpio[2:10]}-{cuit_limpio[10:]}"
            if len(cuit_limpio) == 11
            else cuit_limpio
        )

        nuevos_valores: dict[str, str] = {
            "ARCA_CUIT": cuit_limpio,
            "ARCA_PUNTO_VENTA": str(punto_venta),
            "ARCA_ENTORNO": entorno,
            "ARCA_RUTA_CERTIFICADO": destino_cert_str,
            "ARCA_RUTA_CLAVE_PRIVADA": destino_key_str,
            "COMERCIO_RAZON_SOCIAL": razon_social,
            "COMERCIO_NOMBRE": nombre_fantasia,
            "COMERCIO_DOMICILIO": domicilio,
            "COMERCIO_CONDICION_IVA": condicion_iva,
            "COMERCIO_LEYENDA_PIE": leyenda_pie,
            "COMERCIO_CUIT": cuit_formateado,
        }

        try:
            ruta_env_guardada = guardar_valores_env(
                nuevos_valores, ruta_env=self._contexto.ruta_env
            )
            nueva_config = cargar_configuracion(ruta_env=ruta_env_guardada, override=True)
            self._contexto.configuracion = nueva_config

            # Recargar el servicio de emision de comprobantes en tiempo de ejecucion a traves de logica.ventas
            self._contexto.gestion_ventas.reconfigurar_arca(nueva_config)

            self.ultimo_mensaje = "Configuración de ARCA y datos comerciales guardados y aplicados exitosamente."
            mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_mensaje, es_error=False)
            self.etiqueta_estado.setVisible(True)

            self.configuracion_guardada.emit(nueva_config)
            logger.info("Configuracion de ARCA guardada exitosamente en %s", ruta_env_guardada)
            return True
        except Exception as exc:
            logger.exception("Error al guardar la configuracion de ARCA")
            self.ultimo_error = f"Error al guardar configuración: {exc}"
            mostrar_mensaje_estado(self.etiqueta_estado, self.ultimo_error, es_error=True)
            self.etiqueta_estado.setVisible(True)
            return False
