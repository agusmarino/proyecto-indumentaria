"""Componente de Interfaz de usuario (PySide6)."""

from ui.autenticacion import DialogoInicioSesion
from ui.estilos import (
    HOJA_ESTILOS_CLARA,
    aplicar_tema_aplicacion,
    estilizar_boton,
    estilizar_tabla,
    estilizar_titulo_pantalla,
    mostrar_mensaje_estado,
)
from ui.contexto import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    DOC_TIPO_CUIT,
    DOC_TIPO_DNI,
    ETIQUETAS_MEDIO_PAGO,
    ETIQUETAS_TIPO_COMPROBANTE,
    ETIQUETAS_TIPO_MOVIMIENTO,
    ContextoServiciosUI,
    configurar_autocompletado_catalogo,
    construir_sugerencias_catalogo,
    crear_dialogo_confirmacion,
    etiqueta_medio_pago,
    extraer_codigo_de_sugerencia,
    formatear_fecha_hora,
    formatear_moneda,
    formatear_sugerencia_producto,
    normalizar_codigo_lector,
    parsear_decimal,
    parsear_entero,
    parsear_uuid,
    resolver_codigo_desde_entrada_catalogo,
    solicitar_confirmacion_accion,
)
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
    "HOJA_ESTILOS_CLARA",
    "PantallaAbrirCaja",
    "PantallaAjustarStock",
    "PantallaAnularVenta",
    "PantallaCerrarCaja",
    "PantallaConfigurarARCA",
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
    "aplicar_tema_aplicacion",
    "configurar_autocompletado_catalogo",
    "construir_sugerencias_catalogo",
    "crear_dialogo_confirmacion",
    "estilizar_boton",
    "estilizar_tabla",
    "estilizar_titulo_pantalla",
    "etiqueta_medio_pago",
    "extraer_codigo_de_sugerencia",
    "formatear_fecha_hora",
    "formatear_moneda",
    "formatear_sugerencia_producto",
    "mostrar_mensaje_estado",
    "normalizar_codigo_lector",
    "parsear_decimal",
    "parsear_entero",
    "parsear_uuid",
    "resolver_codigo_desde_entrada_catalogo",
    "solicitar_confirmacion_accion",
]
