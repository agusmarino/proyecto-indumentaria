"""Implementacion de la interfaz Impresion para impresora termica USB o de red (ESC/POS 80 mm) y doble de prueba."""

import base64
from collections.abc import Callable
import ctypes
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import importlib
import json
import logging
import sys
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from configuracion import Configuracion, ModoImpresion, ZONA_HORARIA
from integracion_arca.modelos import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    DOC_TIPO_CUIL,
    DOC_TIPO_CUIT,
    DOC_TIPO_DNI,
    MONEDA_PESOS_ARCA,
    TipoComprobanteFiscal,
)
from integracion_arca.servicio import calcular_importes_comprobante_b
from logica.caja.modelos import MedioPago
from logica.ventas.errores import (
    ErrorDatosVentaInvalidos,
    ErrorImpresionComprobante,
)
from logica.ventas.modelos import (
    DatosComprobanteVenta,
    DatosVenta,
    TipoComprobanteVenta,
)
from logica.ventas.protocolo import Impresion

logger = logging.getLogger("indumentaria.logica.ventas.impresion")

ANCHO_TERMICO_80MM: int = 48
URL_QR_ARCA: str = "https://www.arca.gob.ar/fe/qr/"
_CUANTIZACION_MONEDA = Decimal("0.01")
_CERO = Decimal("0.00")

_ETIQUETAS_DOC_RECEPTOR: dict[int, str] = {
    DOC_TIPO_DNI: "DNI",
    DOC_TIPO_CUIT: "CUIT",
    DOC_TIPO_CUIL: "CUIL",
}

_ETIQUETAS_MEDIO_PAGO: dict[str, str] = {
    MedioPago.EFECTIVO.value: "Efectivo",
    MedioPago.DEBITO.value: "Debito",
    MedioPago.CREDITO_1_PAGO.value: "Credito 1 pago",
    MedioPago.CREDITO_CUOTAS.value: "Credito cuotas",
    MedioPago.QR.value: "QR",
    MedioPago.TRANSFERENCIA.value: "Transferencia",
}


def _formatear_importe(valor: Decimal) -> str:
    """Formatea un Decimal monetario a 2 decimales (prohibiendo float)."""
    if isinstance(valor, float) or not isinstance(valor, Decimal):
        raise ErrorDatosVentaInvalidos(
            "Los importes para impresion deben expresarse como Decimal."
        )
    cuantizado = valor.quantize(_CUANTIZACION_MONEDA)
    return f"${cuantizado:.2f}"


def _formatear_fecha_hora_ba(instante: datetime) -> str:
    """Formatea una fecha y hora en la zona horaria de Buenos Aires."""
    if instante.tzinfo is None:
        en_ba = instante.replace(tzinfo=ZONA_HORARIA)
    else:
        en_ba = instante.astimezone(ZONA_HORARIA)
    return en_ba.strftime("%d/%m/%Y %H:%M:%S")


def _formatear_fecha(fecha: date) -> str:
    """Formatea una fecha en formato DD/MM/AAAA."""
    return fecha.strftime("%d/%m/%Y")


def _normalizar_tipo_comprobante_str(
    tipo: TipoComprobanteVenta | str,
) -> str:
    """Normaliza el valor de tipo de comprobante a cadena en minusculas."""
    if isinstance(tipo, TipoComprobanteVenta):
        return tipo.value
    if hasattr(tipo, "value"):
        return str(tipo.value).strip().lower()
    return str(tipo).strip().lower()


@dataclass(frozen=True)
class DatosComercioImpresion:
    """Datos del comercio e impresora utilizados para encabezar y cerrar los comprobantes."""

    nombre_comercio: str = "TIENDA DE INDUMENTARIA"
    razon_social: str = "Tienda de Indumentaria S.R.L."
    cuit: str = "30-00000000-0"
    domicilio: str = "Local Comercial"
    condicion_iva: str = "IVA Responsable Inscripto"
    leyenda_pie: str = (
        "Gracias por su compra - Cambios con etiqueta y comprobante"
    )
    ancho_columnas: int = ANCHO_TERMICO_80MM
    ingresos_brutos: str = ""
    inicio_actividades: str = ""

    @classmethod
    def desde_configuracion(cls, cfg: Configuracion) -> "DatosComercioImpresion":
        """Construye los datos comerciales de impresion a partir de Configuracion."""
        return cls(
            nombre_comercio=cfg.comercio_nombre,
            razon_social=cfg.comercio_razon_social,
            cuit=cfg.comercio_cuit,
            domicilio=cfg.comercio_domicilio,
            condicion_iva=cfg.comercio_condicion_iva,
            leyenda_pie=cfg.comercio_leyenda_pie,
            ancho_columnas=cfg.impresora_ancho_columnas,
            ingresos_brutos=cfg.comercio_ingresos_brutos,
            inicio_actividades=cfg.comercio_inicio_actividades,
        )


@dataclass(frozen=True)
class ComprobanteFormateado:
    """Representacion inmutable de un comprobante listo para enviar a la impresora termica."""

    comprobante_id: UUID
    venta_id: UUID
    tipo_comprobante: str
    numero_comprobante: int
    punto_venta: int | None
    cae: str | None
    importe_total: Decimal
    lineas: tuple[str, ...]
    texto: str
    qr_url: str | None = None


def generar_url_qr_arca(
    datos_comercio: DatosComercioImpresion,
    comprobante: DatosComprobanteVenta,
) -> str | None:
    """Genera la URL del codigo QR obligatorio de ARCA (RG 4892/2020) para Factura B o NC B."""
    tipo = _normalizar_tipo_comprobante_str(comprobante.tipo_comprobante)
    if tipo == TipoComprobanteVenta.FACTURA_B.value:
        tipo_cmp = TipoComprobanteFiscal.FACTURA_B.codigo_arca
    elif tipo == TipoComprobanteFiscal.NOTA_CREDITO_B.value:
        tipo_cmp = TipoComprobanteFiscal.NOTA_CREDITO_B.codigo_arca
    else:
        return None

    cae_limpio = (comprobante.cae or "").strip()
    if not cae_limpio or not cae_limpio.isdigit():
        return None
    cuit_limpio = "".join(c for c in datos_comercio.cuit if c.isdigit())
    if len(cuit_limpio) != 11:
        return None
    if comprobante.punto_venta is None or comprobante.punto_venta <= 0:
        return None
    if comprobante.numero_comprobante <= 0:
        return None

    instante = comprobante.emitido_en
    fecha_ba = (
        instante.replace(tzinfo=ZONA_HORARIA)
        if instante.tzinfo is None
        else instante.astimezone(ZONA_HORARIA)
    )
    importe = comprobante.importe_total.quantize(_CUANTIZACION_MONEDA)
    if comprobante.doc_nro_receptor is not None and comprobante.doc_nro_receptor > 0:
        doc_tipo_rec = (
            comprobante.doc_tipo_receptor
            if comprobante.doc_tipo_receptor is not None
            else DOC_TIPO_CONSUMIDOR_FINAL
        )
        doc_nro_rec = int(comprobante.doc_nro_receptor)
    else:
        doc_tipo_rec = DOC_TIPO_CONSUMIDOR_FINAL
        doc_nro_rec = 0

    payload: dict[str, int | float | str] = {
        "ver": 1,
        "fecha": fecha_ba.strftime("%Y-%m-%d"),
        "cuit": int(cuit_limpio),
        "ptoVta": int(comprobante.punto_venta),
        "tipoCmp": tipo_cmp,
        "nroCmp": int(comprobante.numero_comprobante),
        "importe": float(importe),
        "moneda": MONEDA_PESOS_ARCA,
        "ctz": 1,
        "tipoDocRec": int(doc_tipo_rec),
        "nroDocRec": doc_nro_rec,
        "tipoCodAut": "E",
        "codAut": int(cae_limpio),
    }
    json_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.b64encode(json_bytes).decode("ascii")
    return f"{URL_QR_ARCA}?p={b64}"


class FormateadorComprobanteTermico:
    """Formatea comprobantes (Ticket no fiscal, Factura B y Nota de Credito B) para rollo termico de 80 mm (48 columnas)."""

    def __init__(
        self,
        datos_comercio: DatosComercioImpresion | None = None,
    ) -> None:
        self._comercio = (
            datos_comercio
            if datos_comercio is not None
            else DatosComercioImpresion()
        )
        if self._comercio.ancho_columnas < 24:
            raise ErrorDatosVentaInvalidos(
                "El ancho del comprobante termico debe ser de al menos 24 columnas."
            )

    @property
    def ancho_columnas(self) -> int:
        """Ancho maximo en caracteres por linea (48 para rollo de 80 mm)."""
        return self._comercio.ancho_columnas

    def formatear(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> ComprobanteFormateado:
        """Genera el comprobante formateado segun su tipo (ticket_no_fiscal, factura_b o nota_credito_b)."""
        tipo = _normalizar_tipo_comprobante_str(comprobante.tipo_comprobante)
        if tipo == TipoComprobanteVenta.TICKET_NO_FISCAL.value:
            lineas = self._formatear_ticket_no_fiscal(comprobante, venta)
        elif tipo == TipoComprobanteVenta.FACTURA_B.value:
            lineas = self._formatear_factura_b(comprobante, venta)
        elif tipo == TipoComprobanteFiscal.NOTA_CREDITO_B.value:
            lineas = self._formatear_nota_credito_b(comprobante, venta)
        else:
            raise ErrorDatosVentaInvalidos(
                f"Tipo de comprobante no soportado para impresion: '{tipo}'."
            )

        lineas_ajustadas = tuple(self._ajustar_linea(linea) for linea in lineas)
        texto = "\n".join(lineas_ajustadas) + "\n"
        qr_url = generar_url_qr_arca(self._comercio, comprobante)
        return ComprobanteFormateado(
            comprobante_id=comprobante.id,
            venta_id=venta.id,
            tipo_comprobante=tipo,
            numero_comprobante=comprobante.numero_comprobante,
            punto_venta=comprobante.punto_venta,
            cae=comprobante.cae,
            importe_total=comprobante.importe_total.quantize(_CUANTIZACION_MONEDA),
            lineas=lineas_ajustadas,
            texto=texto,
            qr_url=qr_url,
        )

    def _formatear_ticket_no_fiscal(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> list[str]:
        lineas: list[str] = [
            self._separador("="),
            self._centrar(self._comercio.nombre_comercio),
            self._centrar(self._comercio.domicilio),
            self._separador("-"),
            self._centrar("TICKET NO FISCAL"),
            self._centrar("DOCUMENTO NO VALIDO COMO FACTURA"),
            self._separador("-"),
            self._dos_columnas(
                "Ticket Nro:",
                f"{comprobante.numero_comprobante:08d}",
            ),
            self._dos_columnas(
                "Fecha:",
                _formatear_fecha_hora_ba(comprobante.emitido_en),
            ),
        ]
        if venta.es_cambio:
            lineas.append(self._centrar("OPERACION DE CAMBIO DE MERCADERIA"))
            if venta.codigo_prenda_devuelta:
                lineas.append(
                    self._dos_columnas(
                        "Prenda devuelta:",
                        venta.codigo_prenda_devuelta,
                    )
                )

        lineas.extend(self._bloque_items_y_totales(venta))
        lineas.extend(self._bloque_pie_comercial())
        return lineas

    def _formatear_factura_b(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> list[str]:
        pto_vta = comprobante.punto_venta or 1
        numeracion = f"{pto_vta:05d}-{comprobante.numero_comprobante:08d}"

        lineas: list[str] = [
            self._separador("="),
            self._centrar(self._comercio.nombre_comercio),
            self._centrar(self._comercio.razon_social),
            self._dos_columnas("CUIT:", self._comercio.cuit),
            self._ajustar_linea(f"Domicilio: {self._comercio.domicilio}"),
            self._ajustar_linea(f"Cond. IVA: {self._comercio.condicion_iva}"),
            *self._bloque_emisor_fiscal(),
            self._separador("-"),
            self._centrar("FACTURA B - COD. 006"),
            self._dos_columnas("Comprobante:", numeracion),
            self._dos_columnas(
                "Fecha:",
                _formatear_fecha_hora_ba(comprobante.emitido_en),
            ),
            *self._bloque_receptor_fiscal(comprobante),
        ]
        if venta.es_cambio:
            lineas.append(self._centrar("CAMBIO DE MERCADERIA"))
            if venta.codigo_prenda_devuelta:
                lineas.append(
                    self._dos_columnas(
                        "Prenda devuelta:",
                        venta.codigo_prenda_devuelta,
                    )
                )

        lineas.extend(self._bloque_items_y_totales(venta))
        lineas.extend(self._bloque_transparencia_fiscal(comprobante.importe_total))
        lineas.extend(self._bloque_fiscal_cae(comprobante))
        lineas.extend(self._bloque_pie_comercial())
        return lineas

    def _formatear_nota_credito_b(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> list[str]:
        pto_vta = comprobante.punto_venta or 1
        numeracion = f"{pto_vta:05d}-{comprobante.numero_comprobante:08d}"

        lineas: list[str] = [
            self._separador("="),
            self._centrar(self._comercio.nombre_comercio),
            self._centrar(self._comercio.razon_social),
            self._dos_columnas("CUIT:", self._comercio.cuit),
            self._ajustar_linea(f"Domicilio: {self._comercio.domicilio}"),
            self._ajustar_linea(f"Cond. IVA: {self._comercio.condicion_iva}"),
            *self._bloque_emisor_fiscal(),
            self._separador("-"),
            self._centrar("NOTA DE CREDITO B - COD. 008"),
            self._dos_columnas("Nota Credito:", numeracion),
            self._dos_columnas(
                "Fecha:",
                _formatear_fecha_hora_ba(comprobante.emitido_en),
            ),
            *self._bloque_receptor_fiscal(comprobante),
            self._separador("-"),
        ]

        if venta.estado == "anulada":
            lineas.append(self._centrar("CONCEPTO: ANULACION DE VENTA"))
            if (
                venta.comprobante.id != comprobante.id
                and _normalizar_tipo_comprobante_str(
                    venta.comprobante.tipo_comprobante
                )
                == TipoComprobanteVenta.FACTURA_B.value
            ):
                pv_orig = venta.comprobante.punto_venta or pto_vta
                nro_orig = (
                    f"{pv_orig:05d}-{venta.comprobante.numero_comprobante:08d}"
                )
                lineas.append(self._dos_columnas("Factura B orig.:", nro_orig))
            for item in venta.items:
                if not item.devuelto:
                    desc = f"{item.codigo_producto} {item.nombre} ({item.talle})"
                    lineas.append(self._ajustar_linea(desc))
                    lineas.append(
                        self._dos_columnas(
                            f"  {item.cantidad} x {_formatear_importe(item.precio_unitario)}",
                            _formatear_importe(item.subtotal),
                        )
                    )
        else:
            lineas.append(self._centrar("CONCEPTO: DEVOLUCION POR CAMBIO"))
            if venta.codigo_prenda_devuelta:
                lineas.append(
                    self._dos_columnas(
                        "Prenda devuelta:",
                        venta.codigo_prenda_devuelta,
                    )
                )
            lineas.append(
                self._dos_columnas(
                    "Valor orig. acreditado:",
                    _formatear_importe(comprobante.importe_total),
                )
            )

        lineas.extend(
            [
                self._separador("-"),
                self._dos_columnas(
                    "TOTAL ACREDITADO:",
                    _formatear_importe(comprobante.importe_total),
                ),
            ]
        )
        lineas.extend(self._bloque_transparencia_fiscal(comprobante.importe_total))
        lineas.extend(self._bloque_fiscal_cae(comprobante))
        lineas.extend(self._bloque_pie_comercial())
        return lineas

    def _bloque_items_y_totales(self, venta: DatosVenta) -> list[str]:
        lineas: list[str] = [
            self._separador("-"),
            self._dos_columnas("ARTICULO / TALLE", "IMPORTE"),
            self._separador("-"),
        ]
        for item in venta.items:
            encabezado_item = (
                f"{item.codigo_producto} {item.nombre} [{item.talle}]"
            )
            lineas.append(self._ajustar_linea(encabezado_item))
            detalle_cant = (
                f"  {item.cantidad} x {_formatear_importe(item.precio_unitario)}"
            )
            lineas.append(
                self._dos_columnas(
                    detalle_cant,
                    _formatear_importe(item.subtotal),
                )
            )

        lineas.append(self._separador("-"))
        if venta.descuento_total > _CERO:
            lineas.append(
                self._dos_columnas(
                    "Subtotal lista:",
                    _formatear_importe(venta.subtotal_lista),
                )
            )
            lineas.append(
                self._dos_columnas(
                    "Descuento:",
                    f"-{_formatear_importe(venta.descuento_total)}",
                )
            )

        if venta.recargo_total > _CERO:
            lineas.append(
                self._dos_columnas(
                    "Subtotal:",
                    _formatear_importe(venta.subtotal),
                )
            )
            lineas.append(
                self._dos_columnas(
                    "Recargo:",
                    _formatear_importe(venta.recargo_total),
                )
            )

        lineas.append(
            self._dos_columnas(
                "TOTAL:",
                _formatear_importe(venta.total),
            )
        )

        if venta.es_cambio and venta.saldo_a_favor_aplicado > _CERO:
            diferencia = max(
                _CERO,
                (venta.total - venta.saldo_a_favor_aplicado).quantize(
                    _CUANTIZACION_MONEDA
                ),
            )
            lineas.append(
                self._dos_columnas(
                    "Saldo a favor:",
                    f"-{_formatear_importe(venta.saldo_a_favor_aplicado)}",
                )
            )
            lineas.append(
                self._dos_columnas(
                    "Diferencia abonada:",
                    _formatear_importe(diferencia),
                )
            )

        if venta.pagos:
            lineas.append(self._separador("-"))
            lineas.append(self._ajustar_linea("Medios de pago:"))
            for pago in venta.pagos:
                clave = (
                    pago.medio_pago.value
                    if hasattr(pago.medio_pago, "value")
                    else str(pago.medio_pago)
                )
                etiqueta = _ETIQUETAS_MEDIO_PAGO.get(clave, clave)
                if pago.cuotas > 1:
                    etiqueta = f"{etiqueta} ({pago.cuotas} cuotas)"
                lineas.append(
                    self._dos_columnas(
                        f"  {etiqueta}",
                        _formatear_importe(pago.importe),
                    )
                )

        return lineas

    def _bloque_emisor_fiscal(self) -> list[str]:
        """Incluye Ingresos Brutos e Inicio de Actividades cuando estan configurados (RG 1415)."""
        lineas: list[str] = []
        iibb = self._comercio.ingresos_brutos.strip()
        if iibb:
            lineas.append(self._dos_columnas("Ing. Brutos:", iibb))
        inicio = self._comercio.inicio_actividades.strip()
        if inicio:
            lineas.append(self._dos_columnas("INICIO DE ACTIVIDADES:", inicio))
        return lineas

    def _bloque_receptor_fiscal(
        self,
        comprobante: DatosComprobanteVenta,
    ) -> list[str]:
        """Incluye leyenda obligatoria 'A CONSUMIDOR FINAL' y documento si fue identificado."""
        lineas: list[str] = [self._centrar("A CONSUMIDOR FINAL")]
        doc_tipo = comprobante.doc_tipo_receptor
        doc_nro = comprobante.doc_nro_receptor
        if (
            doc_nro is not None
            and doc_nro > 0
            and doc_tipo in _ETIQUETAS_DOC_RECEPTOR
        ):
            lineas.append(
                self._dos_columnas(
                    f"{_ETIQUETAS_DOC_RECEPTOR[doc_tipo]}:",
                    str(doc_nro),
                )
            )
        return lineas

    def _bloque_transparencia_fiscal(
        self,
        importe_total: Decimal,
    ) -> list[str]:
        """Genera el bloque obligatorio de Transparencia Fiscal al Consumidor (Ley 27.743 / RG 5614/2024)."""
        if importe_total <= _CERO:
            return []
        _, _, importe_iva = calcular_importes_comprobante_b(importe_total)
        lineas: list[str] = [self._separador("-")]
        for fragmento in self._dividir_texto(
            "Régimen de Transparencia Fiscal al Consumidor (Ley 27.743)"
        ):
            lineas.append(self._centrar(fragmento))
        lineas.append(
            self._dos_columnas("IVA Contenido:", _formatear_importe(importe_iva))
        )
        lineas.append(
            self._dos_columnas(
                "Otros Impuestos Nacionales Indirectos:",
                _formatear_importe(_CERO),
            )
        )
        return lineas

    def _bloque_fiscal_cae(
        self,
        comprobante: DatosComprobanteVenta,
    ) -> list[str]:
        lineas: list[str] = [
            self._separador("-"),
            self._dos_columnas("CAE:", comprobante.cae or "-"),
        ]
        if comprobante.vencimiento_cae is not None:
            lineas.append(
                self._dos_columnas(
                    "Vto. CAE:",
                    _formatear_fecha(comprobante.vencimiento_cae),
                )
            )
        lineas.append(self._centrar("Comprobante Autorizado - ARCA"))
        return lineas

    def _bloque_pie_comercial(self) -> list[str]:
        lineas: list[str] = [self._separador("-")]
        for fragmento in self._dividir_texto(self._comercio.leyenda_pie):
            lineas.append(self._centrar(fragmento))
        lineas.append(self._separador("="))
        return lineas

    def _separador(self, caracter: str = "-") -> str:
        return (caracter[0] if caracter else "-") * self.ancho_columnas

    def _ajustar_linea(self, texto: str) -> str:
        limpio = texto.replace("\r", "").replace("\n", " ")
        return limpio[: self.ancho_columnas]

    def _centrar(self, texto: str) -> str:
        recortado = self._ajustar_linea(texto.strip())
        return recortado.center(self.ancho_columnas).rstrip()

    def _dos_columnas(self, izquierda: str, derecha: str) -> str:
        der = derecha.strip()
        izq = izquierda.rstrip()
        ancho = self.ancho_columnas
        if len(der) >= ancho:
            return der[:ancho]
        max_izq = max(1, ancho - len(der) - 1)
        if len(izq) > max_izq:
            izq = izq[:max_izq]
        espacios = ancho - len(izq) - len(der)
        return f"{izq}{' ' * espacios}{der}"

    def _dividir_texto(self, texto: str) -> list[str]:
        palabras = texto.strip().split()
        if not palabras:
            return [""]
        resultado: list[str] = []
        actual = palabras[0][: self.ancho_columnas]
        for palabra in palabras[1:]:
            candidata = f"{actual} {palabra}"
            if len(candidata) <= self.ancho_columnas:
                actual = candidata
            else:
                resultado.append(actual)
                actual = palabra[: self.ancho_columnas]
        resultado.append(actual)
        return resultado


@runtime_checkable
class DispositivoEscpos(Protocol):
    """Protocolo minimo del transporte de impresion ESC/POS (compatible con escpos.printer.Usb y Network)."""

    def text(self, txt: str) -> None:
        """Envia texto al buffer de la impresora termica."""
        ...

    def cut(self) -> None:
        """Ejecuta el comando ESC/POS de corte de papel."""
        ...

    def close(self) -> None:
        """Libera la conexion con la impresora."""
        ...


def _cargar_clase_escpos(nombre_clase: str) -> Any:
    """Importa de forma perezosa una clase de transporte desde ``escpos.printer``."""
    try:
        modulo_printer = importlib.import_module("escpos.printer")
        return getattr(modulo_printer, nombre_clase)
    except Exception as exc:
        raise ErrorImpresionComprobante(
            f"No se pudo cargar la libreria de impresion python-escpos: {exc}"
        ) from exc


def _obtener_backend_usb_libusb1() -> Any | None:
    """Obtiene el backend libusb1 de pyusb usando libusb-package cuando esta disponible."""
    try:
        modulo_libusb1 = importlib.import_module("usb.backend.libusb1")
    except Exception:
        return None

    try:
        modulo_libusb_pkg = importlib.import_module("libusb_package")
        backend = modulo_libusb1.get_backend(
            find_library=modulo_libusb_pkg.find_library
        )
        if backend is not None:
            return backend
    except Exception:
        logger.debug(
            "libusb_package no disponible; intentando backend libusb1 del sistema.",
            exc_info=True,
        )

    try:
        return modulo_libusb1.get_backend()
    except Exception:
        return None


_ERROR_USB_DRIVER_WINDOWS_HINT = (
    " En Windows esto ocurre cuando la impresora usa el driver estándar de Windows "
    "(funciona por fuera del programa) en lugar de WinUSB. Recomendación: en "
    "Configuración del Sistema seleccione el modo 'Impresora de Windows (Spooler RAW)' "
    "y elija su impresora sin instalar Zadig."
)


def _enriquecer_detalle_error_usb(detalle: str) -> str:
    """Agrega una guia accionable para errores conocidos de libusb en Windows."""
    minusculas = detalle.lower()
    if (
        "operation not supported" in minusculas
        or "unimplemented on this platform" in minusculas
    ):
        return f"{detalle}.{_ERROR_USB_DRIVER_WINDOWS_HINT}"
    if "no backend available" in minusculas:
        return (
            f"{detalle}. Verifique que libusb-1.0.dll este incluido en la "
            "instalacion (version v0.1.1+) o cambie al modo 'Impresora de Windows (Spooler RAW)'."
        )
    return detalle


def _cargar_winspool() -> Any:
    """Carga y configura las firmas Win64 seguras de winspool.drv en Windows."""
    if sys.platform != "win32":
        raise ErrorImpresionComprobante(
            "El modo 'Impresora de Windows (Spooler RAW)' solo esta disponible en Windows."
        )
    win_dll = ctypes.WinDLL  # type: ignore[attr-defined]
    winspool = win_dll("winspool.drv", use_last_error=True)
    c_void_p = ctypes.c_void_p
    c_wchar_p = ctypes.c_wchar_p
    c_uint32 = ctypes.c_uint32
    c_int = ctypes.c_int

    winspool.OpenPrinterW.argtypes = [c_wchar_p, ctypes.POINTER(c_void_p), c_void_p]
    winspool.OpenPrinterW.restype = c_int
    winspool.ClosePrinter.argtypes = [c_void_p]
    winspool.ClosePrinter.restype = c_int
    winspool.StartDocPrinterW.argtypes = [c_void_p, c_uint32, c_void_p]
    winspool.StartDocPrinterW.restype = c_uint32
    winspool.EndDocPrinter.argtypes = [c_void_p]
    winspool.EndDocPrinter.restype = c_int
    winspool.StartPagePrinter.argtypes = [c_void_p]
    winspool.StartPagePrinter.restype = c_int
    winspool.EndPagePrinter.argtypes = [c_void_p]
    winspool.EndPagePrinter.restype = c_int
    winspool.WritePrinter.argtypes = [
        c_void_p,
        ctypes.c_char_p,
        c_uint32,
        ctypes.POINTER(c_uint32),
    ]
    winspool.WritePrinter.restype = c_int
    winspool.EnumPrintersW.argtypes = [
        c_uint32,
        c_wchar_p,
        c_uint32,
        c_void_p,
        c_uint32,
        ctypes.POINTER(c_uint32),
        ctypes.POINTER(c_uint32),
    ]
    winspool.EnumPrintersW.restype = c_int
    winspool.GetDefaultPrinterW.argtypes = [c_wchar_p, ctypes.POINTER(c_uint32)]
    winspool.GetDefaultPrinterW.restype = c_int
    return winspool


class _DOC_INFO_1W(ctypes.Structure):
    """Estructura DOC_INFO_1W de la API Win32 Spooler."""

    _fields_ = [
        ("pDocName", ctypes.c_wchar_p),
        ("pOutputFile", ctypes.c_wchar_p),
        ("pDatatype", ctypes.c_wchar_p),
    ]


class _PRINTER_INFO_4W(ctypes.Structure):
    """Estructura PRINTER_INFO_4W (consulta rapida local sin consultar impresoras de red)."""

    _fields_ = [
        ("pPrinterName", ctypes.c_wchar_p),
        ("pServerName", ctypes.c_wchar_p),
        ("Attributes", ctypes.c_uint32),
    ]


def obtener_impresora_predeterminada_windows() -> str | None:
    """Devuelve el nombre de la impresora predeterminada de Windows o None si no esta disponible."""
    if sys.platform != "win32":
        return None
    try:
        winspool = _cargar_winspool()
        tamano = ctypes.c_uint32(0)
        winspool.GetDefaultPrinterW(None, ctypes.byref(tamano))
        if tamano.value == 0:
            return None
        buf = ctypes.create_unicode_buffer(tamano.value)
        if winspool.GetDefaultPrinterW(buf, ctypes.byref(tamano)):
            nombre = buf.value.strip()
            return nombre or None
    except Exception:
        logger.debug(
            "No se pudo consultar la impresora predeterminada de Windows.",
            exc_info=True,
        )
    return None


def listar_impresoras_windows() -> list[str]:
    """Lista los nombres de las impresoras instaladas en Windows usando winspool.drv (sin dependencias externas)."""
    if sys.platform != "win32":
        return []
    try:
        winspool = _cargar_winspool()
        flags = 0x00000002 | 0x00000004  # PRINTER_ENUM_LOCAL | PRINTER_ENUM_CONNECTIONS
        necesarios = ctypes.c_uint32(0)
        cantidad = ctypes.c_uint32(0)
        winspool.EnumPrintersW(
            flags, None, 4, None, 0, ctypes.byref(necesarios), ctypes.byref(cantidad)
        )
        if necesarios.value == 0:
            return []
        buffer = ctypes.create_string_buffer(necesarios.value)
        ok = winspool.EnumPrintersW(
            flags,
            None,
            4,
            buffer,
            necesarios.value,
            ctypes.byref(necesarios),
            ctypes.byref(cantidad),
        )
        if not ok or cantidad.value == 0:
            return []
        array_info = ctypes.cast(
            buffer, ctypes.POINTER(_PRINTER_INFO_4W * cantidad.value)
        ).contents
        nombres = [
            str(info.pPrinterName).strip()
            for info in array_info
            if info.pPrinterName and str(info.pPrinterName).strip()
        ]
        return sorted(dict.fromkeys(nombres))
    except Exception:
        logger.debug("No se pudieron enumerar las impresoras de Windows.", exc_info=True)
        return []


class DispositivoWindowsRaw:
    """Transporte ESC/POS nativo via Spooler RAW de Windows (winspool.drv) sin requerir Zadig ni WinUSB."""

    _ESC_INIT_CP850: bytes = b"\x1b@\x1bt\x02"
    _GS_CORTE_PARCIAL: bytes = b"\n\n\n\x1dV\x42\x00"

    def __init__(
        self,
        nombre_impresora: str,
        *,
        nombre_documento: str = "Ticket Sistema Indumentaria",
        codificacion: str = "cp850",
        enviador_raw: Callable[[str, bytes, str], None] | None = None,
    ) -> None:
        limpio = nombre_impresora.strip()
        if not limpio:
            raise ErrorImpresionComprobante(
                "Debe indicar el nombre de la impresora instalada en Windows."
            )
        self._nombre_impresora = limpio
        self._nombre_documento = nombre_documento
        self._codificacion = codificacion
        self._enviador_raw = enviador_raw
        self._buffer = bytearray(self._ESC_INIT_CP850)
        self._tiene_datos = False

    @property
    def nombre_impresora(self) -> str:
        """Nombre exacto de la impresora en el Spooler de Windows."""
        return self._nombre_impresora

    def open(self) -> None:
        """Verifica que la impresora exista y se pueda abrir en el Spooler de Windows."""
        if self._enviador_raw is not None:
            return
        winspool = _cargar_winspool()
        handle = ctypes.c_void_p()
        if not winspool.OpenPrinterW(
            self._nombre_impresora, ctypes.byref(handle), None
        ):
            codigo_err = ctypes.get_last_error()  # type: ignore[attr-defined]
            raise ErrorImpresionComprobante(
                f"No se pudo abrir la impresora de Windows '{self._nombre_impresora}' "
                f"(error Win32 {codigo_err}). Verifique que el nombre coincida con el Panel de Control."
            )
        winspool.ClosePrinter(handle)

    def text(self, txt: str) -> None:
        """Agrega texto codificado en pagina de codigos termica (CP850) al trabajo RAW."""
        if not txt:
            return
        normalizado = txt.replace("\r\n", "\n").replace("\r", "\n")
        self._buffer.extend(normalizado.encode(self._codificacion, errors="replace"))
        self._tiene_datos = True

    def qr(self, content: str, *, size: int = 4, native: bool = True) -> None:
        """Agrega un codigo QR nativo ESC/POS (GS ( k, Modelo 2, nivel M) centrado al trabajo RAW."""
        _ = native
        if not content:
            return
        tamano = max(1, min(16, int(size)))
        datos = content.encode("utf-8")
        longitud = len(datos) + 3
        if longitud > 65535:
            raise ErrorImpresionComprobante(
                "El contenido del codigo QR excede el maximo permitido por ESC/POS."
            )
        p_l = longitud & 0xFF
        p_h = (longitud >> 8) & 0xFF
        self._buffer.extend(b"\x1ba\x01")
        self._buffer.extend(b"\x1d(k\x04\x00\x31\x41\x32\x00")
        self._buffer.extend(bytes([0x1D, 0x28, 0x6B, 0x03, 0x00, 0x31, 0x43, tamano]))
        self._buffer.extend(b"\x1d(k\x03\x00\x31\x45\x31")
        self._buffer.extend(
            bytes([0x1D, 0x28, 0x6B, p_l, p_h, 0x31, 0x50, 0x30]) + datos
        )
        self._buffer.extend(b"\x1d(k\x03\x00\x31\x51\x30")
        self._buffer.extend(b"\n\x1ba\x00")
        self._tiene_datos = True

    def cut(self) -> None:
        """Agrega el comando ESC/POS de avance y corte de papel y despacha el trabajo al Spooler."""
        self._buffer.extend(self._GS_CORTE_PARCIAL)
        self._tiene_datos = True
        self._despachar_buffer()

    def close(self) -> None:
        """Despacha cualquier contenido pendiente en buffer y reinicia el estado."""
        if self._tiene_datos:
            self._despachar_buffer()

    def _despachar_buffer(self) -> None:
        datos = bytes(self._buffer)
        self._buffer = bytearray(self._ESC_INIT_CP850)
        self._tiene_datos = False

        if self._enviador_raw is not None:
            self._enviador_raw(self._nombre_impresora, datos, self._nombre_documento)
            return

        winspool = _cargar_winspool()
        get_last_error = ctypes.get_last_error  # type: ignore[attr-defined]
        handle = ctypes.c_void_p()
        if not winspool.OpenPrinterW(
            self._nombre_impresora, ctypes.byref(handle), None
        ):
            codigo_err = get_last_error()
            raise ErrorImpresionComprobante(
                f"No se pudo abrir la impresora de Windows '{self._nombre_impresora}' "
                f"(error Win32 {codigo_err})."
            )
        doc_iniciado = False
        pagina_iniciada = False
        try:
            doc_info = _DOC_INFO_1W(
                pDocName=self._nombre_documento,
                pOutputFile=None,
                pDatatype="RAW",
            )
            job_id = winspool.StartDocPrinterW(handle, 1, ctypes.byref(doc_info))
            if job_id == 0:
                codigo_err = get_last_error()
                raise ErrorImpresionComprobante(
                    f"Windows rechazo iniciar el trabajo RAW en '{self._nombre_impresora}' "
                    f"(error Win32 {codigo_err})."
                )
            doc_iniciado = True
            if not winspool.StartPagePrinter(handle):
                codigo_err = get_last_error()
                raise ErrorImpresionComprobante(
                    f"Error al iniciar pagina RAW en '{self._nombre_impresora}' "
                    f"(error Win32 {codigo_err})."
                )
            pagina_iniciada = True
            escritos = ctypes.c_uint32(0)
            if not winspool.WritePrinter(
                handle, datos, len(datos), ctypes.byref(escritos)
            ):
                codigo_err = get_last_error()
                raise ErrorImpresionComprobante(
                    f"Error al enviar datos RAW a '{self._nombre_impresora}' "
                    f"(error Win32 {codigo_err})."
                )
        finally:
            if pagina_iniciada:
                winspool.EndPagePrinter(handle)
            if doc_iniciado:
                winspool.EndDocPrinter(handle)
            winspool.ClosePrinter(handle)


def crear_dispositivo_windows_escpos(
    *,
    nombre_impresora: str | None = None,
) -> DispositivoEscpos:
    """Instancia el adaptador nativo de Spooler RAW de Windows (sin Zadig ni WinUSB)."""
    nombre = (nombre_impresora or "").strip() or (
        obtener_impresora_predeterminada_windows() or ""
    )
    if not nombre:
        raise ErrorImpresionComprobante(
            "No se indico el nombre de la impresora de Windows ni se encontro una impresora predeterminada."
        )
    return DispositivoWindowsRaw(nombre_impresora=nombre)


def crear_dispositivo_usb_escpos(
    *,
    id_vendor: int | None,
    id_product: int | None,
    in_ep: int = 0x82,
    out_ep: int = 0x01,
) -> DispositivoEscpos:
    """Instancia el adaptador USB de python-escpos de forma perezosa."""
    if id_vendor is None or id_product is None:
        raise ErrorImpresionComprobante(
            "La impresora termica USB requiere configurar IMPRESORA_USB_ID_VENDOR e IMPRESORA_USB_ID_PRODUCT."
        )
    clase_usb = _cargar_clase_escpos("Usb")

    kwargs_usb: dict[str, Any] = {
        "idVendor": id_vendor,
        "idProduct": id_product,
        "in_ep": in_ep,
        "out_ep": out_ep,
    }
    backend_usb = _obtener_backend_usb_libusb1()
    if backend_usb is not None:
        kwargs_usb["usb_args"] = {"backend": backend_usb}

    try:
        dispositivo: DispositivoEscpos = clase_usb(**kwargs_usb)
        return dispositivo
    except Exception as exc:
        detalle = _enriquecer_detalle_error_usb(str(exc))
        raise ErrorImpresionComprobante(
            f"No se pudo conectar con la impresora termica USB "
            f"(vendor=0x{id_vendor:04x}, product=0x{id_product:04x}): {detalle}"
        ) from exc


def crear_dispositivo_red_escpos(
    *,
    host: str | None,
    port: int = 9100,
    timeout: float = 5.0,
) -> DispositivoEscpos:
    """Instancia el adaptador de red TCP/IP de python-escpos de forma perezosa."""
    host_limpio = (host or "").strip()
    if not host_limpio:
        raise ErrorImpresionComprobante(
            "La impresora termica de red requiere configurar IMPRESORA_RED_HOST."
        )
    if not 1 <= port <= 65535:
        raise ErrorImpresionComprobante(
            f"Puerto de impresora de red invalido: {port}. Debe estar entre 1 y 65535."
        )
    if timeout <= 0:
        raise ErrorImpresionComprobante(
            f"Timeout de impresora de red invalido: {timeout}. Debe ser mayor a 0."
        )

    clase_red = _cargar_clase_escpos("Network")

    try:
        dispositivo: DispositivoEscpos = clase_red(
            host=host_limpio,
            port=port,
            timeout=timeout,
        )
        return dispositivo
    except Exception as exc:
        raise ErrorImpresionComprobante(
            f"No se pudo conectar con la impresora termica de red "
            f"({host_limpio}:{port}): {exc}"
        ) from exc


class ImpresoraTermicaEscpos:
    """Implementacion de la interfaz ``Impresion`` para impresora termica USB o de red de 80 mm con python-escpos."""

    def __init__(
        self,
        *,
        datos_comercio: DatosComercioImpresion | None = None,
        fabrica_dispositivo: Callable[[], DispositivoEscpos] | None = None,
        modo: ModoImpresion | None = None,
        windows_nombre: str | None = None,
        id_vendor: int | None = None,
        id_product: int | None = None,
        in_ep: int = 0x82,
        out_ep: int = 0x01,
        red_host: str | None = None,
        red_puerto: int = 9100,
        red_timeout: float = 5.0,
    ) -> None:
        self._formateador = FormateadorComprobanteTermico(datos_comercio)
        if fabrica_dispositivo is not None:
            self._fabrica_dispositivo = fabrica_dispositivo
        elif modo == ModoImpresion.WINDOWS or (
            modo is None
            and windows_nombre is not None
            and red_host is None
            and id_vendor is None
        ):
            self._fabrica_dispositivo = lambda: crear_dispositivo_windows_escpos(
                nombre_impresora=windows_nombre
            )
        elif modo == ModoImpresion.RED or (
            modo is None and red_host is not None and id_vendor is None
        ):
            self._fabrica_dispositivo = lambda: crear_dispositivo_red_escpos(
                host=red_host,
                port=red_puerto,
                timeout=red_timeout,
            )
        else:
            self._fabrica_dispositivo = lambda: crear_dispositivo_usb_escpos(
                id_vendor=id_vendor,
                id_product=id_product,
                in_ep=in_ep,
                out_ep=out_ep,
            )

    @classmethod
    def desde_configuracion(
        cls,
        cfg: Configuracion,
        *,
        fabrica_dispositivo: Callable[[], DispositivoEscpos] | None = None,
    ) -> "ImpresoraTermicaEscpos":
        """Crea la impresora termica a partir de la Configuracion general del sistema."""
        return cls(
            datos_comercio=DatosComercioImpresion.desde_configuracion(cfg),
            fabrica_dispositivo=fabrica_dispositivo,
            modo=cfg.impresora_modo,
            windows_nombre=cfg.impresora_windows_nombre,
            id_vendor=cfg.impresora_usb_id_vendor,
            id_product=cfg.impresora_usb_id_product,
            in_ep=cfg.impresora_usb_in_ep,
            out_ep=cfg.impresora_usb_out_ep,
            red_host=cfg.impresora_red_host,
            red_puerto=cfg.impresora_red_puerto,
            red_timeout=cfg.impresora_red_timeout,
        )

    @property
    def formateador(self) -> FormateadorComprobanteTermico:
        """Devuelve el formateador de comprobantes termicos asociado."""
        return self._formateador

    def imprimir_comprobante(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> None:
        """Formatea y envia a la impresora termica USB el comprobante (y la Nota de Credito B si es un cambio facturado)."""
        comprobantes_a_emitir: list[ComprobanteFormateado] = []
        if (
            venta.es_cambio
            and venta.nota_credito is not None
            and comprobante.id != venta.nota_credito.id
        ):
            comprobantes_a_emitir.append(
                self._formateador.formatear(venta.nota_credito, venta)
            )
        comprobantes_a_emitir.append(
            self._formateador.formatear(comprobante, venta)
        )

        dispositivo = self._fabrica_dispositivo()
        try:
            for doc in comprobantes_a_emitir:
                dispositivo.text(doc.texto)
                if doc.qr_url:
                    imprimir_qr = getattr(dispositivo, "qr", None)
                    if callable(imprimir_qr):
                        try:
                            imprimir_qr(doc.qr_url, size=4, native=True)
                        except TypeError:
                            imprimir_qr(doc.qr_url)
                        except Exception as exc_qr:
                            logger.warning(
                                "No se pudo imprimir el codigo QR nativo en la impresora (%s); "
                                "se continua con el resto del comprobante.",
                                exc_qr,
                            )
                dispositivo.cut()
                logger.info(
                    "Comprobante impreso en impresora termica (tipo=%s, nro=%d, venta_id=%s).",
                    doc.tipo_comprobante,
                    doc.numero_comprobante,
                    doc.venta_id,
                )
        except ErrorImpresionComprobante:
            raise
        except Exception as exc:
            detalle = _enriquecer_detalle_error_usb(str(exc))
            raise ErrorImpresionComprobante(
                f"Fallo al enviar datos a la impresora termica: {detalle}"
            ) from exc
        finally:
            cerrar = getattr(dispositivo, "close", None)
            if callable(cerrar):
                try:
                    cerrar()
                except Exception:
                    logger.debug(
                        "Error menor al cerrar la conexion de la impresora.",
                        exc_info=True,
                    )


class DobleImpresion:
    """Doble de prueba para la interfaz requerida ``Impresion`` (permite desarrollar y probar sin impresora)."""

    def __init__(
        self,
        *,
        datos_comercio: DatosComercioImpresion | None = None,
    ) -> None:
        self._formateador = FormateadorComprobanteTermico(datos_comercio)
        self.comprobantes_impresos: list[tuple[DatosComprobanteVenta, DatosVenta]] = []
        self.tickets_formateados: list[ComprobanteFormateado] = []
        self.fallar_impresion: bool = False
        self.mensaje_falla: str = "Impresora termica USB desconectada o sin papel"

    @property
    def formateador(self) -> FormateadorComprobanteTermico:
        """Devuelve el formateador termico utilizado por el doble de prueba."""
        return self._formateador

    def imprimir_comprobante(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> None:
        """Registra en memoria el comprobante emitido y su formato termico de 80 mm para verificacion en pruebas."""
        if self.fallar_impresion:
            raise ErrorImpresionComprobante(self.mensaje_falla)

        if (
            venta.es_cambio
            and venta.nota_credito is not None
            and comprobante.id != venta.nota_credito.id
        ):
            self.tickets_formateados.append(
                self._formateador.formatear(venta.nota_credito, venta)
            )

        self.tickets_formateados.append(
            self._formateador.formatear(comprobante, venta)
        )
        self.comprobantes_impresos.append((comprobante, venta))


assert isinstance(DobleImpresion(), Impresion)


def crear_proveedor_impresion_desde_configuracion(
    configuracion: Configuracion,
) -> Impresion:
    """Construye el proveedor de impresion termica (Windows RAW, USB o red) o el doble en memoria segun la configuracion."""
    if (
        configuracion.impresora_modo == ModoImpresion.WINDOWS
        or (
            configuracion.impresora_modo == ModoImpresion.RED
            and configuracion.impresora_red_host
        )
        or (
            configuracion.impresora_modo == ModoImpresion.USB
            and configuracion.impresora_usb_id_vendor is not None
            and configuracion.impresora_usb_id_product is not None
        )
    ):
        return ImpresoraTermicaEscpos.desde_configuracion(configuracion)
    return DobleImpresion(
        datos_comercio=DatosComercioImpresion.desde_configuracion(configuracion)
    )


def generar_vista_previa_ticket(
    datos_comercio: DatosComercioImpresion,
) -> str:
    """Genera una representacion visual de ejemplo de ticket termico con los datos del comercio provistos."""
    formateador = FormateadorComprobanteTermico(datos_comercio)
    ancho = formateador.ancho_columnas
    sep_doble = "=" * ancho
    sep_simple = "-" * ancho

    lineas: list[str] = [
        sep_doble,
        formateador._centrar(datos_comercio.nombre_comercio),
        formateador._centrar(datos_comercio.razon_social),
        formateador._dos_columnas("CUIT:", datos_comercio.cuit),
        formateador._ajustar_linea(f"Domicilio: {datos_comercio.domicilio}"),
        formateador._ajustar_linea(f"Cond. IVA: {datos_comercio.condicion_iva}"),
        *formateador._bloque_emisor_fiscal(),
        sep_simple,
        formateador._centrar("TICKET DE VENTA (EJEMPLO)"),
        sep_simple,
        formateador._dos_columnas("Ticket Nro:", "00001-00000042"),
        formateador._dos_columnas("Fecha:", "08/11/2026 15:30:00"),
        formateador._centrar("A CONSUMIDOR FINAL"),
        sep_simple,
        formateador._ajustar_linea("REM-001 Remera Estampada (M)"),
        formateador._dos_columnas("  2 x $ 15.000,00", "$ 30.000,00"),
        formateador._ajustar_linea("PAN-002 Jean Slim Fit (42)"),
        formateador._dos_columnas("  1 x $ 45.000,00", "$ 45.000,00"),
        sep_simple,
        formateador._dos_columnas("TOTAL:", "$ 75.000,00"),
        sep_simple,
        formateador._ajustar_linea("Medios de pago:"),
        formateador._dos_columnas("  Efectivo", "$ 30.000,00"),
        formateador._dos_columnas("  Tarjeta Débito", "$ 45.000,00"),
    ]
    if datos_comercio.condicion_iva.strip() == "IVA Responsable Inscripto":
        lineas.extend(formateador._bloque_transparencia_fiscal(Decimal("75000.00")))
    lineas.append(sep_simple)
    for fragmento in formateador._dividir_texto(datos_comercio.leyenda_pie):
        lineas.append(formateador._centrar(fragmento))
    lineas.append(sep_doble)
    return "\n".join(lineas)

