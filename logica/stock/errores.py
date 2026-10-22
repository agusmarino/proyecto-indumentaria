"""Excepciones de dominio de la parte Stock de la Logica de negocio (CU 6.8 y 6.9)."""


class ErrorStock(Exception):
    """Excepcion base de la parte Stock."""


class ErrorProductoStockNoEncontrado(ErrorStock):
    """Se lanza cuando el codigo de producto buscado no existe en el catalogo (CU 6.9 Extension 2a)."""


class ErrorProductoInexistenteEnRecepcion(ErrorStock):
    """Se lanza cuando un item de recepcion trae un codigo inexistente sin datos para su alta (CU 6.8 Extension 4a)."""

    def __init__(self, codigo_producto: str, mensaje: str | None = None) -> None:
        self.codigo_producto = codigo_producto
        texto = (
            mensaje
            if mensaje is not None
            else (
                f"El codigo de producto '{codigo_producto}' no existe en el catalogo "
                "y requiere los datos obligatorios para darlo de alta en el momento."
            )
        )
        super().__init__(texto)


class ErrorDatosStockInvalidos(ErrorStock):
    """Se lanza cuando las cantidades, motivos o datos de la recepcion/ajuste son invalidos (CU 6.9 Extension 4a)."""


class ErrorBoletaDuplicada(ErrorStock):
    """Se lanza cuando se intenta registrar dos veces la misma boleta de proveedor (CU 6.8)."""


class ErrorStockInsuficiente(ErrorStock):
    """Se lanza cuando se intenta descontar stock de un producto con disponibilidad 0 o insuficiente (CU 6.1 Extension 2b)."""

    def __init__(
        self,
        codigo_producto: str,
        stock_disponible: int,
        cantidad_solicitada: int,
    ) -> None:
        self.codigo_producto = codigo_producto
        self.stock_disponible = stock_disponible
        self.cantidad_solicitada = cantidad_solicitada
        super().__init__(
            f"Stock insuficiente para el producto '{codigo_producto}': "
            f"disponible={stock_disponible}, solicitado={cantidad_solicitada}."
        )
