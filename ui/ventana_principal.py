"""Ventana principal de la Interfaz de usuario con navegacion filtrada por rol."""

import logging

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from configuracion import (
    ENTORNO_ARCA_PRODUCCION,
    ModoBaseDatos,
    VERSION_APLICACION,
    cargar_configuracion,
)
from logica.caja import DatosJornadaCaja
from logica.usuarios import DatosUsuario, Permiso
from ui.autenticacion import DialogoInicioSesion
from ui.contexto import (
    ContextoServiciosUI,
    construir_sugerencias_catalogo,
    formatear_moneda,
)
from ui.estilos import aplicar_tema_aplicacion, estilizar_boton
from ui.pantalla_abrir_caja import PantallaAbrirCaja
from ui.pantalla_ajustar_stock import PantallaAjustarStock
from ui.pantalla_anular_venta import PantallaAnularVenta
from ui.pantalla_cambio import PantallaRealizarCambio
from ui.pantalla_cerrar_caja import PantallaCerrarCaja
from ui.pantalla_configurar_arca import PantallaConfigurarARCA
from ui.pantalla_consulta_catalogo import PantallaConsultarCatalogo
from ui.pantalla_gestionar_productos import PantallaGestionarProductos
from ui.pantalla_gestionar_promociones import PantallaGestionarPromociones
from ui.pantalla_gestionar_usuarios import PantallaGestionarUsuarios
from ui.pantalla_importar_coleccion import PantallaImportarColeccion
from ui.pantalla_informes import PantallaConsultarInformes
from ui.pantalla_recepcion_mercaderia import PantallaRegistrarRecepcion
from ui.pantalla_venta import PantallaRealizarVenta
from ui.trabajadores import ejecutar_en_segundo_plano, es_entorno_headless

logger = logging.getLogger("indumentaria.ui.ventana_principal")

TITULOS_NAVEGACION: tuple[tuple[Permiso, str], ...] = (
    (Permiso.CONSULTAR_CATALOGO, "Consultar productos y stock"),
    (Permiso.ABRIR_CAJA, "Abrir caja"),
    (Permiso.REALIZAR_VENTA, "Realizar una venta"),
    (Permiso.REALIZAR_CAMBIO, "Realizar un cambio"),
    (Permiso.CERRAR_CAJA, "Cerrar caja"),
    (Permiso.IMPORTAR_COLECCION, "Importar coleccion"),
    (Permiso.GESTIONAR_PRODUCTOS, "Gestionar productos"),
    (Permiso.REGISTRAR_RECEPCION, "Recepcion de mercaderia"),
    (Permiso.AJUSTAR_STOCK, "Ajustar stock"),
    (Permiso.ANULAR_VENTA, "Anular una venta"),
    (Permiso.GESTIONAR_PROMOCIONES, "Gestionar promociones"),
    (Permiso.CONSULTAR_INFORMES, "Informes de ventas"),
    (Permiso.GESTIONAR_USUARIOS, "Gestionar usuarios"),
    (Permiso.CONFIGURAR_ARCA, "Configuración del negocio y tickets"),
)

SECCIONES_MENU: tuple[tuple[str, tuple[tuple[Permiso, str], ...]], ...] = (
    (
        "Ventas y Caja",
        (
            (Permiso.REALIZAR_VENTA, "⚡  Realizar una venta"),
            (Permiso.REALIZAR_CAMBIO, "🔄  Realizar un cambio"),
            (Permiso.ANULAR_VENTA, "🚫  Anular una venta"),
            (Permiso.ABRIR_CAJA, "🔓  Abrir caja"),
            (Permiso.CERRAR_CAJA, "🔒  Cerrar caja"),
        ),
    ),
    (
        "Stock y Catálogo",
        (
            (Permiso.CONSULTAR_CATALOGO, "🔍  Consultar catálogo"),
            (Permiso.GESTIONAR_PRODUCTOS, "🏷️  Gestionar productos"),
            (Permiso.REGISTRAR_RECEPCION, "📥  Recepción mercadería"),
            (Permiso.AJUSTAR_STOCK, "⚖️  Ajustar stock"),
            (Permiso.IMPORTAR_COLECCION, "📂  Importar colección"),
        ),
    ),
    (
        "Administración",
        (
            (Permiso.CONSULTAR_INFORMES, "📊  Informes de ventas"),
            (Permiso.GESTIONAR_PROMOCIONES, "🎁  Gestionar promociones"),
            (Permiso.GESTIONAR_USUARIOS, "👥  Gestionar usuarios"),
            (Permiso.CONFIGURAR_ARCA, "⚙️  Configuración y Tickets"),
        ),
    ),
)


class VentanaPrincipal(QMainWindow):
    """Ventana principal que aloja una pantalla por caso de uso y filtra opciones segun el rol."""

    usuario_cambiado = Signal(object)

    def __init__(
        self,
        contexto: ContextoServiciosUI,
        usuario: DatosUsuario,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexto = contexto
        self._usuario = usuario

        aplicar_tema_aplicacion(self)
        self.setWindowTitle(
            f"Sistema de Gestion - Tienda de Indumentaria (v{VERSION_APLICACION})"
        )
        self.resize(1260, 700)
        self.setMinimumSize(1024, 600)

        self.botones_navegacion: dict[Permiso, QPushButton] = {}
        self.pantallas_por_permiso: dict[Permiso, QWidget] = {}
        self._contenedores_pila_por_permiso: dict[Permiso, QWidget] = {}
        self._secciones_navegacion: list[tuple[QLabel, list[QPushButton]]] = []
        self._catalogo_sugerencias_cache: list[str] = []
        self._version_autocompletado: int = 0
        self._version_cache_autocompletado: int = -1
        self._version_autocompletado_en_carga: int | None = None

        self._construir_interfaz()
        self._configurar_atajos_globales()
        self._conectar_eventos_entre_pantallas()
        self.aplicar_permisos_navegacion()
        self.actualizar_estado_sincronizacion()
        self._configurar_monitor_sincronizacion()
        self.ir_a_caso_de_uso(Permiso.CONSULTAR_CATALOGO)

    @property
    def usuario_actual(self) -> DatosUsuario:
        """Devuelve el usuario autenticado actualmente."""
        return self._usuario

    @property
    def permisos_visibles(self) -> set[Permiso]:
        """Devuelve el conjunto de permisos cuyos botones de navegacion estan habilitados para el rol actual."""
        return {
            permiso
            for permiso, boton in self.botones_navegacion.items()
            if not boton.isHidden() and boton.isEnabled()
        }

    def _construir_interfaz(self) -> None:
        contenedor_central = QWidget(self)
        self.setCentralWidget(contenedor_central)
        diseno_raiz = QVBoxLayout(contenedor_central)
        diseno_raiz.setContentsMargins(8, 8, 8, 8)
        diseno_raiz.setSpacing(8)

        # 1. Barra superior moderna con branding, estado de caja y ARCA
        barra_superior = QFrame(contenedor_central)
        barra_superior.setObjectName("barra_superior")
        fila_superior = QHBoxLayout(barra_superior)
        fila_superior.setContentsMargins(14, 8, 14, 8)
        fila_superior.setSpacing(12)

        # Identidad del comercio
        contenedor_marca = QWidget(barra_superior)
        layout_marca = QVBoxLayout(contenedor_marca)
        layout_marca.setContentsMargins(0, 0, 0, 0)
        layout_marca.setSpacing(1)

        etiqueta_marca = QLabel("🛍️  TIENDA DE INDUMENTARIA", contenedor_marca)
        etiqueta_marca.setObjectName("etiqueta_marca_app")
        etiqueta_subtitulo_marca = QLabel(
            "PUNTO DE VENTA & GESTIÓN", contenedor_marca
        )
        etiqueta_subtitulo_marca.setObjectName("etiqueta_subtitulo_marca")
        layout_marca.addWidget(etiqueta_marca)
        layout_marca.addWidget(etiqueta_subtitulo_marca)
        fila_superior.addWidget(contenedor_marca)

        separador = QFrame(barra_superior)
        separador.setFrameShape(QFrame.Shape.VLine)
        separador.setObjectName("separador_barra_superior")
        fila_superior.addWidget(separador)

        # Badges de estado en tiempo real (Caja y ARCA)
        self.etiqueta_estado_caja = QLabel("⚪ Caja Cerrada", barra_superior)
        self.etiqueta_estado_caja.setObjectName("etiqueta_estado_caja")
        self.etiqueta_estado_caja.setProperty("estado", "cerrada")
        self.etiqueta_estado_caja.setCursor(Qt.CursorShape.PointingHandCursor)
        self.etiqueta_estado_caja.setToolTip("Haga clic para abrir o cerrar caja")
        self.etiqueta_estado_caja.installEventFilter(self)
        fila_superior.addWidget(self.etiqueta_estado_caja)

        self.etiqueta_estado_arca = QLabel("🏛️ ARCA: Homologación", barra_superior)
        self.etiqueta_estado_arca.setObjectName("etiqueta_estado_arca")
        fila_superior.addWidget(self.etiqueta_estado_arca)

        fila_superior.addStretch(1)

        # Usuario autenticado y boton de sesion
        self.etiqueta_usuario_activo = QLabel("", barra_superior)
        self.etiqueta_usuario_activo.setObjectName("etiqueta_usuario_activo")
        fila_superior.addWidget(self.etiqueta_usuario_activo)

        self.boton_cambiar_sesion = QPushButton(
            "Cambiar sesión (F12)", barra_superior
        )
        self.boton_cambiar_sesion.setObjectName("boton_cambiar_sesion")
        estilizar_boton(self.boton_cambiar_sesion, "secundario")
        self.boton_cambiar_sesion.clicked.connect(
            self.abrir_dialogo_cambio_sesion
        )
        fila_superior.addWidget(self.boton_cambiar_sesion)

        diseno_raiz.addWidget(barra_superior)

        # 2. Cuerpo principal: menu lateral categorizado + pila de pantallas
        fila_cuerpo = QHBoxLayout()
        fila_cuerpo.setSpacing(12)

        # Panel lateral con scroll para navegacion comoda
        panel_menu = QFrame(contenedor_central)
        panel_menu.setObjectName("panel_menu")
        panel_menu.setFixedWidth(220)
        diseno_panel_menu = QVBoxLayout(panel_menu)
        diseno_panel_menu.setContentsMargins(2, 4, 2, 4)
        diseno_panel_menu.setSpacing(0)

        area_scroll = QScrollArea(panel_menu)
        area_scroll.setObjectName("area_menu_scroll")
        area_scroll.setWidgetResizable(True)
        area_scroll.setFrameShape(QFrame.Shape.NoFrame)
        area_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        contenedor_items_menu = QWidget()
        contenedor_items_menu.setObjectName("contenido_menu")
        diseno_items = QVBoxLayout(contenedor_items_menu)
        diseno_items.setContentsMargins(8, 6, 8, 6)
        diseno_items.setSpacing(4)

        self.pila_pantallas = QStackedWidget(contenedor_central)

        # Instanciar las pantallas del sistema
        self.pantalla_consulta_catalogo = PantallaConsultarCatalogo(
            self._contexto, self._usuario, self
        )
        self.pantalla_abrir_caja = PantallaAbrirCaja(
            self._contexto, self._usuario, self
        )
        self.pantalla_venta = PantallaRealizarVenta(
            self._contexto,
            self._usuario,
            self,
            cargar_autocompletado_inicial=False,
        )
        self.pantalla_cambio = PantallaRealizarCambio(
            self._contexto,
            self._usuario,
            self,
            cargar_autocompletado_inicial=False,
        )
        self.pantalla_cerrar_caja = PantallaCerrarCaja(
            self._contexto, self._usuario, self
        )
        self.pantalla_importar_coleccion = PantallaImportarColeccion(
            self._contexto, self._usuario, self
        )
        self.pantalla_gestionar_productos = PantallaGestionarProductos(
            self._contexto, self._usuario, self
        )
        self.pantalla_recepcion_mercaderia = PantallaRegistrarRecepcion(
            self._contexto, self._usuario, self
        )
        self.pantalla_ajustar_stock = PantallaAjustarStock(
            self._contexto, self._usuario, self
        )
        self.pantalla_anular_venta = PantallaAnularVenta(
            self._contexto, self._usuario, self
        )
        self.pantalla_gestionar_promociones = PantallaGestionarPromociones(
            self._contexto, self._usuario, self
        )
        self.pantalla_informes = PantallaConsultarInformes(
            self._contexto, self._usuario, self
        )
        self.pantalla_gestionar_usuarios = PantallaGestionarUsuarios(
            self._contexto, self._usuario, self
        )
        self.pantalla_configurar_arca = PantallaConfigurarARCA(
            self._contexto, self._usuario, self
        )

        mapa_pantallas: dict[Permiso, QWidget] = {
            Permiso.CONSULTAR_CATALOGO: self.pantalla_consulta_catalogo,
            Permiso.ABRIR_CAJA: self.pantalla_abrir_caja,
            Permiso.REALIZAR_VENTA: self.pantalla_venta,
            Permiso.REALIZAR_CAMBIO: self.pantalla_cambio,
            Permiso.CERRAR_CAJA: self.pantalla_cerrar_caja,
            Permiso.IMPORTAR_COLECCION: self.pantalla_importar_coleccion,
            Permiso.GESTIONAR_PRODUCTOS: self.pantalla_gestionar_productos,
            Permiso.REGISTRAR_RECEPCION: self.pantalla_recepcion_mercaderia,
            Permiso.AJUSTAR_STOCK: self.pantalla_ajustar_stock,
            Permiso.ANULAR_VENTA: self.pantalla_anular_venta,
            Permiso.GESTIONAR_PROMOCIONES: self.pantalla_gestionar_promociones,
            Permiso.CONSULTAR_INFORMES: self.pantalla_informes,
            Permiso.GESTIONAR_USUARIOS: self.pantalla_gestionar_usuarios,
            Permiso.CONFIGURAR_ARCA: self.pantalla_configurar_arca,
        }

        # Registrar cada pantalla en la pila (envuelta en QScrollArea para pantallas compactas como 1366x768)
        for permiso, _ in TITULOS_NAVEGACION:
            pantalla = mapa_pantallas[permiso]
            self.pantallas_por_permiso[permiso] = pantalla
            if isinstance(pantalla, PantallaConfigurarARCA):
                contenedor_pila: QWidget = pantalla
            else:
                scroll_pantalla = QScrollArea(self.pila_pantallas)
                scroll_pantalla.setObjectName("area_pantalla_scroll")
                scroll_pantalla.setWidgetResizable(True)
                scroll_pantalla.setFrameShape(QFrame.Shape.NoFrame)
                scroll_pantalla.setWidget(pantalla)
                contenedor_pila = scroll_pantalla
            self._contenedores_pila_por_permiso[permiso] = contenedor_pila
            self.pila_pantallas.addWidget(contenedor_pila)

        # Construir menu estructurado en 3 secciones organizadas
        for titulo_seccion, items_seccion in SECCIONES_MENU:
            etiqueta_seccion = QLabel(titulo_seccion, contenedor_items_menu)
            etiqueta_seccion.setObjectName("etiqueta_seccion_menu")
            diseno_items.addWidget(etiqueta_seccion)

            botones_del_grupo: list[QPushButton] = []
            for permiso, texto_boton in items_seccion:
                boton = QPushButton(texto_boton, contenedor_items_menu)
                boton.setCheckable(True)
                estilizar_boton(boton, "navegacion")
                boton.clicked.connect(
                    lambda _checked=False, p=permiso: self.ir_a_caso_de_uso(p)
                )
                self.botones_navegacion[permiso] = boton
                botones_del_grupo.append(boton)
                diseno_items.addWidget(boton)

            self._secciones_navegacion.append(
                (etiqueta_seccion, botones_del_grupo)
            )
            diseno_items.addSpacing(6)

        diseno_items.addStretch(1)
        area_scroll.setWidget(contenedor_items_menu)
        diseno_panel_menu.addWidget(area_scroll)

        fila_cuerpo.addWidget(panel_menu)
        fila_cuerpo.addWidget(self.pila_pantallas, stretch=1)
        diseno_raiz.addLayout(fila_cuerpo, stretch=1)

        # 3. Barra inferior de estado y atajos rapidos contextuales
        barra_inferior = QFrame(contenedor_central)
        barra_inferior.setObjectName("barra_inferior")
        fila_inferior = QHBoxLayout(barra_inferior)
        fila_inferior.setContentsMargins(14, 5, 14, 5)

        etiqueta_atajos = QLabel(
            "<b>Atajos:</b>  "
            "<span style='color:#2563EB;'>[Ctrl+1]</span> Venta  ·  "
            "<span style='color:#2563EB;'>[Ctrl+2]</span> Catálogo  ·  "
            "<span style='color:#2563EB;'>[Ctrl+3]</span> Caja  ·  "
            "<span style='color:#2563EB;'>[F12]</span> Sesión",
            barra_inferior,
        )
        etiqueta_atajos.setObjectName("etiqueta_atajos_footer")

        cfg = getattr(self._contexto, "configuracion", None)
        if cfg is None:
            try:
                cfg = cargar_configuracion(self._contexto.ruta_env)
            except Exception:
                cfg = None
        if (
            cfg is not None
            and getattr(cfg, "modo_bd", None) == ModoBaseDatos.NUBE
        ):
            texto_modo_bd = "● Modo Nube (Supabase) Activo · Base de Datos Lista"
        else:
            texto_modo_bd = "● Modo Local Activo · Base de Datos Lista"

        self.etiqueta_estado_sistema = QLabel(
            texto_modo_bd, barra_inferior
        )
        self.etiqueta_estado_sistema.setObjectName("etiqueta_estado_sistema")

        self.boton_sincronizar_nube = QPushButton(
            "↻ Sincronizar", barra_inferior
        )
        self.boton_sincronizar_nube.setObjectName("boton_sincronizar_nube")
        estilizar_boton(self.boton_sincronizar_nube, "advertencia")
        self.boton_sincronizar_nube.setVisible(False)
        self.boton_sincronizar_nube.clicked.connect(
            self._disparar_sincronizacion_nube
        )

        self.etiqueta_version = QLabel(
            f"v{VERSION_APLICACION}", barra_inferior
        )
        self.etiqueta_version.setObjectName("etiqueta_version_app")
        self.etiqueta_version.setStyleSheet(
            "color: #64748B; font-size: 11px; font-weight: 700; padding: 0px 6px;"
        )

        fila_inferior.addWidget(etiqueta_atajos)
        fila_inferior.addStretch(1)
        fila_inferior.addWidget(self.etiqueta_estado_sistema)
        fila_inferior.addWidget(self.boton_sincronizar_nube)
        fila_inferior.addWidget(self.etiqueta_version)
        diseno_raiz.addWidget(barra_inferior)

    def _configurar_atajos_globales(self) -> None:
        """Registra atajos rapidos globales para navegar sin usar el mouse."""
        self.atajo_global_venta = QShortcut(QKeySequence("Ctrl+1"), self)
        self.atajo_global_venta.activated.connect(
            lambda: self.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA)
        )

        self.atajo_global_catalogo = QShortcut(QKeySequence("Ctrl+2"), self)
        self.atajo_global_catalogo.activated.connect(
            lambda: self.ir_a_caso_de_uso(Permiso.CONSULTAR_CATALOGO)
        )

        self.atajo_global_caja = QShortcut(QKeySequence("Ctrl+3"), self)
        self.atajo_global_caja.activated.connect(self._atajo_caja_rapido)

        self.atajo_global_sesion = QShortcut(QKeySequence(Qt.Key.Key_F12), self)
        self.atajo_global_sesion.activated.connect(
            self.abrir_dialogo_cambio_sesion
        )

    def _atajo_caja_rapido(self) -> None:
        """Navega a Abrir Caja o Cerrar Caja segun el estado actual de la caja."""
        try:
            jornada = self._contexto.gestion_caja.obtener_jornada_abierta(
                actor_id=self._usuario.id
            )
        except Exception:
            jornada = None

        if jornada is not None and getattr(jornada, "abierta", False):
            if not self.ir_a_caso_de_uso(Permiso.CERRAR_CAJA):
                self.ir_a_caso_de_uso(Permiso.ABRIR_CAJA)
        else:
            if not self.ir_a_caso_de_uso(Permiso.ABRIR_CAJA):
                self.ir_a_caso_de_uso(Permiso.CERRAR_CAJA)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Atajo al hacer clic sobre el badge de caja en la barra superior."""
        if (
            watched is self.etiqueta_estado_caja
            and event.type() == QEvent.Type.MouseButtonPress
        ):
            self._atajo_caja_rapido()
            return True
        return super().eventFilter(watched, event)

    def _conectar_eventos_entre_pantallas(self) -> None:
        """Conecta desvio de stock 0 en venta con Ajustar stock y registro de jornadas con Informes."""
        self.pantalla_venta.solicitar_ir_a_ajustar_stock.connect(
            self._ir_a_ajuste_stock_desde_venta
        )
        self.pantalla_ajustar_stock.retomar_venta_tras_ajuste.connect(
            self._retomar_venta_tras_ajuste_stock
        )
        self.pantalla_abrir_caja.caja_abierta.connect(
            self._al_actualizar_jornada_caja
        )
        self.pantalla_cerrar_caja.caja_cerrada.connect(
            self._al_actualizar_jornada_caja
        )
        self.pantalla_gestionar_promociones.promociones_actualizadas.connect(
            self._al_actualizar_promociones
        )
        self.pantalla_configurar_arca.configuracion_guardada.connect(
            self._al_guardar_configuracion_arca
        )
        self.pantalla_gestionar_productos.catalogo_actualizado.connect(
            self._al_actualizar_catalogo_o_stock
        )
        self.pantalla_importar_coleccion.coleccion_importada.connect(
            self._al_actualizar_catalogo_o_stock
        )
        self.pantalla_recepcion_mercaderia.recepcion_registrada.connect(
            self._al_actualizar_catalogo_o_stock
        )
        self.pantalla_ajustar_stock.ajuste_registrado.connect(
            self._al_actualizar_catalogo_o_stock
        )
        self.pantalla_venta.venta_confirmada.connect(
            self._al_actualizar_catalogo_o_stock
        )
        self.pantalla_cambio.cambio_confirmado.connect(
            self._al_actualizar_catalogo_o_stock
        )
        self.pantalla_anular_venta.venta_anulada.connect(
            self._al_actualizar_catalogo_o_stock
        )

    def _al_actualizar_catalogo_o_stock(self, _evento: object) -> None:
        self._version_autocompletado += 1
        self.pantalla_venta.marcar_autocompletado_desactualizado()
        self.pantalla_cambio.marcar_autocompletado_desactualizado()
        self.actualizar_estado_sincronizacion()

    def _aplicar_cache_autocompletado(
        self,
        sugerencias: list[str],
        version_solicitada: int,
    ) -> None:
        if self._version_autocompletado_en_carga == version_solicitada:
            self._version_autocompletado_en_carga = None
        if version_solicitada != self._version_autocompletado:
            return
        self._catalogo_sugerencias_cache = sugerencias
        self._version_cache_autocompletado = version_solicitada
        self.pantalla_venta.aplicar_sugerencias_autocompletado(sugerencias)
        self.pantalla_cambio.aplicar_sugerencias_autocompletado(sugerencias)

    def _refrescar_autocompletado_compartido(self) -> None:
        """Recarga una sola vez el autocompletado compartido (diferido en segundo plano en GUI)."""
        version_actual = self._version_autocompletado
        if self._version_cache_autocompletado == version_actual:
            self.pantalla_venta.aplicar_sugerencias_autocompletado(
                self._catalogo_sugerencias_cache
            )
            self.pantalla_cambio.aplicar_sugerencias_autocompletado(
                self._catalogo_sugerencias_cache
            )
            return

        if self._version_autocompletado_en_carga == version_actual:
            return

        catalogo = self._contexto.gestion_catalogo
        actor_id = self._usuario.id

        def _cargar() -> list[str]:
            return construir_sugerencias_catalogo(catalogo, actor_id)

        def _al_fallar(exc: Exception) -> None:
            if self._version_autocompletado_en_carga == version_actual:
                self._version_autocompletado_en_carga = None
            logger.debug(
                "No se pudo actualizar el autocompletado del catalogo: %s", exc
            )

        self._version_autocompletado_en_carga = version_actual
        ejecutar_en_segundo_plano(
            _cargar,
            al_exito=lambda lista: self._aplicar_cache_autocompletado(
                lista, version_actual
            ),
            al_error=_al_fallar,
            mostrar_espera=False,
        )

    def _al_guardar_configuracion_arca(self, _configuracion: object) -> None:
        self.actualizar_estado_arca()

    def _al_actualizar_promociones(self, _promocion: object) -> None:
        self.pantalla_venta.cargar_promociones_vigentes()
        self.pantalla_cambio.cargar_promociones_vigentes()

    def _ir_a_ajuste_stock_desde_venta(self, codigo_producto: str) -> None:
        if self.ir_a_caso_de_uso(Permiso.AJUSTAR_STOCK):
            self.pantalla_ajustar_stock.preparar_ajuste_desde_venta(
                codigo_producto
            )

    def _retomar_venta_tras_ajuste_stock(self, codigo_producto: str) -> None:
        if self.ir_a_caso_de_uso(Permiso.REALIZAR_VENTA):
            self.pantalla_venta.campo_codigo_producto.setText(codigo_producto)
            self.pantalla_venta.campo_codigo_producto.setFocus()

    def _al_actualizar_jornada_caja(self, jornada: DatosJornadaCaja) -> None:
        self.pantalla_informes.registrar_jornada_conocida(jornada.id)
        self.actualizar_estado_caja()
        self.actualizar_estado_arca()
        self.actualizar_estado_sincronizacion()

    def _configurar_monitor_sincronizacion(self) -> None:
        """Inicia un temporizador liviano en modo nube para reflejar conectividad y cola pendiente."""
        self._timer_sincronizacion = QTimer(self)
        self._timer_sincronizacion.setInterval(30_000)
        self._timer_sincronizacion.timeout.connect(
            self.actualizar_estado_sincronizacion
        )
        cfg = getattr(self._contexto, "configuracion", None)
        if (
            not es_entorno_headless()
            and self._contexto.persistencia is not None
            and cfg is not None
            and getattr(cfg, "modo_bd", None) == ModoBaseDatos.NUBE
        ):
            self._timer_sincronizacion.start()

    def actualizar_estado_sincronizacion(self) -> None:
        """Actualiza el indicador inferior de modo local/nube y pendientes en cola_sincronizacion."""
        persistencia = getattr(self._contexto, "persistencia", None)
        obtener_estado = getattr(
            persistencia, "obtener_estado_sincronizacion", None
        )
        if not callable(obtener_estado):
            return

        try:
            estado = obtener_estado()
        except Exception:
            logger.debug(
                "No se pudo consultar el estado de sincronizacion.", exc_info=True
            )
            return

        if estado.modo != ModoBaseDatos.NUBE:
            self.etiqueta_estado_sistema.setText(
                "● Modo Local Activo · Base de Datos Lista"
            )
            self.etiqueta_estado_sistema.setProperty("estado", "ok")
            self.boton_sincronizar_nube.setVisible(False)
        else:
            pendientes_totales = (
                estado.pendientes_cola + estado.pendientes_replica_local
            )
            if estado.nube_conectada and pendientes_totales == 0:
                self.etiqueta_estado_sistema.setText(
                    "● Modo Nube (Supabase) Conectado · Sincronizado"
                )
                self.etiqueta_estado_sistema.setProperty("estado", "ok")
                self.boton_sincronizar_nube.setVisible(False)
            elif estado.nube_conectada:
                self.etiqueta_estado_sistema.setText(
                    f"⚠ Modo Nube Conectado · {pendientes_totales} operación(es) pendiente(s)"
                )
                self.etiqueta_estado_sistema.setProperty("estado", "advertencia")
                self.boton_sincronizar_nube.setVisible(True)
            else:
                sufijo = (
                    f" · {estado.pendientes_cola} en cola local"
                    if estado.pendientes_cola > 0
                    else " · Respaldo local activo"
                )
                self.etiqueta_estado_sistema.setText(
                    f"⚠ Modo Nube: Sin conexión{sufijo}"
                )
                self.etiqueta_estado_sistema.setProperty("estado", "error")
                self.boton_sincronizar_nube.setVisible(True)

        estilo = self.etiqueta_estado_sistema.style()
        if estilo is not None:
            estilo.unpolish(self.etiqueta_estado_sistema)
            estilo.polish(self.etiqueta_estado_sistema)

    def _disparar_sincronizacion_nube(self) -> None:
        """Intenta sincronizar la cola local hacia Supabase y reintentar replicas locales en segundo plano."""
        persistencia = getattr(self._contexto, "persistencia", None)
        if persistencia is None:
            return

        def _tarea_sync() -> int:
            sincronizados = int(persistencia.sincronizar_pendientes())
            reintentar = getattr(persistencia, "reintentar_replica_local", None)
            if callable(reintentar):
                reintentar()
            return sincronizados

        ejecutar_en_segundo_plano(
            _tarea_sync,
            al_exito=lambda _n: self.actualizar_estado_sincronizacion(),
            al_error=lambda _exc: self.actualizar_estado_sincronizacion(),
            controles_a_deshabilitar=(self.boton_sincronizar_nube,),
            mensaje_progreso="Sincronizando con la nube...",
            etiqueta_estado=self.etiqueta_estado_sistema,
        )

    def actualizar_estado_caja(self) -> None:
        """Consulta el estado de la jornada de caja y actualiza el badge informativo en la cabecera."""
        try:
            jornada = self._contexto.gestion_caja.obtener_jornada_abierta(
                actor_id=self._usuario.id
            )
        except Exception:
            jornada = None

        if jornada is not None and getattr(jornada, "abierta", False):
            monto = formatear_moneda(jornada.monto_inicial_efectivo)
            self.etiqueta_estado_caja.setText(f"🟢 Caja Abierta ({monto})")
            self.etiqueta_estado_caja.setProperty("estado", "abierta")
        else:
            self.etiqueta_estado_caja.setText("⚪ Caja Cerrada")
            self.etiqueta_estado_caja.setProperty("estado", "cerrada")

        estilo = self.etiqueta_estado_caja.style()
        if estilo is not None:
            estilo.unpolish(self.etiqueta_estado_caja)
            estilo.polish(self.etiqueta_estado_caja)

    def actualizar_estado_arca(self) -> None:
        """Actualiza el badge indicativo de estado de ARCA en la barra superior."""
        cfg = getattr(self._contexto, "configuracion", None)
        if cfg is None:
            try:
                cfg = cargar_configuracion(self._contexto.ruta_env)
            except Exception:
                cfg = None

        if (
            cfg is not None
            and cfg.arca_cuit
            and cfg.arca_ruta_certificado
            and cfg.arca_ruta_certificado.is_file()
            and cfg.arca_ruta_clave_privada
            and cfg.arca_ruta_clave_privada.is_file()
        ):
            pto_vta = cfg.arca_punto_venta or 1
            etiqueta_entorno = (
                "Producción"
                if cfg.arca_entorno == ENTORNO_ARCA_PRODUCCION
                else "Homologación"
            )
            self.etiqueta_estado_arca.setText(
                f"🏛️ ARCA: {etiqueta_entorno} (Pto. {pto_vta})"
            )
            self.etiqueta_estado_arca.setProperty("estado", "ok")
        elif (
            cfg is not None
            and cfg.arca_entorno == ENTORNO_ARCA_PRODUCCION
        ):
            self.etiqueta_estado_arca.setText(
                "⚠️ ARCA: Producción (Certificados faltantes)"
            )
            self.etiqueta_estado_arca.setProperty("estado", "error")
        else:
            self.etiqueta_estado_arca.setText(
                "🏛️ ARCA: Homologación (Modo Simulado)"
            )
            self.etiqueta_estado_arca.setProperty("estado", "ok")

        estilo = self.etiqueta_estado_arca.style()
        if estilo is not None:
            estilo.unpolish(self.etiqueta_estado_arca)
            estilo.polish(self.etiqueta_estado_arca)

    def cambiar_usuario(self, nuevo_usuario: DatosUsuario) -> None:
        """Actualiza el usuario autenticado en la ventana y en todas las pantallas."""
        self._usuario = nuevo_usuario
        self._version_autocompletado += 1
        self._version_cache_autocompletado = -1
        for pantalla in self.pantallas_por_permiso.values():
            actualizar = getattr(pantalla, "actualizar_usuario", None)
            if callable(actualizar):
                actualizar(nuevo_usuario)

        self.aplicar_permisos_navegacion()
        if not self._contexto.gestion_usuarios.tiene_permiso(
            self._usuario, self.permiso_pantalla_actual()
        ):
            self.ir_a_caso_de_uso(Permiso.CONSULTAR_CATALOGO)
        else:
            self._refrescar_pantalla_al_navegar(self.permiso_pantalla_actual())
        self.usuario_cambiado.emit(nuevo_usuario)

    def abrir_dialogo_cambio_sesion(self) -> DatosUsuario | None:
        """Abre el dialogo de inicio de sesion para cambiar de usuario."""
        dialogo = DialogoInicioSesion(self._contexto.gestion_usuarios, self)
        if (
            dialogo.exec() == DialogoInicioSesion.DialogCode.Accepted
            and dialogo.usuario_autenticado is not None
        ):
            self.cambiar_usuario(dialogo.usuario_autenticado)
            return dialogo.usuario_autenticado
        return None

    def aplicar_permisos_navegacion(self) -> None:
        """Muestra u oculta las opciones de navegacion consultando GestionUsuarios.tiene_permiso."""
        self.etiqueta_usuario_activo.setText(
            f"👤  {self._usuario.nombre} ({self._usuario.identificador})  ·  "
            f"{self._usuario.rol.value.upper()}"
        )
        for permiso, boton in self.botones_navegacion.items():
            permitido = self._contexto.gestion_usuarios.tiene_permiso(
                self._usuario, permiso
            )
            boton.setVisible(permitido)
            boton.setEnabled(permitido)

        # Ocultar encabezados de seccion si ningun boton del grupo esta visible para el rol
        for seccion_label, botones in self._secciones_navegacion:
            visible = any(not b.isHidden() for b in botones)
            seccion_label.setVisible(visible)

        self.actualizar_estado_caja()
        self.actualizar_estado_arca()

    def permiso_pantalla_actual(self) -> Permiso:
        """Devuelve el Permiso asociado a la pantalla actualmente visible."""
        actual = self.pila_pantallas.currentWidget()
        for permiso, contenedor in self._contenedores_pila_por_permiso.items():
            if contenedor is actual:
                return permiso
        for permiso, pantalla in self.pantallas_por_permiso.items():
            if pantalla is actual:
                return permiso
        return Permiso.CONSULTAR_CATALOGO

    def ir_a_caso_de_uso(self, permiso: Permiso) -> bool:
        """Cambia la pantalla activa si el usuario autenticado tiene el permiso correspondiente."""
        if not self._contexto.gestion_usuarios.tiene_permiso(
            self._usuario, permiso
        ):
            logger.warning(
                "Navegacion bloqueada en UI: '%s' no posee permiso '%s'.",
                self._usuario.identificador,
                permiso.value,
            )
            return False

        pantalla = self.pantallas_por_permiso.get(permiso)
        if pantalla is None:
            return False

        contenedor = self._contenedores_pila_por_permiso.get(permiso, pantalla)
        self.pila_pantallas.setCurrentWidget(contenedor)
        for p, boton in self.botones_navegacion.items():
            boton.setChecked(p == permiso)
        self._refrescar_pantalla_al_navegar(permiso)
        return True

    def _refrescar_pantalla_al_navegar(self, permiso: Permiso) -> None:
        """Sincroniza el estado y listados de la pantalla activa al navegar hacia ella."""
        try:
            if permiso == Permiso.CONSULTAR_CATALOGO:
                self.pantalla_consulta_catalogo.buscar_productos()
            elif permiso == Permiso.GESTIONAR_PRODUCTOS:
                self.pantalla_gestionar_productos.cargar_catalogo()
            elif permiso == Permiso.GESTIONAR_USUARIOS:
                self.pantalla_gestionar_usuarios.cargar_usuarios()
            elif permiso == Permiso.GESTIONAR_PROMOCIONES:
                self.pantalla_gestionar_promociones.cargar_promociones()
            elif permiso == Permiso.ABRIR_CAJA:
                self.pantalla_abrir_caja.refrescar_estado_caja()
            elif permiso == Permiso.CERRAR_CAJA:
                jornada = self._contexto.gestion_caja.obtener_jornada_abierta(
                    actor_id=self._usuario.id
                )
                if jornada is not None and getattr(jornada, "abierta", False):
                    self.pantalla_cerrar_caja.configurar_estado_caja(True)
                    self.pantalla_cerrar_caja.cargar_esperado_arqueo()
                else:
                    self.pantalla_cerrar_caja.configurar_estado_caja(False)
            elif permiso == Permiso.REALIZAR_VENTA:
                self.pantalla_venta.cargar_promociones_vigentes()
                self._refrescar_autocompletado_compartido()
            elif permiso == Permiso.REALIZAR_CAMBIO:
                self.pantalla_cambio.cargar_promociones_vigentes()
                self._refrescar_autocompletado_compartido()
        except Exception:
            logger.debug(
                "No se pudo refrescar automaticamente la pantalla '%s'.",
                permiso.value,
                exc_info=True,
            )
