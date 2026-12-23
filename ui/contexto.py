"""Contexto de servicios y utilidades de presentacion para la Interfaz de usuario (PySide6)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import math
import os
from pathlib import Path
from typing import Protocol
from uuid import UUID

from PySide6.QtCore import QStringListModel, Qt, QTimer
from PySide6.QtWidgets import QCompleter, QLineEdit, QMessageBox, QWidget

from configuracion import Configuracion, ModoBaseDatos, ZONA_HORARIA
from logica.caja import GestionCaja, MedioPago
from logica.catalogo import (
    DatosProductoCatalogo,
    GestionCatalogo,
    PaginaProductosCatalogo,
)
from logica.informes import ConsultaInformes, MedioPagoInforme, TipoMovimientoInforme
from logica.stock import GestionStock
from logica.usuarios import GestionUsuarios
from logica.ventas import GestionVentas, TipoComprobanteVenta

DOC_TIPO_CONSUMIDOR_FINAL: int = 99
DOC_TIPO_DNI: int = 96
DOC_TIPO_CUIT: int = 80

ETIQUETAS_MEDIO_PAGO: dict[str, str] = {
    MedioPago.EFECTIVO.value: "Efectivo",
    MedioPago.DEBITO.value: "Debito",
    MedioPago.CREDITO_1_PAGO.value: "Credito (1 pago)",
    MedioPago.CREDITO_CUOTAS.value: "Credito en cuotas",
    MedioPago.QR.value: "QR",
    MedioPago.TRANSFERENCIA.value: "Transferencia bancaria",
}

ETIQUETAS_TIPO_COMPROBANTE: dict[str, str] = {
    TipoComprobanteVenta.TICKET_NO_FISCAL.value: "Ticket no fiscal",
    TipoComprobanteVenta.FACTURA_B.value: "Factura B (ARCA)",
    "nota_credito_b": "Nota de Credito B (ARCA)",
}

ETIQUETAS_TIPO_MOVIMIENTO: dict[str, str] = {
    TipoMovimientoInforme.VENTA.value: "Venta",
    TipoMovimientoInforme.CAMBIO.value: "Cambio",
    TipoMovimientoInforme.NOTA_CREDITO.value: "Nota de Credito B",
    TipoMovimientoInforme.ANULACION.value: "Anulacion",
}


class EstadoSincronizacionUI(Protocol):
    """Contrato estructural del estado de sincronizacion expuesto a la UI."""

    @property
    def modo(self) -> ModoBaseDatos: ...

    @property
    def nube_conectada(self) -> bool | None: ...

    @property
    def pendientes_cola(self) -> int: ...

    @property
    def pendientes_replica_local(self) -> int: ...


class ControlSincronizacionUI(Protocol):
    """Contrato estructural minimo para consultar y disparar sincronizacion desde la UI."""

    def sincronizar_pendientes(self) -> int: ...

    def obtener_estado_sincronizacion(self) -> EstadoSincronizacionUI: ...


@dataclass
class ContextoServiciosUI:
    """Agrupa las seis interfaces de la Logica de negocio y la configuracion para la Interfaz de usuario."""

    gestion_usuarios: GestionUsuarios
    gestion_catalogo: GestionCatalogo
    gestion_stock: GestionStock
    gestion_caja: GestionCaja
    gestion_ventas: GestionVentas
    consulta_informes: ConsultaInformes
    configuracion: Configuracion | None = None
    ruta_env: Path | None = None
    persistencia: ControlSincronizacionUI | None = None


def formatear_moneda(importe: Decimal | None) -> str:
    """Formatea un importe Decimal como cadena monetaria con dos decimales."""
    if importe is None:
        return "-"
    cuantizado = importe.quantize(Decimal("0.01"))
    return f"$ {cuantizado:.2f}"


def parsear_decimal(texto: str, nombre_campo: str = "importe") -> Decimal:
    """Convierte una cadena de entrada de usuario en un Decimal cuantizado a 2 decimales."""
    limpio = texto.strip().replace("$", "").replace(" ", "").replace(",", ".")
    if not limpio:
        raise ValueError(f"El campo '{nombre_campo}' es obligatorio.")
    try:
        valor = Decimal(limpio)
    except InvalidOperation as exc:
        raise ValueError(
            f"El campo '{nombre_campo}' debe ser un importe numerico valido."
        ) from exc
    if valor.is_nan() or valor.is_infinite():
        raise ValueError(
            f"El campo '{nombre_campo}' no contiene un importe valido."
        )
    try:
        return valor.quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError(
            f"El campo '{nombre_campo}' excede la precision monetaria permitida."
        ) from exc


def parsear_entero(texto: str, nombre_campo: str = "cantidad") -> int:
    """Convierte una cadena de entrada de usuario en un numero entero."""
    limpio = texto.strip()
    if not limpio:
        raise ValueError(f"El campo '{nombre_campo}' es obligatorio.")
    try:
        return int(limpio)
    except ValueError as exc:
        raise ValueError(
            f"El campo '{nombre_campo}' debe ser un numero entero."
        ) from exc


def parsear_uuid(texto: str, nombre_campo: str = "identificador") -> UUID:
    """Convierte una cadena en un UUID valido."""
    limpio = texto.strip()
    if not limpio:
        raise ValueError(f"El campo '{nombre_campo}' es obligatorio.")
    try:
        return UUID(limpio)
    except ValueError as exc:
        raise ValueError(
            f"El campo '{nombre_campo}' debe ser un UUID valido."
        ) from exc


def formatear_fecha_hora(instante: datetime | date | None) -> str:
    """Formatea un datetime o date en la zona horaria de Buenos Aires."""
    if instante is None:
        return "-"
    if isinstance(instante, datetime):
        if instante.tzinfo is None:
            en_ba = instante.replace(tzinfo=ZONA_HORARIA)
        else:
            en_ba = instante.astimezone(ZONA_HORARIA)
        return en_ba.strftime("%Y-%m-%d %H:%M:%S")
    return instante.strftime("%Y-%m-%d")


def etiqueta_medio_pago(medio: MedioPago | MedioPagoInforme | str) -> str:
    """Devuelve la etiqueta legible en espanol para un medio de pago."""
    clave = medio.value if hasattr(medio, "value") else str(medio)
    return ETIQUETAS_MEDIO_PAGO.get(clave, clave)


def normalizar_codigo_lector(texto: str) -> str:
    """Limpia caracteres de control ASCII (prefijos/sufijos de lector HID) y espacios de un codigo escaneado."""
    sin_control = "".join(
        c for c in texto if ord(c) >= 32 and ord(c) != 127
    )
    return sin_control.strip()


def crear_dialogo_confirmacion(
    parent: QWidget | None,
    titulo: str,
    mensaje: str,
) -> QMessageBox:
    """Construye un cuadro de dialogo modal de confirmacion para acciones destructivas."""
    dialogo = QMessageBox(parent)
    dialogo.setIcon(QMessageBox.Icon.Warning)
    dialogo.setWindowTitle(titulo)
    dialogo.setText(mensaje)
    boton_confirmar = dialogo.addButton(
        "Confirmar", QMessageBox.ButtonRole.AcceptRole
    )
    boton_cancelar = dialogo.addButton(
        "Cancelar", QMessageBox.ButtonRole.RejectRole
    )
    dialogo.setDefaultButton(boton_cancelar)
    dialogo.setProperty("boton_confirmar", boton_confirmar)
    dialogo.setProperty("boton_cancelar", boton_cancelar)
    return dialogo


def solicitar_confirmacion_accion(
    parent: QWidget,
    titulo: str,
    mensaje: str,
    *,
    confirmador: Callable[[str, str], bool] | None = None,
    exigir_dialogo_modal: bool = False,
) -> bool:
    """Solicita confirmacion antes de ejecutar una accion destructiva sin bloquear pruebas headless."""
    if confirmador is not None:
        return bool(confirmador(titulo, mensaje))

    es_offscreen = (
        os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"
    )
    if exigir_dialogo_modal or (parent.isVisible() and not es_offscreen):
        dialogo = crear_dialogo_confirmacion(parent, titulo, mensaje)
        dialogo.exec()
        boton_confirmar = dialogo.property("boton_confirmar")
        return bool(dialogo.clickedButton() == boton_confirmar)

    return True


def formatear_sugerencia_producto(producto: DatosProductoCatalogo) -> str:
    """Formatea un producto del catalogo para mostrarlo en el autocompletado de Venta y Cambio."""
    return (
        f"{producto.codigo} | {producto.nombre} (Talle {producto.talle}) - "
        f"{formatear_moneda(producto.precio_venta)} [Stock: {producto.stock}]"
    )


def extraer_codigo_de_sugerencia(texto: str) -> str:
    """Extrae el codigo limpio si el texto proviene de una sugerencia de QCompleter."""
    limpio = normalizar_codigo_lector(texto)
    if " | " in limpio:
        return limpio.split(" | ", 1)[0].strip()
    return limpio


def consultar_catalogo_paginado_ui(
    catalogo: GestionCatalogo,
    *,
    criterio: str = "",
    actor_id: UUID,
    incluir_desactivados: bool = False,
    pagina: int = 1,
    tamano_pagina: int = 20,
) -> PaginaProductosCatalogo:
    """Consulta una pagina del catalogo usando SQL LIMIT/OFFSET cuando el servicio lo soporta."""
    metodo_paginado = getattr(catalogo, "consultar_productos_paginado", None)
    if callable(metodo_paginado):
        resultado: PaginaProductosCatalogo = metodo_paginado(
            criterio=criterio,
            actor_id=actor_id,
            incluir_desactivados=incluir_desactivados,
            pagina=pagina,
            tamano_pagina=tamano_pagina,
        )
        return resultado

    todos = catalogo.consultar_productos(
        criterio=criterio,
        actor_id=actor_id,
        incluir_desactivados=incluir_desactivados,
    )
    total = len(todos)
    tamano_valido = max(1, int(tamano_pagina))
    if total == 0:
        return PaginaProductosCatalogo(
            items=(),
            total=0,
            pagina=1,
            tamano_pagina=tamano_valido,
        )
    total_paginas = max(1, math.ceil(total / tamano_valido))
    pagina_efectiva = max(1, min(int(pagina), total_paginas))
    inicio = (pagina_efectiva - 1) * tamano_valido
    fin = inicio + tamano_valido
    return PaginaProductosCatalogo(
        items=tuple(todos[inicio:fin]),
        total=total,
        pagina=pagina_efectiva,
        tamano_pagina=tamano_valido,
    )


def construir_sugerencias_catalogo(
    catalogo: GestionCatalogo,
    actor_id: UUID,
    *,
    incluir_desactivados: bool = False,
) -> list[str]:
    """Obtiene la lista de sugerencias de productos activos para QCompleter."""
    try:
        productos = catalogo.consultar_productos(
            criterio="",
            actor_id=actor_id,
            incluir_desactivados=incluir_desactivados,
        )
    except Exception:
        return []
    return [formatear_sugerencia_producto(prod) for prod in productos]


def configurar_autocompletado_catalogo(
    campo: QLineEdit,
    sugerencias: Sequence[str],
    al_seleccionar: Callable[[str], None] | None = None,
) -> QCompleter:
    """Configura o actualiza un QCompleter de busqueda por codigo, nombre o talle sobre un QLineEdit."""
    completer = campo.completer()
    if completer is None:
        completer = QCompleter(campo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)

        def _al_activar_texto(texto_elegido: str) -> None:
            codigo = extraer_codigo_de_sugerencia(texto_elegido)
            campo.setText(codigo)
            QTimer.singleShot(0, lambda c=codigo: campo.setText(c))
            if al_seleccionar is not None:
                al_seleccionar(codigo)

        completer.activated[str].connect(_al_activar_texto)
        campo.setCompleter(completer)

    modelo = completer.model()
    if isinstance(modelo, QStringListModel):
        modelo.setStringList(list(sugerencias))
    else:
        completer.setModel(QStringListModel(list(sugerencias), completer))
    return completer


def resolver_codigo_desde_entrada_catalogo(
    texto: str,
    catalogo: GestionCatalogo,
    actor_id: UUID,
    *,
    incluir_desactivados: bool = False,
) -> str:
    """Resuelve un codigo de producto a partir de codigo directo, sugerencia o busqueda por nombre/talle."""
    limpio = extraer_codigo_de_sugerencia(texto)
    if not limpio:
        return ""

    try:
        coincidencias = catalogo.consultar_productos(
            criterio=limpio,
            actor_id=actor_id,
            incluir_desactivados=incluir_desactivados,
        )
    except Exception:
        coincidencias = []

    limpio_lower = limpio.lower()
    for prod in coincidencias:
        if prod.codigo.lower() == limpio_lower:
            return prod.codigo

    if len(coincidencias) == 1:
        return coincidencias[0].codigo

    try:
        todos = (
            coincidencias
            if len(coincidencias) > 1
            else catalogo.consultar_productos(
                criterio="",
                actor_id=actor_id,
                incluir_desactivados=incluir_desactivados,
            )
        )
    except Exception:
        return limpio

    for prod in todos:
        if prod.codigo.lower() == limpio_lower:
            return prod.codigo
        if f"{prod.nombre} {prod.talle}".strip().lower() == limpio_lower:
            return prod.codigo

    coincidencias_nombre_exacto = [
        prod for prod in todos if prod.nombre.strip().lower() == limpio_lower
    ]
    if len(coincidencias_nombre_exacto) == 1:
        return coincidencias_nombre_exacto[0].codigo

    tokens = [
        tok.lower()
        for tok in limpio.replace("(", " ")
        .replace(")", " ")
        .replace("-", " ")
        .replace(",", " ")
        .split()
        if tok and tok.lower() != "talle"
    ]
    if tokens:
        filtrados = [
            prod
            for prod in todos
            if all(
                tok
                in f"{prod.codigo} {prod.nombre} {prod.talle} {prod.categoria}".lower()
                for tok in tokens
            )
        ]
        if len(filtrados) == 1:
            return filtrados[0].codigo

    return limpio
