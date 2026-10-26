"""Excepciones de dominio de la parte Ventas de la Logica de negocio (CU 6.1, 6.2, 6.10, 6.11 y 6.14)."""

from decimal import Decimal
from uuid import UUID


class ErrorVentas(Exception):
    """Excepcion base de la parte Ventas."""


class ErrorDatosVentaInvalidos(ErrorVentas):
    """Se lanza cuando los datos de productos, cantidades, precios, descuentos o pagos son invalidos."""


class ErrorVentaEnCursoNoEncontrada(ErrorVentas):
    """Se lanza cuando se intenta operar sobre una venta en curso inexistente, ya confirmada o cancelada."""


class ErrorVentaNoEncontrada(ErrorVentas):
    """Se lanza cuando la venta buscada no existe en el historial (CU 6.2 Ext 2a y CU 6.10 Ext 2a)."""


class ErrorVentaYaAnulada(ErrorVentas):
    """Se lanza cuando se intenta anular o cambiar una venta que ya fue anulada (CU 6.10 Ext 3a)."""


class ErrorCambioEnCursoNoEncontrado(ErrorVentas):
    """Se lanza cuando se intenta operar sobre un cambio en curso inexistente, ya confirmado o cancelado."""


class ErrorPrendaDevueltaInvalida(ErrorVentas):
    """Se lanza cuando la prenda indicada para devolver no pertenece a la venta original o no existe en el catalogo."""


class ErrorPrendaYaDevuelta(ErrorPrendaDevueltaInvalida):
    """Se lanza cuando se intenta realizar un segundo cambio sobre una prenda ya devuelta (CU 6.2)."""

    def __init__(self, codigo_producto: str, mensaje: str | None = None) -> None:
        self.codigo_producto = codigo_producto
        texto = (
            mensaje
            if mensaje is not None
            else f"La prenda con codigo '{codigo_producto}' ya fue devuelta en un cambio anterior."
        )
        super().__init__(texto)


class ErrorCambioMenorAlSaldo(ErrorVentas):
    """Se lanza cuando el total de la nueva compra es menor al saldo a favor (CU 6.2 Ext 7a)."""

    def __init__(
        self,
        *,
        saldo_a_favor: Decimal,
        total_nuevo: Decimal,
    ) -> None:
        self.saldo_a_favor = saldo_a_favor
        self.total_nuevo = total_nuevo
        self.faltante = saldo_a_favor - total_nuevo
        super().__init__(
            f"El total de las prendas nuevas ({total_nuevo}) no cubre el saldo a favor "
            f"({saldo_a_favor}). Faltante para cubrir el saldo: {self.faltante}. "
            "No se admite cambiar por una prenda mas barata ni hay reintegro en efectivo."
        )


class ErrorCancelacionCambioConNotaCreditoEmitida(ErrorVentas):
    """Se lanza cuando se intenta cancelar un cambio o cambiar la prenda devuelta tras emitir la Nota de Credito B en ARCA."""


class ErrorProductoNoDisponibleVenta(ErrorVentas):
    """Se lanza cuando el codigo no existe o el producto esta desactivado (CU 6.1 Extension 2a)."""

    def __init__(self, codigo_producto: str, mensaje: str | None = None) -> None:
        self.codigo_producto = codigo_producto
        texto = (
            mensaje
            if mensaje is not None
            else (
                f"El producto con codigo '{codigo_producto}' no existe en el catalogo "
                "o se encuentra desactivado."
            )
        )
        super().__init__(texto)


class ErrorStockInsuficienteVenta(ErrorVentas):
    """Se lanza cuando el producto tiene stock 0 o insuficiente para la venta (CU 6.1 Extension 2b)."""

    def __init__(
        self,
        codigo_producto: str,
        stock_disponible: int,
        cantidad_solicitada: int,
        *,
        ofrece_ajuste_stock: bool,
    ) -> None:
        self.codigo_producto = codigo_producto
        self.stock_disponible = stock_disponible
        self.cantidad_solicitada = cantidad_solicitada
        self.ofrece_ajuste_stock = ofrece_ajuste_stock

        detalle_rol = (
            " Puede realizar un ajuste de stock para continuar con la venta."
            if ofrece_ajuste_stock
            else ""
        )
        super().__init__(
            f"Stock insuficiente para el producto '{codigo_producto}': "
            f"disponible={stock_disponible}, solicitado={cantidad_solicitada}.{detalle_rol}"
        )


class ErrorPagoInvalidoVenta(ErrorVentas):
    """Excepcion base para errores al registrar o verificar pagos (Subfuncion 6.14)."""


class ErrorPagoInsuficiente(ErrorPagoInvalidoVenta):
    """Se lanza cuando la suma de los pagos no cubre el total de la venta (CU 6.1 Extension 6a)."""

    def __init__(
        self,
        total_venta: Decimal,
        total_pagado: Decimal,
    ) -> None:
        self.total_venta = total_venta
        self.total_pagado = total_pagado
        self.faltante = total_venta - total_pagado
        super().__init__(
            f"Los pagos registrados ({total_pagado}) no cubren el total de la venta "
            f"({total_venta}). Faltante: {self.faltante}."
        )


class ErrorPagoExcedeTotal(ErrorPagoInvalidoVenta):
    """Se lanza cuando la suma de los pagos supera el total de la venta (Subfuncion 6.14)."""

    def __init__(
        self,
        total_venta: Decimal,
        total_pagado: Decimal,
    ) -> None:
        self.total_venta = total_venta
        self.total_pagado = total_pagado
        self.excedente = total_pagado - total_venta
        super().__init__(
            f"Los pagos registrados ({total_pagado}) superan el total de la venta "
            f"({total_venta}). Excedente: {self.excedente}."
        )


class ErrorComprobanteNoSoportado(ErrorVentas):
    """Se lanza cuando se solicita un comprobante no disponible sin integracion con ARCA."""


class ErrorEmisionComprobanteARCA(ErrorVentas):
    """Excepcion base cuando ARCA no responde o rechaza un comprobante fiscal (Subfuncion 6.14)."""

    def __init__(
        self,
        mensaje: str,
        *,
        causa: str,
        puede_reintentar: bool,
        puede_emitir_ticket_no_fiscal: bool,
    ) -> None:
        self.causa = causa
        self.puede_reintentar = puede_reintentar
        self.puede_emitir_ticket_no_fiscal = puede_emitir_ticket_no_fiscal
        super().__init__(mensaje)


class ErrorEmisionFacturaARCA(ErrorEmisionComprobanteARCA):
    """Se lanza cuando ARCA falla al facturar una venta; ofrece reintentar o emitir ticket no fiscal (CU 6.1 Ext 7a)."""

    def __init__(
        self,
        *,
        venta_id: UUID | None,
        causa: str,
    ) -> None:
        self.venta_id = venta_id
        super().__init__(
            f"No se pudo autorizar la Factura B ante ARCA ({causa}). "
            "Puede reintentar la emision fiscal o continuar emitiendo un ticket no fiscal.",
            causa=causa,
            puede_reintentar=True,
            puede_emitir_ticket_no_fiscal=True,
        )


class ErrorEmisionNotaCreditoARCA(ErrorEmisionComprobanteARCA):
    """Se lanza cuando ARCA falla al emitir una Nota de Credito B; solo ofrece reintentar (Subfuncion 6.14)."""

    def __init__(
        self,
        *,
        causa: str,
    ) -> None:
        super().__init__(
            f"No se pudo autorizar la Nota de Credito B ante ARCA ({causa}). "
            "Para una nota de credito solo se permite reintentar.",
            causa=causa,
            puede_reintentar=True,
            puede_emitir_ticket_no_fiscal=False,
        )


class ErrorImpresionComprobante(ErrorVentas):
    """Se lanza cuando ocurre un fallo al comunicar o imprimir en la impresora termica."""


class ErrorPromocionNoEncontrada(ErrorVentas):
    """Se lanza cuando la promocion buscada no existe en la base de datos (CU 6.11)."""


class ErrorPromocionInvalida(ErrorVentas):
    """Se lanza cuando los datos de la promocion o su fecha limite son invalidos (CU 6.11 Extension 3a)."""


class ErrorPromocionDuplicada(ErrorVentas):
    """Se lanza cuando ya existe una promocion activa vigente con el mismo nombre y cuotas (CU 6.11 Extension 3b)."""


class ErrorPromocionNoVigente(ErrorPagoInvalidoVenta):
    """Se lanza cuando se intenta pagar en cuotas con una promocion vencida o desactivada (CU 6.11 y 6.14)."""

