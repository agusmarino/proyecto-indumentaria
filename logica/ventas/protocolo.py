"""Protocolos de la parte Ventas de la Logica de negocio (Tabla 2.3 y CU 6.1, 6.2, 6.10, 6.11, 6.14)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Protocol, runtime_checkable
from uuid import UUID

from configuracion import Configuracion
from integracion_arca.modelos import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    ComprobanteAsociadoARCA,
    ComprobanteEmitidoARCA,
)
from integracion_arca.protocolo import EmisionComprobantes
from logica.caja.modelos import MedioPago
from logica.stock.modelos import DatosAjusteStock
from logica.ventas.modelos import (
    DatosAnulacionVenta,
    DatosCambio,
    DatosCambioEnCurso,
    DatosComprobanteVenta,
    DatosPagoVenta,
    DatosPromocion,
    DatosVenta,
    DatosVentaEnCurso,
    ItemVentaEntrada,
    TipoComprobanteVenta,
)


@runtime_checkable
class Impresion(Protocol):
    """Interfaz requerida por Ventas para el sistema de impresion y la impresora termica."""

    def imprimir_comprobante(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> None:
        """Emite o imprime el comprobante de la venta para entregarlo al cliente (CU 6.1 paso 9, CU 6.2 paso 13)."""
        ...


@runtime_checkable
class GestionVentas(Protocol):
    """Interfaz provista por Ventas y requerida por Interfaz de usuario (CU 6.1, 6.2, 6.10 y 6.14)."""

    def iniciar_venta(
        self,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Inicia una nueva venta verificando caja abierta y permisos del actor (CU 6.1 paso 1)."""
        ...

    def obtener_venta_en_curso(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Devuelve el estado actual de una venta en curso."""
        ...

    def agregar_producto_a_venta(
        self,
        venta_id: UUID,
        codigo_producto: str,
        cantidad: int = 1,
        *,
        actor_id: UUID,
        precio_unitario: Decimal | None = None,
        porcentaje_descuento: Decimal | None = None,
        monto_descuento_unitario: Decimal | None = None,
    ) -> DatosVentaEnCurso:
        """Agrega un producto por codigo, verifica stock y recalcula el total (CU 6.1 pasos 2 y 3)."""
        ...

    def quitar_producto_de_venta(
        self,
        venta_id: UUID,
        codigo_producto: str,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Quita un renglon de producto de la venta en curso y recalcula el total."""
        ...

    def actualizar_cantidad_producto_en_venta(
        self,
        venta_id: UUID,
        codigo_producto: str,
        cantidad_nueva: int,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Actualiza la cantidad de un renglon en la venta en curso (o lo quita si es 0) verificando stock."""
        ...

    def aplicar_descuento_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        porcentaje_descuento: Decimal | None = None,
        monto_descuento: Decimal | None = None,
    ) -> DatosVentaEnCurso:
        """Aplica o actualiza un descuento global sobre la venta en curso sin alterar el catalogo."""
        ...

    def seleccionar_comprobante_venta(
        self,
        venta_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str,
        *,
        actor_id: UUID,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosVentaEnCurso:
        """Elige el tipo de comprobante (factura_b o ticket_no_fiscal) para la venta en curso (CU 6.1 paso 4)."""
        ...

    def registrar_pago_en_venta(
        self,
        venta_id: UUID,
        medio_pago: MedioPago | str,
        importe: Decimal,
        *,
        actor_id: UUID,
        promocion_id: UUID | None = None,
    ) -> DatosVentaEnCurso:
        """Registra un medio de pago y su importe en la venta en curso (CU 6.1 paso 5 y Subfuncion 6.14)."""
        ...

    def reemplazar_pagos_en_venta(
        self,
        venta_id: UUID,
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]],
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Reemplaza los pagos de la venta en curso (permite ajustar pagos tras la Extension 6a)."""
        ...

    def confirmar_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]] | None = None,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
        doc_tipo: int | None = None,
        doc_nro: int | None = None,
    ) -> DatosVenta:
        """Verifica pagos, solicita CAE si es factura_b, registra la venta, descuenta stock y emite comprobante (CU 6.1 pasos 6 a 9)."""
        ...

    def cancelar_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
    ) -> None:
        """Cancela una venta en curso sin registrar nada ni descontar stock (CU 6.1 Extension 2c)."""
        ...

    def ajustar_stock_desde_venta(
        self,
        codigo_producto: str,
        cantidad_nueva: int,
        motivo: str = "Ajuste desde venta por stock 0",
        *,
        actor_id: UUID,
    ) -> DatosAjusteStock:
        """Permite al Administrador ajustar el stock de un producto bloqueado en la venta (CU 6.1 Extension 2b)."""
        ...

    def realizar_venta(
        self,
        items: Sequence[ItemVentaEntrada | tuple[str, int]],
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]],
        *,
        actor_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str = TipoComprobanteVenta.TICKET_NO_FISCAL,
        porcentaje_descuento_global: Decimal | None = None,
        monto_descuento_global: Decimal | None = None,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosVenta:
        """Ejecuta el flujo completo de una venta en una sola operacion (CU 6.1)."""
        ...

    def emitir_nota_credito_fiscal(
        self,
        *,
        importe_total: Decimal,
        factura_asociada: ComprobanteAsociadoARCA | DatosComprobanteVenta,
        actor_id: UUID,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> ComprobanteEmitidoARCA:
        """Emite una Nota de Credito B ante ARCA vinculada a una Factura B; si falla solo ofrece reintentar (Subfuncion 6.14)."""
        ...

    def obtener_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosVenta:
        """Busca y devuelve el detalle de una venta registrada por su id (CU 6.2 paso 2 y CU 6.10 paso 2)."""
        ...

    def buscar_venta_por_comprobante(
        self,
        numero_comprobante: int,
        *,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
        punto_venta: int | None = None,
        actor_id: UUID,
    ) -> DatosVenta:
        """Busca una venta registrada por su numero y tipo de comprobante (CU 6.2 paso 2 y CU 6.10 paso 2)."""
        ...

    def iniciar_cambio(
        self,
        *,
        actor_id: UUID,
        venta_origen_id: UUID | None = None,
        codigo_prenda_devuelta: str | None = None,
        es_anterior_al_sistema: bool = False,
        saldo_a_favor_manual: Decimal | None = None,
    ) -> DatosCambioEnCurso:
        """Inicia un cambio de mercaderia verificando caja abierta y permisos (CU 6.2 pasos 1 a 5 y Ext 2c)."""
        ...

    def obtener_cambio_en_curso(
        self,
        cambio_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Devuelve el estado actual de un cambio en curso."""
        ...

    def seleccionar_prenda_devuelta_en_cambio(
        self,
        cambio_id: UUID,
        codigo_prenda_devuelta: str,
        *,
        actor_id: UUID,
        venta_origen_id: UUID | None = None,
        es_anterior_al_sistema: bool = False,
        saldo_a_favor_manual: Decimal | None = None,
    ) -> DatosCambioEnCurso:
        """Selecciona la prenda a devolver y calcula el saldo a favor (CU 6.2 pasos 2 a 5 y Ext 2c)."""
        ...

    def agregar_producto_a_cambio(
        self,
        cambio_id: UUID,
        codigo_producto: str,
        cantidad: int = 1,
        *,
        actor_id: UUID,
        precio_unitario: Decimal | None = None,
        porcentaje_descuento: Decimal | None = None,
        monto_descuento_unitario: Decimal | None = None,
    ) -> DatosCambioEnCurso:
        """Agrega una prenda nueva al cambio verificando stock y recalculando diferencia (CU 6.2 pasos 6 y 7)."""
        ...

    def quitar_producto_de_cambio(
        self,
        cambio_id: UUID,
        codigo_producto: str,
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Quita un renglon de prenda nueva del cambio en curso y recalcula la diferencia."""
        ...

    def actualizar_cantidad_producto_en_cambio(
        self,
        cambio_id: UUID,
        codigo_producto: str,
        cantidad_nueva: int,
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Actualiza la cantidad de una prenda nueva en el cambio en curso (o la quita si es 0) verificando stock."""
        ...

    def seleccionar_comprobante_cambio(
        self,
        cambio_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str,
        *,
        actor_id: UUID,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosCambioEnCurso:
        """Elige el comprobante (factura_b o ticket_no_fiscal) para la nueva venta del cambio (CU 6.2 paso 8)."""
        ...

    def registrar_pago_en_cambio(
        self,
        cambio_id: UUID,
        medio_pago: MedioPago | str,
        importe: Decimal,
        *,
        actor_id: UUID,
        promocion_id: UUID | None = None,
    ) -> DatosCambioEnCurso:
        """Registra un medio de pago para cubrir la diferencia en un cambio (CU 6.2 paso 9 y Subfuncion 6.14)."""
        ...

    def reemplazar_pagos_en_cambio(
        self,
        cambio_id: UUID,
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]],
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Reemplaza la lista de pagos de la diferencia en un cambio en curso."""
        ...

    def confirmar_cambio(
        self,
        cambio_id: UUID,
        *,
        actor_id: UUID,
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]] | None = None,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
        doc_tipo: int | None = None,
        doc_nro: int | None = None,
    ) -> DatosCambio:
        """Verifica que el total cubra el saldo y los pagos la diferencia, emite comprobantes, actualiza stock y persiste (CU 6.2 pasos 7 a 13)."""
        ...

    def cancelar_cambio(
        self,
        cambio_id: UUID,
        *,
        actor_id: UUID,
    ) -> None:
        """Cancela un cambio en curso salvo que ya se haya emitido la Nota de Credito B en ARCA (CU 6.2 Ext *a)."""
        ...

    def realizar_cambio(
        self,
        *,
        codigo_prenda_devuelta: str,
        items_nuevos: Sequence[ItemVentaEntrada | tuple[str, int]],
        pagos: Sequence[DatosPagoVenta | tuple[MedioPago | str, Decimal]] = (),
        actor_id: UUID,
        venta_origen_id: UUID | None = None,
        es_anterior_al_sistema: bool = False,
        saldo_a_favor_manual: Decimal | None = None,
        tipo_comprobante: TipoComprobanteVenta | str = TipoComprobanteVenta.TICKET_NO_FISCAL,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosCambio:
        """Ejecuta el flujo completo de un cambio en una sola operacion (CU 6.2)."""
        ...

    def anular_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosAnulacionVenta:
        """Anula una venta como Administrador con caja abierta, emite NC si fue facturada, repone stock y refleja en la jornada actual (CU 6.10)."""
        ...

    def reimprimir_comprobante(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
    ) -> DatosComprobanteVenta:
        """Reimprime el comprobante de una venta registrada (o su Nota de Credito B asociada)."""
        ...

    def listar_promociones(
        self,
        *,
        actor_id: UUID,
        solo_vigentes: bool = False,
    ) -> list[DatosPromocion]:
        """Lista las promociones registradas; con solo_vigentes=True omite las desactivadas o vencidas (CU 6.11 paso 2)."""
        ...

    def obtener_promocion(
        self,
        promocion_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosPromocion:
        """Devuelve el detalle de una promocion por su identificador (CU 6.11)."""
        ...

    def crear_promocion(
        self,
        *,
        nombre: str,
        cuotas: int,
        porcentaje_recargo: Decimal,
        actor_id: UUID,
        medio_pago: MedioPago | str = MedioPago.CREDITO_CUOTAS,
        fecha_limite: date | None = None,
    ) -> DatosPromocion:
        """Crea una promocion de pago en cuotas con recargo como Administrador (CU 6.11 pasos 3 y 4)."""
        ...

    def modificar_promocion(
        self,
        promocion_id: UUID,
        *,
        actor_id: UUID,
        nombre: str | None = None,
        cuotas: int | None = None,
        porcentaje_recargo: Decimal | None = None,
        fecha_limite: date | None = None,
        limpiar_fecha_limite: bool = False,
    ) -> DatosPromocion:
        """Modifica una promocion existente sin alterar las ventas ya registradas (CU 6.11 Variantes)."""
        ...

    def desactivar_promocion(
        self,
        promocion_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosPromocion:
        """Desactiva manualmente una promocion antes o despues de su fecha limite (CU 6.11 Variantes)."""
        ...

    def reactivar_promocion(
        self,
        promocion_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosPromocion:
        """Reactiva una promocion previamente desactivada siempre que no este vencida (CU 6.11 Variantes)."""
        ...

    @property
    def emision_comprobantes(self) -> EmisionComprobantes:
        """Devuelve el proveedor de emision de comprobantes ARCA actualmente configurado."""
        ...

    def configurar_emision_comprobantes(
        self,
        emision_comprobantes: EmisionComprobantes,
    ) -> None:
        """Permite actualizar el proveedor de emision de comprobantes ARCA en tiempo de ejecucion."""
        ...

    def probar_conexion_arca(
        self,
        *,
        cuit: str,
        ruta_certificado: Path | str | None = None,
        ruta_clave_privada: Path | str | None = None,
        entorno: str = "homologacion",
        punto_venta: int = 1,
    ) -> tuple[bool, str]:
        """Prueba la conexion y autorizacion con los servicios web de ARCA."""
        ...

    def reconfigurar_arca(
        self,
        configuracion: Configuracion,
    ) -> None:
        """Actualiza en caliente el proveedor de emision de comprobantes ARCA segun la configuracion."""
        ...

    def reconfigurar_impresion(
        self,
        configuracion: Configuracion,
    ) -> None:
        """Actualiza en caliente el proveedor de impresion termica segun la configuracion."""
        ...

    def generar_vista_previa_ticket(
        self,
        *,
        nombre_comercio: str,
        razon_social: str,
        cuit: str,
        domicilio: str,
        condicion_iva: str,
        leyenda_pie: str,
        ancho_columnas: int = 48,
        ingresos_brutos: str = "",
        inicio_actividades: str = "",
    ) -> str:
        """Genera una vista previa del ticket termico con los datos comerciales ingresados."""
        ...

    def listar_impresoras_windows(self) -> list[str]:
        """Devuelve los nombres de las impresoras instaladas en Windows."""
        ...

    def probar_impresora_windows(
        self,
        *,
        nombre_impresora: str | None = None,
    ) -> tuple[bool, str]:
        """Prueba la apertura de una impresora instalada en Windows (Spooler RAW)."""
        ...

    def probar_impresora_usb(
        self,
        *,
        id_vendor: int,
        id_product: int,
        in_ep: int = 0x82,
        out_ep: int = 0x01,
    ) -> tuple[bool, str]:
        """Prueba la comunicacion con una impresora termica USB."""
        ...

    def probar_impresora_red(
        self,
        *,
        host: str,
        port: int = 9100,
        timeout: float = 5.0,
    ) -> tuple[bool, str]:
        """Prueba la comunicacion TCP/IP con una impresora termica de red."""
        ...

    def imprimir_ticket_prueba(
        self,
        *,
        modo: str,
        nombre_comercio: str,
        razon_social: str,
        cuit: str,
        domicilio: str,
        condicion_iva: str,
        leyenda_pie: str,
        ancho_columnas: int = 48,
        ingresos_brutos: str = "",
        inicio_actividades: str = "",
        windows_nombre: str | None = None,
        id_vendor: int | None = None,
        id_product: int | None = None,
        in_ep: int = 0x82,
        out_ep: int = 0x01,
        red_host: str | None = None,
        red_puerto: int = 9100,
        red_timeout: float = 5.0,
    ) -> tuple[bool, str]:
        """Imprime el ticket de prueba (vista previa) en la impresora seleccionada."""
        ...




