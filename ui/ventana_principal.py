"""Ventana principal de la Interfaz de usuario con navegacion filtrada por rol."""

import logging

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from logica.caja import DatosJornadaCaja
from logica.usuarios import DatosUsuario, Permiso
from ui.autenticacion import DialogoInicioSesion
from ui.contexto import ContextoServiciosUI
from ui.estilos import aplicar_tema_aplicacion, estilizar_boton
from ui.pantalla_abrir_caja import PantallaAbrirCaja
from ui.pantalla_ajustar_stock import PantallaAjustarStock
from ui.pantalla_anular_venta import PantallaAnularVenta
from ui.pantalla_cambio import PantallaRealizarCambio
from ui.pantalla_cerrar_caja import PantallaCerrarCaja
from ui.pantalla_consulta_catalogo import PantallaConsultarCatalogo
from ui.pantalla_gestionar_productos import PantallaGestionarProductos
from ui.pantalla_gestionar_promociones import PantallaGestionarPromociones
from ui.pantalla_gestionar_usuarios import PantallaGestionarUsuarios
from ui.pantalla_importar_coleccion import PantallaImportarColeccion
from ui.pantalla_informes import PantallaConsultarInformes
from ui.pantalla_recepcion_mercaderia import PantallaRegistrarRecepcion
from ui.pantalla_venta import PantallaRealizarVenta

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
            "Sistema de Gestion - Tienda de Indumentaria"
        )
        self.resize(1240, 800)

        self.botones_navegacion: dict[Permiso, QPushButton] = {}
        self.pantallas_por_permiso: dict[Permiso, QWidget] = {}

        self._construir_interfaz()
        self._conectar_eventos_entre_pantallas()
        self.aplicar_permisos_navegacion()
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
        diseno_raiz.setContentsMargins(14, 12, 14, 14)
        diseno_raiz.setSpacing(12)

        # Barra superior de sesion
        barra_superior = QFrame(contenedor_central)
        barra_superior.setObjectName("barra_superior")
        fila_superior = QHBoxLayout(barra_superior)
        fila_superior.setContentsMargins(12, 6, 12, 6)

        self.etiqueta_usuario_activo = QLabel("", barra_superior)
        self.etiqueta_usuario_activo.setObjectName("etiqueta_usuario_activo")
        self.boton_cambiar_sesion = QPushButton(
            "Cambiar / Cerrar sesion", barra_superior
        )
        estilizar_boton(self.boton_cambiar_sesion, "secundario")
        self.boton_cambiar_sesion.clicked.connect(
            self.abrir_dialogo_cambio_sesion
        )

        fila_superior.addWidget(self.etiqueta_usuario_activo)
        fila_superior.addStretch(1)
        fila_superior.addWidget(self.boton_cambiar_sesion)
        diseno_raiz.addWidget(barra_superior)

        # Cuerpo principal: menu lateral + pila de pantallas
        fila_cuerpo = QHBoxLayout()
        fila_cuerpo.setSpacing(14)

        panel_menu = QFrame(contenedor_central)
        panel_menu.setObjectName("panel_menu")
        panel_menu.setFixedWidth(250)
        diseno_menu = QVBoxLayout(panel_menu)
        diseno_menu.setContentsMargins(10, 10, 10, 10)
        diseno_menu.setSpacing(6)

        etiqueta_menu = QLabel("Casos de uso", panel_menu)
        etiqueta_menu.setObjectName("titulo_menu_lateral")
        diseno_menu.addWidget(etiqueta_menu)

        self.pila_pantallas = QStackedWidget(contenedor_central)

        # Instanciar las 12 pantallas del MVP
        self.pantalla_consulta_catalogo = PantallaConsultarCatalogo(
            self._contexto, self._usuario, self
        )
        self.pantalla_abrir_caja = PantallaAbrirCaja(
            self._contexto, self._usuario, self
        )
        self.pantalla_venta = PantallaRealizarVenta(
            self._contexto, self._usuario, self
        )
        self.pantalla_cambio = PantallaRealizarCambio(
            self._contexto, self._usuario, self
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
        }

        for permiso, titulo in TITULOS_NAVEGACION:
            pantalla = mapa_pantallas[permiso]
            self.pantallas_por_permiso[permiso] = pantalla
            self.pila_pantallas.addWidget(pantalla)

            boton = QPushButton(titulo, panel_menu)
            boton.setCheckable(True)
            estilizar_boton(boton, "navegacion")
            boton.clicked.connect(
                lambda _checked=False, p=permiso: self.ir_a_caso_de_uso(p)
            )
            self.botones_navegacion[permiso] = boton
            diseno_menu.addWidget(boton)

        diseno_menu.addStretch(1)
        fila_cuerpo.addWidget(panel_menu)
        fila_cuerpo.addWidget(self.pila_pantallas, stretch=1)
        diseno_raiz.addLayout(fila_cuerpo, stretch=1)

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

    def cambiar_usuario(self, nuevo_usuario: DatosUsuario) -> None:
        """Actualiza el usuario autenticado en la ventana y en todas las pantallas."""
        self._usuario = nuevo_usuario
        for pantalla in self.pantallas_por_permiso.values():
            actualizar = getattr(pantalla, "actualizar_usuario", None)
            if callable(actualizar):
                actualizar(nuevo_usuario)

        self.aplicar_permisos_navegacion()
        if not self._contexto.gestion_usuarios.tiene_permiso(
            self._usuario, self.permiso_pantalla_actual()
        ):
            self.ir_a_caso_de_uso(Permiso.CONSULTAR_CATALOGO)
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
            f"Usuario: {self._usuario.nombre} ({self._usuario.identificador}) | "
            f"Rol: {self._usuario.rol.value.upper()}"
        )
        for permiso, boton in self.botones_navegacion.items():
            permitido = self._contexto.gestion_usuarios.tiene_permiso(
                self._usuario, permiso
            )
            boton.setVisible(permitido)
            boton.setEnabled(permitido)

    def permiso_pantalla_actual(self) -> Permiso:
        """Devuelve el Permiso asociado a la pantalla actualmente visible."""
        actual = self.pila_pantallas.currentWidget()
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

        self.pila_pantallas.setCurrentWidget(pantalla)
        for p, boton in self.botones_navegacion.items():
            boton.setChecked(p == permiso)
        return True
