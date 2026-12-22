"""Sistema de diseno y hoja de estilos QSS (Paleta Clara Moderna) para la interfaz PySide6."""

from typing import Literal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFormLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QWidget,
)

VarianteBoton = Literal[
    "primario",
    "exito",
    "peligro",
    "advertencia",
    "secundario",
    "navegacion",
]

HOJA_ESTILOS_CLARA: str = """
/* ==========================================================================
   PALETA CLARA MODERNA - SISTEMA DE INDUMENTARIA
   ========================================================================== */

QWidget {
    background-color: #F1F5F9;
    color: #0F172A;
    font-family: "Segoe UI", "Inter", "SF Pro Display", "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog {
    background-color: #F1F5F9;
}

/* --- Etiquetas generales --- */
QLabel {
    background-color: transparent;
    color: #1E293B;
    font-size: 13px;
}

QLabel[rol="titulo_pantalla"] {
    color: #0F172A;
    font-size: 20px;
    font-weight: 700;
    padding: 2px 0px 6px 0px;
}

QLabel[rol="subtitulo_atajos"] {
    background-color: #E2E8F0;
    color: #334155;
    font-size: 12px;
    font-weight: 600;
    padding: 6px 12px;
    border-radius: 8px;
}

QLabel[rol="banner_totales"] {
    background-color: #EFF6FF;
    color: #1E3A8A;
    border: 1.5px solid #93C5FD;
    border-radius: 10px;
    padding: 8px 12px;
    font-size: 14px;
    font-weight: 700;
}

QLabel[rol="badge_saldo"] {
    background-color: #ECFDF5;
    color: #065F46;
    border: 1.5px solid #6EE7B7;
    border-radius: 8px;
    padding: 5px 10px;
    min-height: 22px;
    font-size: 13px;
    font-weight: 700;
}

/* --- Barra superior y Menu lateral --- */
QFrame#barra_superior {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    padding: 8px 16px;
}

QLabel#etiqueta_marca_app {
    color: #0F172A;
    font-size: 14px;
    font-weight: 800;
    letter-spacing: 0.5px;
}

QLabel#etiqueta_subtitulo_marca {
    color: #64748B;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.8px;
}

QFrame#separador_barra_superior {
    color: #CBD5E1;
    background-color: #E2E8F0;
    width: 1px;
    margin: 2px 10px;
}

QLabel#etiqueta_estado_caja {
    border-radius: 8px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 700;
}

QLabel#etiqueta_estado_caja[estado="abierta"] {
    background-color: #ECFDF5;
    color: #065F46;
    border: 1.5px solid #6EE7B7;
}

QLabel#etiqueta_estado_caja[estado="cerrada"] {
    background-color: #F8FAFC;
    color: #64748B;
    border: 1.5px solid #CBD5E1;
}

QLabel#etiqueta_estado_arca {
    background-color: #EEF2FF;
    color: #3730A3;
    border: 1.5px solid #C7D2FE;
    border-radius: 8px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 700;
}

QLabel#etiqueta_estado_arca[estado="error"] {
    background-color: #FEF2F2;
    color: #B91C1C;
    border: 1.5px solid #FCA5A5;
}

QLabel#etiqueta_usuario_activo {
    background-color: #F8FAFC;
    color: #1E293B;
    border: 1.5px solid #CBD5E1;
    border-radius: 8px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 700;
}

QFrame#panel_menu {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 14px;
    padding: 4px;
}

QScrollArea#area_menu_scroll, QScrollArea#area_pantalla_scroll {
    background-color: transparent;
    border: none;
}

QWidget#contenido_menu {
    background-color: transparent;
}

QLabel#titulo_menu_lateral, QLabel[rol="seccion_menu"], QLabel.etiqueta_seccion_menu {
    color: #64748B;
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.8px;
    text-transform: uppercase;
    padding: 10px 8px 4px 8px;
}

/* --- Barra inferior / Pie de pagina --- */
QFrame#barra_inferior {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 6px 16px;
}

QLabel#etiqueta_atajos_footer {
    color: #475569;
    font-size: 12px;
}

QLabel#etiqueta_estado_sistema {
    color: #16A34A;
    font-size: 12px;
    font-weight: 700;
}

QLabel#etiqueta_estado_sistema[estado="advertencia"] {
    color: #B45309;
}

QLabel#etiqueta_estado_sistema[estado="error"] {
    color: #B91C1C;
}

/* --- Tarjetas / Grupos (QGroupBox) --- */
QGroupBox {
    background-color: #FFFFFF;
    border: 1.5px solid #E2E8F0;
    border-radius: 12px;
    margin-top: 12px;
    padding: 18px 12px 10px 12px;
    font-size: 13px;
    font-weight: 700;
    color: #1E293B;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 14px;
    padding: 2px 10px;
    background-color: #EFF6FF;
    color: #1D4ED8;
    border: 1px solid #BFDBFE;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 700;
}

/* --- Campos de entrada (QLineEdit, QComboBox, QSpinBox, QDateEdit) --- */
QLineEdit, QComboBox, QSpinBox, QDateEdit {
    background-color: #F8FAFC;
    color: #0F172A;
    border: 1.5px solid #CBD5E1;
    border-radius: 8px;
    padding: 5px 10px;
    min-height: 22px;
    font-size: 13px;
    selection-background-color: #2563EB;
    selection-color: #FFFFFF;
}

QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDateEdit:hover {
    border-color: #94A3B8;
    background-color: #FFFFFF;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus {
    border: 2px solid #2563EB;
    background-color: #FFFFFF;
}

QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDateEdit:disabled {
    background-color: #E2E8F0;
    color: #64748B;
    border-color: #CBD5E1;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border-left: 1px solid #CBD5E1;
    border-top-right-radius: 7px;
    border-bottom-right-radius: 7px;
    background-color: transparent;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    selection-background-color: #DBEAFE;
    selection-color: #1E3A8A;
    padding: 4px;
}

/* --- Casillas de verificacion (QCheckBox) --- */
QCheckBox {
    background-color: transparent;
    color: #1E293B;
    font-size: 13px;
    font-weight: 600;
    spacing: 8px;
    padding: 4px;
}

QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border: 1.5px solid #94A3B8;
    border-radius: 5px;
    background-color: #FFFFFF;
}

QCheckBox::indicator:hover {
    border-color: #2563EB;
}

QCheckBox::indicator:checked {
    background-color: #2563EB;
    border-color: #1D4ED8;
}

/* --- Botones grandes y redondeados (QPushButton) --- */
QPushButton {
    background-color: #2563EB;
    color: #FFFFFF;
    border: none;
    border-radius: 10px;
    padding: 6px 14px;
    min-height: 20px;
    font-size: 13px;
    font-weight: 700;
}

QPushButton:hover {
    background-color: #1D4ED8;
}

QPushButton:pressed {
    background-color: #1E40AF;
}

QPushButton:disabled {
    background-color: #CBD5E1;
    color: #64748B;
}

/* Variante: Primario (Azul) */
QPushButton[variante="primario"] {
    background-color: #2563EB;
    color: #FFFFFF;
}
QPushButton[variante="primario"]:hover {
    background-color: #1D4ED8;
}
QPushButton[variante="primario"]:pressed {
    background-color: #1E40AF;
}

/* Variante: Exito / Confirmacion (Verde Esmeralda) */
QPushButton[variante="exito"] {
    background-color: #16A34A;
    color: #FFFFFF;
}
QPushButton[variante="exito"]:hover {
    background-color: #15803D;
}
QPushButton[variante="exito"]:pressed {
    background-color: #166534;
}

/* Variante: Peligro / Cancelacion / Anulacion (Rojo Coral) */
QPushButton[variante="peligro"] {
    background-color: #DC2626;
    color: #FFFFFF;
}
QPushButton[variante="peligro"]:hover {
    background-color: #B91C1C;
}
QPushButton[variante="peligro"]:pressed {
    background-color: #991B1B;
}

/* Variante: Advertencia / Contingencia (Ambar / Naranja) */
QPushButton[variante="advertencia"] {
    background-color: #D97706;
    color: #FFFFFF;
}
QPushButton[variante="advertencia"]:hover {
    background-color: #B45309;
}
QPushButton[variante="advertencia"]:pressed {
    background-color: #92400E;
}

/* Variante: Secundario / Neutro (Gris Pizarra Suave) */
QPushButton[variante="secundario"] {
    background-color: #E2E8F0;
    color: #1E293B;
    border: 1px solid #CBD5E1;
}
QPushButton[variante="secundario"]:hover {
    background-color: #CBD5E1;
    color: #0F172A;
}
QPushButton[variante="secundario"]:pressed {
    background-color: #94A3B8;
}

/* Variante: Navegacion en menu lateral (Pildora seleccionable) */
QPushButton[variante="navegacion"] {
    background-color: transparent;
    color: #334155;
    border: 1px solid transparent;
    border-left: 3px solid transparent;
    border-radius: 8px;
    padding: 8px 12px;
    min-height: 20px;
    text-align: left;
    font-size: 13px;
    font-weight: 600;
}
QPushButton[variante="navegacion"]:hover {
    background-color: #F1F5F9;
    color: #1E293B;
    border-color: #E2E8F0;
    border-left: 3px solid #94A3B8;
}
QPushButton[variante="navegacion"]:checked {
    background-color: #EFF6FF;
    color: #1D4ED8;
    border: 1px solid #BFDBFE;
    border-left: 4px solid #2563EB;
    font-weight: 700;
}

/* --- Tablas modernas (QTableWidget) --- */
QTableWidget {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    color: #0F172A;
    border: 1.5px solid #E2E8F0;
    border-radius: 10px;
    gridline-color: #E2E8F0;
    selection-background-color: #DBEAFE;
    selection-color: #1E3A8A;
    font-size: 13px;
}

QTableWidget::item {
    padding: 6px 10px;
}

QTableWidget::item:selected {
    background-color: #DBEAFE;
    color: #1E3A8A;
    font-weight: 600;
}

QHeaderView::section {
    background-color: #F1F5F9;
    color: #334155;
    font-size: 12px;
    font-weight: 700;
    padding: 8px 10px;
    border: none;
    border-bottom: 2px solid #CBD5E1;
    border-right: 1px solid #E2E8F0;
}

/* --- Pestanas (QTabWidget) --- */
QTabWidget::pane {
    background-color: #FFFFFF;
    border: 1.5px solid #E2E8F0;
    border-radius: 12px;
    padding: 10px;
    top: -1px;
}

QTabBar::tab {
    background-color: #E2E8F0;
    color: #475569;
    border: 1px solid #CBD5E1;
    border-bottom: none;
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    padding: 9px 18px;
    margin-right: 4px;
    font-size: 13px;
    font-weight: 700;
}

QTabBar::tab:hover {
    background-color: #DBEAFE;
    color: #1D4ED8;
}

QTabBar::tab:selected {
    background-color: #2563EB;
    color: #FFFFFF;
    border-color: #1D4ED8;
}

/* --- Barras de desplazamiento (QScrollBar) --- */
QScrollBar:vertical {
    background: #F1F5F9;
    width: 10px;
    margin: 2px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #94A3B8;
    min-height: 24px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #64748B;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""

ESTILO_MENSAJE_ERROR: str = (
    "background-color: #FEF2F2; "
    "color: #B91C1C; "
    "border: 1.5px solid #FCA5A5; "
    "border-radius: 8px; "
    "padding: 8px 12px; "
    "font-weight: 700;"
)

ESTILO_MENSAJE_EXITO: str = (
    "background-color: #F0FDF4; "
    "color: #15803D; "
    "border: 1.5px solid #86EFAC; "
    "border-radius: 8px; "
    "padding: 8px 12px; "
    "font-weight: 700;"
)

ESTILO_MENSAJE_ADVERTENCIA: str = (
    "background-color: #FFFBEB; "
    "color: #92400E; "
    "border: 1.5px solid #FCD34D; "
    "border-radius: 8px; "
    "padding: 8px 12px; "
    "font-weight: 700;"
)


def aplicar_tema_aplicacion(destino: QWidget | QApplication | None = None) -> None:
    """Aplica el estilo Fusion y la hoja de estilos clara moderna a la QApplication activa o widget raiz."""
    app = QApplication.instance()
    if isinstance(app, QApplication):
        estilo_actual = app.style()
        if estilo_actual is None or estilo_actual.objectName().lower() != "fusion":
            app.setStyle("Fusion")
        if app.styleSheet() != HOJA_ESTILOS_CLARA:
            app.setStyleSheet(HOJA_ESTILOS_CLARA)
    if isinstance(destino, QWidget) and not isinstance(app, QApplication):
        destino.setStyleSheet(HOJA_ESTILOS_CLARA)


def configurar_formulario(formulario: QFormLayout) -> None:
    """Estandariza el espaciado y crecimiento de campos en QFormLayout para evitar superposiciones."""
    formulario.setVerticalSpacing(8)
    formulario.setHorizontalSpacing(10)
    formulario.setFieldGrowthPolicy(
        QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow
    )


def estilizar_boton(
    boton: QPushButton,
    variante: VarianteBoton = "primario",
) -> None:
    """Asigna la variante de color, tamano y cursor de mano a un QPushButton."""
    boton.setProperty("variante", variante)
    boton.setCursor(Qt.CursorShape.PointingHandCursor)
    estilo = boton.style()
    if estilo is not None:
        estilo.unpolish(boton)
        estilo.polish(boton)


def estilizar_titulo_pantalla(etiqueta: QLabel) -> None:
    """Aplica el rol visual de titulo principal de pantalla."""
    etiqueta.setProperty("rol", "titulo_pantalla")


def estilizar_tabla(tabla: QTableWidget) -> None:
    """Activa filas alternadas y mejora la legibilidad visual de una tabla."""
    tabla.setAlternatingRowColors(True)
    cabecera_vertical = tabla.verticalHeader()
    if cabecera_vertical is not None:
        cabecera_vertical.setVisible(False)
        cabecera_vertical.setDefaultSectionSize(34)


def mostrar_mensaje_estado(
    etiqueta: QLabel,
    mensaje: str,
    *,
    es_error: bool,
    es_advertencia: bool = False,
) -> None:
    """Muestra un mensaje de exito, advertencia o error con formato de banner redondeado."""
    if es_error:
        estilo = ESTILO_MENSAJE_ERROR
    elif es_advertencia:
        estilo = ESTILO_MENSAJE_ADVERTENCIA
    else:
        estilo = ESTILO_MENSAJE_EXITO
    etiqueta.setStyleSheet(estilo)
    etiqueta.setText(mensaje)
