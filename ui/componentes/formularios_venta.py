"""Helpers reutilizables para tablas de items, pagos, promociones y documento de comprador."""

from collections.abc import Callable, Sequence
from uuid import UUID

from PySide6.QtWidgets import QComboBox, QLineEdit, QTableWidget, QTableWidgetItem

from logica.caja import MedioPago
from logica.usuarios import ErrorUsuarios
from logica.ventas import (
    DatosItemVenta,
    DatosPagoVenta,
    DatosPromocion,
    ErrorVentas,
    GestionVentas,
)
from ui.contexto import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    etiqueta_medio_pago,
    formatear_moneda,
    parsear_entero,
)


def cargar_y_poblar_promociones(
    gestion_ventas: GestionVentas,
    actor_id: UUID,
    combo_promocion: QComboBox,
) -> list[DatosPromocion]:
    """Consulta las promociones vigentes y puebla el QComboBox conservando la seleccion previa."""
    try:
        promociones = gestion_ventas.listar_promociones(
            actor_id=actor_id,
            solo_vigentes=True,
        )
    except (ErrorVentas, ErrorUsuarios):
        promociones = []

    promo_previa = combo_promocion.currentData()
    combo_promocion.clear()
    if not promociones:
        combo_promocion.addItem("Sin promociones vigentes", "")
    else:
        for promo in promociones:
            etiqueta = (
                f"{promo.nombre} ({promo.cuotas} cuotas - "
                f"+{promo.porcentaje_recargo:.2f}%)"
            )
            combo_promocion.addItem(etiqueta, str(promo.id))
        if promo_previa:
            idx = combo_promocion.findData(str(promo_previa))
            if idx >= 0:
                combo_promocion.setCurrentIndex(idx)
    return promociones


def actualizar_estado_combo_promocion(
    combo_medio_pago: QComboBox,
    combo_promocion: QComboBox,
    promociones_vigentes: Sequence[DatosPromocion],
) -> None:
    """Habilita el selector de promociones solo cuando el medio elegido es credito en cuotas."""
    medio_valor = str(
        combo_medio_pago.currentData() or MedioPago.EFECTIVO.value
    )
    es_cuotas = medio_valor == MedioPago.CREDITO_CUOTAS.value
    combo_promocion.setEnabled(es_cuotas and bool(promociones_vigentes))


def actualizar_estado_documento_comprador(
    combo_doc_tipo: QComboBox,
    campo_doc_nro: QLineEdit,
) -> bool:
    """Actualiza la habilitacion del numero de documento y devuelve True si corresponde sincronizar."""
    doc_tipo = int(
        combo_doc_tipo.currentData() or DOC_TIPO_CONSUMIDOR_FINAL
    )
    if doc_tipo == DOC_TIPO_CONSUMIDOR_FINAL:
        campo_doc_nro.setText("0")
        campo_doc_nro.setEnabled(False)
        return True

    campo_doc_nro.setEnabled(True)
    if campo_doc_nro.text().strip() == "0":
        campo_doc_nro.clear()
    return bool(campo_doc_nro.text().strip())


def leer_documento_comprador(
    combo_doc_tipo: QComboBox,
    campo_doc_nro: QLineEdit,
    *,
    al_error: Callable[[str], None],
) -> tuple[int, int] | None:
    """Lee y valida el par (doc_tipo, doc_nro) desde los controles del formulario."""
    doc_tipo = int(
        combo_doc_tipo.currentData() or DOC_TIPO_CONSUMIDOR_FINAL
    )
    if doc_tipo == DOC_TIPO_CONSUMIDOR_FINAL:
        return doc_tipo, 0

    texto_bruto = campo_doc_nro.text().strip()
    texto_limpio = (
        texto_bruto.replace("-", "").replace(".", "").replace(" ", "")
    )
    if not texto_limpio:
        texto_limpio = "0"
    try:
        doc_nro = parsear_entero(texto_limpio, "numero de documento")
    except ValueError as exc:
        al_error(str(exc))
        return None
    return doc_tipo, doc_nro


def poblar_tabla_items_venta(
    tabla: QTableWidget,
    items: Sequence[DatosItemVenta],
) -> None:
    """Puebla una QTableWidget de 6 columnas con los renglones de venta o cambio."""
    tabla.setRowCount(len(items))
    for fila, item in enumerate(items):
        valores = [
            item.codigo_producto,
            item.nombre,
            item.talle,
            str(item.cantidad),
            formatear_moneda(item.precio_unitario),
            formatear_moneda(item.subtotal),
        ]
        for col, texto in enumerate(valores):
            tabla.setItem(fila, col, QTableWidgetItem(texto))


def poblar_tabla_pagos_venta(
    tabla: QTableWidget,
    pagos: Sequence[DatosPagoVenta],
) -> None:
    """Puebla una QTableWidget de 2 columnas con los medios de pago e importes."""
    tabla.setRowCount(len(pagos))
    for fila, pago in enumerate(pagos):
        etiqueta = etiqueta_medio_pago(pago.medio_pago)
        if pago.cuotas > 1:
            etiqueta = (
                f"{etiqueta} ({pago.cuotas} cuotas, "
                f"recargo {formatear_moneda(pago.recargo)})"
            )
        tabla.setItem(fila, 0, QTableWidgetItem(etiqueta))
        tabla.setItem(fila, 1, QTableWidgetItem(formatear_moneda(pago.importe)))
