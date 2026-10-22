"""Excepciones de dominio de la parte Ventas de la Logica de negocio (CU 6.1 y 6.14)."""

from decimal import Decimal


class ErrorVentas(Exception):
    """Excepcion base de la parte Ventas."""


class ErrorDatosVentaInvalidos(ErrorVentas):
    """Se lanza cuando los datos de productos, cantidades, precios, descuentos o pagos son invalidos."""


class ErrorVentaEnCursoNoEncontrada(ErrorVentas):
    """Se lanza cuando se intenta operar sobre una venta en curso inexistente, ya confirmada o cancelada."""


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
