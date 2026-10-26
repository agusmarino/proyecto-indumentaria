"""Componente de Interfaz de usuario (PySide6)."""

from ui.autenticacion import DialogoInicioSesion
from ui.contexto import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    DOC_TIPO_CUIT,
    DOC_TIPO_DNI,
    ETIQUETAS_MEDIO_PAGO,
    ETIQUETAS_TIPO_COMPROBANTE,
    ETIQUETAS_TIPO_MOVIMIENTO,
    ContextoServiciosUI,
    etiqueta_medio_pago,
    formatear_fecha_hora,
    formatear_moneda,
    normalizar_codigo_lector,
    parsear_decimal,
    parsear_entero,
    parsear_uuid,
)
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
from ui.ventana_principal import TITULOS_NAVEGACION, VentanaPrincipal

__all__ = [
    "ContextoServiciosUI",
    "DOC_TIPO_CONSUMIDOR_FINAL",
    "DOC_TIPO_CUIT",
    "DOC_TIPO_DNI",
    "DialogoInicioSesion",
    "ETIQUETAS_MEDIO_PAGO",
    "ETIQUETAS_TIPO_COMPROBANTE",
    "ETIQUETAS_TIPO_MOVIMIENTO",
    "PantallaAbrirCaja",
    "PantallaAjustarStock",
    "PantallaAnularVenta",
    "PantallaCerrarCaja",
    "PantallaConsultarCatalogo",
    "PantallaConsultarInformes",
    "PantallaGestionarProductos",
    "PantallaGestionarPromociones",
    "PantallaGestionarUsuarios",
    "PantallaImportarColeccion",
    "PantallaRealizarCambio",
    "PantallaRealizarVenta",
    "PantallaRegistrarRecepcion",
    "TITULOS_NAVEGACION",
    "VentanaPrincipal",
    "etiqueta_medio_pago",
    "formatear_fecha_hora",
    "formatear_moneda",
    "normalizar_codigo_lector",
    "parsear_decimal",
    "parsear_entero",
    "parsear_uuid",
]
