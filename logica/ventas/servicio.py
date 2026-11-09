"""Implementacion del servicio de Ventas: Realizar una venta, Realizar un cambio, Anular una venta, Gestionar promociones, Registrar pago y Emitir comprobante fiscal (CU 6.1, 6.2, 6.10, 6.11 y 6.14)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import logging
import uuid
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from acceso_datos import (
    Comprobante,
    ItemVenta,
    Pago,
    Persistencia,
    Producto,
    Promocion,
    Stock,
    Venta,
)
from configuracion import Configuracion, ZONA_HORARIA
from integracion_arca import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    ComprobanteAsociadoARCA,
    ComprobanteEmitidoARCA,
    EmisionComprobantes,
    ErrorComprobanteRechazadoARCA,
    ErrorDatosComprobanteARCA,
    ErrorIntegracionARCA,
    ServicioEmisionComprobantes,
    SimuladorServiciosWebARCA,
    SolicitudComprobanteARCA,
    TipoComprobanteFiscal,
)
from logica.caja import ErrorDatosCajaInvalidos, GestionCaja, MedioPago
from logica.catalogo import (
    ErrorDatosProductoInvalidos,
    ErrorProductoNoEncontrado,
    GestionCatalogo,
)
from logica.stock import (
    DatosAjusteStock,
    ErrorProductoStockNoEncontrado,
    ErrorStockInsuficiente,
    GestionStock,
)
from logica.usuarios import GestionUsuarios, Permiso, RolUsuario
from logica.ventas.errores import (
    ErrorCambioEnCursoNoEncontrado,
    ErrorCambioMenorAlSaldo,
    ErrorCancelacionCambioConNotaCreditoEmitida,
    ErrorComprobanteNoSoportado,
    ErrorDatosVentaInvalidos,
    ErrorEmisionFacturaARCA,
    ErrorEmisionNotaCreditoARCA,
    ErrorImpresionComprobante,
    ErrorPagoExcedeTotal,
    ErrorPagoInsuficiente,
    ErrorPagoInvalidoVenta,
    ErrorPrendaDevueltaInvalida,
    ErrorPrendaYaDevuelta,
    ErrorProductoNoDisponibleVenta,
    ErrorPromocionDuplicada,
    ErrorPromocionInvalida,
    ErrorPromocionNoEncontrada,
    ErrorPromocionNoVigente,
    ErrorStockInsuficienteVenta,
    ErrorVentaEnCursoNoEncontrada,
    ErrorVentaNoEncontrada,
    ErrorVentaYaAnulada,
)
from logica.ventas.modelos import (
    CUOTAS_PROMOCION_VALIDAS,
    MEDIOS_PAGO_VENTA,
    MEDIOS_PAGO_VENTA_MVP,
    DatosAnulacionVenta,
    DatosCambio,
    DatosCambioEnCurso,
    DatosComprobanteVenta,
    DatosItemVenta,
    DatosPagoVenta,
    DatosPrendaDevuelta,
    DatosPromocion,
    DatosVenta,
    DatosVentaEnCurso,
    ItemVentaEntrada,
    TipoComprobanteVenta,
)
from logica.ventas.impresion import DobleImpresion
from logica.ventas.protocolo import Impresion

logger = logging.getLogger("indumentaria.logica.ventas")

_CUANTIZACION_MONEDA = Decimal("0.01")
_CERO = Decimal("0.00")
_CIEN = Decimal("100.00")


def _ahora_buenos_aires() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Buenos Aires."""
    return datetime.now(tz=ZONA_HORARIA)


def _hoy_buenos_aires() -> date:
    """Devuelve la fecha actual en la zona horaria de Buenos Aires."""
    return _ahora_buenos_aires().date()


def _normalizar_nombre_promocion(nombre: str) -> str:
    """Valida que el nombre de la promocion sea una cadena no vacia de hasta 120 caracteres (CU 6.11)."""
    if not isinstance(nombre, str):
        raise ErrorPromocionInvalida(
            "El campo 'nombre' de la promocion debe ser una cadena de texto."
        )
    limpio = " ".join(nombre.strip().split())
    if not limpio:
        raise ErrorPromocionInvalida(
            "El campo 'nombre' de la promocion es obligatorio y no puede estar vacio."
        )
    if len(limpio) > 120:
        raise ErrorPromocionInvalida(
            "El campo 'nombre' de la promocion no puede superar los 120 caracteres."
        )
    return limpio


def _validar_medio_pago_promocion(medio_pago: MedioPago | str) -> MedioPago:
    """Valida que el medio de pago de la promocion sea credito en cuotas (CU 6.11)."""
    try:
        medio = MedioPago.desde_valor(medio_pago)
    except ErrorDatosCajaInvalidos as exc:
        raise ErrorPromocionInvalida(str(exc)) from exc

    if medio != MedioPago.CREDITO_CUOTAS:
        raise ErrorPromocionInvalida(
            f"Las promociones en cuotas solo se admiten para el medio de pago '{MedioPago.CREDITO_CUOTAS.value}'."
        )
    return medio


def _validar_cuotas_promocion(cuotas: int) -> int:
    """Valida que la cantidad de cuotas sea 2, 3, 4 o 6 (CU 6.11 paso 3 y Extension 3a)."""
    if isinstance(cuotas, bool) or not isinstance(cuotas, int):
        raise ErrorPromocionInvalida(
            "El campo 'cuotas' debe ser un numero entero (2, 3, 4 o 6)."
        )
    if cuotas not in CUOTAS_PROMOCION_VALIDAS:
        raise ErrorPromocionInvalida(
            f"Cantidad de cuotas invalida ({cuotas}). Valores permitidos: 2, 3, 4 o 6."
        )
    return cuotas


def _validar_porcentaje_recargo_promocion(valor: Decimal) -> Decimal:
    """Valida que el porcentaje de recargo sea un Decimal >= 0.00 y <= 9999.99 (CU 6.11)."""
    if isinstance(valor, float) or not isinstance(valor, Decimal):
        raise ErrorPromocionInvalida(
            "El campo 'porcentaje_recargo' debe expresarse como Decimal (no se admite float)."
        )
    if valor.is_nan() or valor.is_infinite():
        raise ErrorPromocionInvalida(
            "El campo 'porcentaje_recargo' no contiene un valor Decimal valido."
        )
    try:
        cuantizado = valor.quantize(_CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ErrorPromocionInvalida(
            "El campo 'porcentaje_recargo' excede la precision permitida."
        ) from exc

    if cuantizado < _CERO:
        raise ErrorPromocionInvalida(
            "El porcentaje de recargo de la promocion no puede ser negativo."
        )
    if cuantizado > Decimal("9999.99"):
        raise ErrorPromocionInvalida(
            "El porcentaje de recargo de la promocion excede el maximo permitido."
        )
    return cuantizado


def _validar_fecha_limite_promocion(
    fecha_limite: date | None,
    *,
    hoy: date | None = None,
) -> date | None:
    """Valida que fecha_limite sea None o una fecha que no haya pasado (CU 6.11 Extension 3a)."""
    if fecha_limite is None:
        return None
    if isinstance(fecha_limite, datetime) or not isinstance(fecha_limite, date):
        raise ErrorPromocionInvalida(
            "El campo 'fecha_limite' debe ser una instancia de datetime.date o None."
        )
    fecha_hoy = hoy if hoy is not None else _hoy_buenos_aires()
    if fecha_limite < fecha_hoy:
        raise ErrorPromocionInvalida(
            f"La fecha limite ({fecha_limite.isoformat()}) ya paso respecto de la fecha actual ({fecha_hoy.isoformat()})."
        )
    return fecha_limite


def _es_promocion_vigente(entidad: Promocion, *, hoy: date | None = None) -> bool:
    """Determina si una promocion esta activa y su fecha limite opcional no ha vencido (CU 6.11)."""
    if not entidad.activa:
        return False
    if entidad.fecha_limite is None:
        return True
    fecha_hoy = hoy if hoy is not None else _hoy_buenos_aires()
    return entidad.fecha_limite >= fecha_hoy


def _a_datos_promocion(
    entidad: Promocion,
    *,
    hoy: date | None = None,
) -> DatosPromocion:
    """Convierte una entidad ORM Promocion en su DTO inmutable DatosPromocion."""
    fecha_hoy = hoy if hoy is not None else _hoy_buenos_aires()
    return DatosPromocion(
        id=entidad.id,
        nombre=entidad.nombre,
        medio_pago=MedioPago.desde_valor(entidad.medio_pago),
        cuotas=entidad.cuotas,
        porcentaje_recargo=entidad.porcentaje_recargo.quantize(_CUANTIZACION_MONEDA),
        fecha_limite=entidad.fecha_limite,
        activa=bool(entidad.activa),
        vigente=_es_promocion_vigente(entidad, hoy=fecha_hoy),
        creado_en=entidad.creado_en,
    )



def _normalizar_codigo(codigo: str) -> str:
    """Valida que el codigo de producto sea una cadena no vacia de hasta 64 caracteres."""
    if not isinstance(codigo, str):
        raise ErrorDatosVentaInvalidos(
            "El campo 'codigo_producto' debe ser una cadena de texto."
        )
    limpio = codigo.strip()
    if not limpio:
        raise ErrorDatosVentaInvalidos(
            "El campo 'codigo_producto' es obligatorio y no puede estar vacio."
        )
    if len(limpio) > 64:
        raise ErrorDatosVentaInvalidos(
            "El campo 'codigo_producto' no puede superar los 64 caracteres."
        )
    return limpio


def _validar_cantidad_positiva(cantidad: int, nombre_campo: str = "cantidad") -> int:
    """Valida que la cantidad sea un numero entero estrictamente mayor a cero."""
    if isinstance(cantidad, bool) or not isinstance(cantidad, int):
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' debe ser un numero entero."
        )
    if cantidad <= 0:
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' debe ser mayor a cero."
        )
    return cantidad


def _normalizar_decimal_no_negativo(valor: Decimal, nombre_campo: str) -> Decimal:
    """Valida que un valor monetario o porcentaje sea un Decimal >= 0.00 (prohibiendo float)."""
    if isinstance(valor, float) or not isinstance(valor, Decimal):
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' debe expresarse como Decimal (no se admite float)."
        )
    if valor.is_nan() or valor.is_infinite():
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' no contiene un valor Decimal valido."
        )
    try:
        cuantizado = valor.quantize(_CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' excede la precision permitida."
        ) from exc

    if cuantizado < _CERO:
        raise ErrorDatosVentaInvalidos(
            f"El campo '{nombre_campo}' no puede ser negativo."
        )
    return cuantizado


def _normalizar_importe_pago(valor: Decimal) -> Decimal:
    """Valida que el importe de un pago sea un Decimal estrictamente positivo (Subfuncion 6.14)."""
    if isinstance(valor, float) or not isinstance(valor, Decimal):
        raise ErrorPagoInvalidoVenta(
            "El importe del pago debe expresarse como Decimal (no se admite float)."
        )
    if valor.is_nan() or valor.is_infinite():
        raise ErrorPagoInvalidoVenta(
            "El importe del pago no contiene un valor Decimal valido."
        )
    try:
        cuantizado = valor.quantize(_CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ErrorPagoInvalidoVenta(
            "El importe del pago excede la precision monetaria permitida."
        ) from exc

    if cuantizado <= _CERO:
        raise ErrorPagoInvalidoVenta(
            "El importe de cada pago debe ser mayor a cero."
        )
    return cuantizado


def _normalizar_medio_pago_venta(medio_pago: MedioPago | str) -> MedioPago:
    """Valida que el medio de pago sea admitido en una venta sin promociones (CU 6.1 y 6.14)."""
    if isinstance(medio_pago, str) and medio_pago.strip().lower() == "saldo_a_favor":
        raise ErrorPagoInvalidoVenta(
            "El medio de pago 'saldo_a_favor' solo esta disponible en un cambio de mercaderia."
        )
    try:
        medio = MedioPago.desde_valor(medio_pago)
    except ErrorDatosCajaInvalidos as exc:
        raise ErrorPagoInvalidoVenta(str(exc)) from exc

    if medio == MedioPago.CREDITO_CUOTAS:
        raise ErrorPagoInvalidoVenta(
            "El pago con credito en cuotas requiere una promocion vigente (fuera del MVP)."
        )
    if medio not in MEDIOS_PAGO_VENTA_MVP:
        raise ErrorPagoInvalidoVenta(
            f"El medio de pago '{medio.value}' no esta habilitado para esta venta."
        )
    return medio


def _calcular_precio_unitario_item(
    precio_lista: Decimal,
    *,
    precio_unitario: Decimal | None = None,
    porcentaje_descuento: Decimal | None = None,
    monto_descuento_unitario: Decimal | None = None,
) -> Decimal:
    """Calcula el precio unitario efectivo de un item aplicando edicion manual o descuento."""
    opciones_indicadas = sum(
        1
        for opt in (precio_unitario, porcentaje_descuento, monto_descuento_unitario)
        if opt is not None
    )
    if opciones_indicadas > 1:
        raise ErrorDatosVentaInvalidos(
            "Debe indicar a lo sumo una modalidad de ajuste de precio por item "
            "(precio_unitario, porcentaje_descuento o monto_descuento_unitario)."
        )

    if precio_unitario is not None:
        return _normalizar_decimal_no_negativo(precio_unitario, "precio_unitario")

    if porcentaje_descuento is not None:
        porcentaje = _normalizar_decimal_no_negativo(
            porcentaje_descuento, "porcentaje_descuento"
        )
        if porcentaje > _CIEN:
            raise ErrorDatosVentaInvalidos(
                "El porcentaje de descuento no puede superar el 100%."
            )
        descuento = (precio_lista * porcentaje / _CIEN).quantize(
            _CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
        )
        return (precio_lista - descuento).quantize(_CUANTIZACION_MONEDA)

    if monto_descuento_unitario is not None:
        descuento_monto = _normalizar_decimal_no_negativo(
            monto_descuento_unitario, "monto_descuento_unitario"
        )
        if descuento_monto > precio_lista:
            raise ErrorDatosVentaInvalidos(
                f"El descuento unitario ({descuento_monto}) no puede superar el precio de lista ({precio_lista})."
            )
        return (precio_lista - descuento_monto).quantize(_CUANTIZACION_MONEDA)

    return precio_lista.quantize(_CUANTIZACION_MONEDA)


@dataclass
class _RenglonEnCurso:
    """Estado mutable interno de un renglon dentro de una venta en curso."""

    codigo_producto: str
    nombre: str
    talle: str
    cantidad: int
    precio_lista: Decimal
    precio_unitario_base: Decimal


@dataclass
class _VentaEnCursoInterna:
    """Estado mutable interno de una venta en curso antes de confirmarse."""

    id: UUID
    jornada_id: UUID
    usuario_id: UUID
    renglones: list[_RenglonEnCurso] = field(default_factory=list)
    pagos: list[DatosPagoVenta] = field(default_factory=list)
    tipo_comprobante: TipoComprobanteVenta = TipoComprobanteVenta.TICKET_NO_FISCAL
    porcentaje_descuento_global: Decimal | None = None
    monto_descuento_global: Decimal | None = None
    doc_tipo_comprador: int = DOC_TIPO_CONSUMIDOR_FINAL
    doc_nro_comprador: int = 0


@dataclass
class _CambioEnCursoInterno:
    """Estado mutable interno de un cambio en curso antes de confirmarse (CU 6.2)."""

    id: UUID
    jornada_id: UUID
    usuario_id: UUID
    venta_origen_id: UUID | None = None
    prenda_devuelta: DatosPrendaDevuelta | None = None
    es_anterior_al_sistema: bool = False
    factura_origen: DatosComprobanteVenta | None = None
    nota_credito_arca: ComprobanteEmitidoARCA | None = None
    renglones_nuevos: list[_RenglonEnCurso] = field(default_factory=list)
    pagos: list[DatosPagoVenta] = field(default_factory=list)
    tipo_comprobante: TipoComprobanteVenta = TipoComprobanteVenta.TICKET_NO_FISCAL
    doc_tipo_comprador: int = DOC_TIPO_CONSUMIDOR_FINAL
    doc_nro_comprador: int = 0


class DobleEmisionComprobantes:
    """Doble de prueba para la interfaz requerida ``EmisionComprobantes`` (Subfuncion 6.14)."""

    def __init__(
        self,
        *,
        punto_venta_defecto: int = 1,
        monto_tope_sin_identificar: Decimal | None = None,
    ) -> None:
        self.simulador = SimuladorServiciosWebARCA()
        self._servicio = ServicioEmisionComprobantes(
            servicios_web=self.simulador,
            punto_venta_defecto=punto_venta_defecto,
            monto_tope_sin_identificar=monto_tope_sin_identificar,
        )
        self.comprobantes_emitidos: list[ComprobanteEmitidoARCA] = []
        self.fallar_emision: bool = False
        self.mensaje_falla: str = "ARCA no responde o rechazo la solicitud en homologacion"

    def emitir_comprobante(
        self,
        solicitud: SolicitudComprobanteARCA,
    ) -> ComprobanteEmitidoARCA:
        """Emite el comprobante usando el simulador interno o lanza error si fallar_emision es True."""
        if self.fallar_emision:
            raise ErrorComprobanteRechazadoARCA(
                self.mensaje_falla,
                resultado="R",
            )
        emitido = self._servicio.emitir_comprobante(solicitud)
        self.comprobantes_emitidos.append(emitido)
        return emitido

    def emitir_factura_b(
        self,
        *,
        importe_total: Decimal,
        punto_venta: int | None = None,
        fecha_comprobante: date | None = None,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> ComprobanteEmitidoARCA:
        """Emite una Factura B simulada con CAE en homologacion."""
        if self.fallar_emision:
            raise ErrorComprobanteRechazadoARCA(
                self.mensaje_falla,
                resultado="R",
            )
        emitido = self._servicio.emitir_factura_b(
            importe_total=importe_total,
            punto_venta=punto_venta,
            fecha_comprobante=fecha_comprobante,
            doc_tipo=doc_tipo,
            doc_nro=doc_nro,
        )
        self.comprobantes_emitidos.append(emitido)
        return emitido

    def emitir_nota_credito_b(
        self,
        *,
        importe_total: Decimal,
        comprobante_asociado: ComprobanteAsociadoARCA,
        punto_venta: int | None = None,
        fecha_comprobante: date | None = None,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> ComprobanteEmitidoARCA:
        """Emite una Nota de Credito B simulada con CAE en homologacion."""
        if self.fallar_emision:
            raise ErrorComprobanteRechazadoARCA(
                self.mensaje_falla,
                resultado="R",
            )
        emitido = self._servicio.emitir_nota_credito_b(
            importe_total=importe_total,
            comprobante_asociado=comprobante_asociado,
            punto_venta=punto_venta,
            fecha_comprobante=fecha_comprobante,
            doc_tipo=doc_tipo,
            doc_nro=doc_nro,
        )
        self.comprobantes_emitidos.append(emitido)
        return emitido


class ServicioVentas:
    """Implementacion de la interfaz ``GestionVentas`` (CU 6.1 Realizar una venta y 6.14 Registrar pago / Emitir comprobante fiscal)."""

    def __init__(
        self,
        persistencia: Persistencia,
        gestion_usuarios: GestionUsuarios,
        gestion_catalogo: GestionCatalogo,
        gestion_stock: GestionStock,
        gestion_caja: GestionCaja,
        impresion: Impresion | None = None,
        emision_comprobantes: EmisionComprobantes | None = None,
    ) -> None:
        self._persistencia = persistencia
        self._gestion_usuarios = gestion_usuarios
        self._gestion_catalogo = gestion_catalogo
        self._gestion_stock = gestion_stock
        self._gestion_caja = gestion_caja
        self._impresion: Impresion = (
            impresion if impresion is not None else DobleImpresion()
        )
        self._emision_comprobantes: EmisionComprobantes = (
            emision_comprobantes
            if emision_comprobantes is not None
            else DobleEmisionComprobantes()
        )
        self._ventas_en_curso: dict[UUID, _VentaEnCursoInterna] = {}
        self._cambios_en_curso: dict[UUID, _CambioEnCursoInterno] = {}

    @property
    def emision_comprobantes(self) -> EmisionComprobantes:
        """Devuelve el proveedor de emision de comprobantes ARCA actualmente configurado."""
        return self._emision_comprobantes

    def configurar_emision_comprobantes(
        self,
        emision_comprobantes: EmisionComprobantes,
    ) -> None:
        """Permite actualizar el proveedor de emision de comprobantes ARCA en tiempo de ejecucion."""
        self._emision_comprobantes = emision_comprobantes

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
        from integracion_arca import probar_conexion_arca as _probar_arca

        return _probar_arca(
            cuit=cuit,
            ruta_certificado=ruta_certificado,
            ruta_clave_privada=ruta_clave_privada,
            entorno=entorno,
            punto_venta=punto_venta,
        )

    def reconfigurar_arca(
        self,
        configuracion: Configuracion,
    ) -> None:
        """Actualiza en caliente el proveedor de emision de comprobantes ARCA segun la configuracion."""
        from integracion_arca import crear_emision_comprobantes_desde_configuracion

        nuevo_proveedor = crear_emision_comprobantes_desde_configuracion(
            configuracion
        )
        self._emision_comprobantes = nuevo_proveedor

    def reconfigurar_impresion(
        self,
        configuracion: Configuracion,
    ) -> None:
        """Actualiza en caliente el proveedor de impresion termica segun la configuracion."""
        from logica.ventas.impresion import (
            crear_proveedor_impresion_desde_configuracion,
        )

        self._impresion = crear_proveedor_impresion_desde_configuracion(
            configuracion
        )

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
    ) -> str:
        """Genera una vista previa del ticket termico con los datos comerciales ingresados."""
        from logica.ventas.impresion import (
            DatosComercioImpresion,
            generar_vista_previa_ticket,
        )

        datos_comercio = DatosComercioImpresion(
            nombre_comercio=nombre_comercio,
            razon_social=razon_social,
            cuit=cuit,
            domicilio=domicilio,
            condicion_iva=condicion_iva,
            leyenda_pie=leyenda_pie,
            ancho_columnas=ancho_columnas,
        )
        return generar_vista_previa_ticket(datos_comercio)

    def probar_impresora_usb(
        self,
        *,
        id_vendor: int,
        id_product: int,
        in_ep: int = 0x82,
        out_ep: int = 0x01,
    ) -> tuple[bool, str]:
        """Prueba la conexion fisica USB con la ticketera termica."""
        from logica.ventas.impresion import (
            ErrorImpresionComprobante,
            crear_dispositivo_usb_escpos,
        )

        try:
            dispositivo = crear_dispositivo_usb_escpos(
                id_vendor=id_vendor,
                id_product=id_product,
                in_ep=in_ep,
                out_ep=out_ep,
            )
            if hasattr(dispositivo, "close"):
                dispositivo.close()
            return True, (
                f"Impresora térmica USB conectada correctamente "
                f"(Vendor: 0x{id_vendor:04x}, Product: 0x{id_product:04x})."
            )
        except ErrorImpresionComprobante as exc:
            return False, str(exc)
        except Exception as exc:
            return False, f"Fallo al conectar con la impresora USB: {exc}"

    def iniciar_venta(
        self,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Inicia una nueva venta verificando usuario autenticado, permiso y caja abierta (CU 6.1 paso 1)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        jornada = self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)

        venta_interna = _VentaEnCursoInterna(
            id=uuid.uuid4(),
            jornada_id=jornada.id,
            usuario_id=actor_id,
        )
        self._ventas_en_curso[venta_interna.id] = venta_interna
        self._gestion_caja.registrar_inicio_operacion()

        logger.info(
            "Venta en curso iniciada (venta_id=%s, jornada_id=%s) por actor_id=%s.",
            venta_interna.id,
            jornada.id,
            actor_id,
        )
        return self._construir_datos_venta_en_curso(venta_interna)

    def obtener_venta_en_curso(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Devuelve el estado actual de una venta en curso."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)
        return self._construir_datos_venta_en_curso(venta_interna)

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
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_VENTA
        )
        venta_interna = self._obtener_venta_interna(venta_id)

        codigo_limpio = _normalizar_codigo(codigo_producto)
        cantidad_valida = _validar_cantidad_positiva(cantidad, "cantidad")

        # Paso 2 y Extension 2a: verificar que el producto exista y este activo en el catalogo
        try:
            producto = self._gestion_catalogo.obtener_producto(
                codigo_limpio, actor_id=actor_id
            )
        except (ErrorProductoNoEncontrado, ErrorDatosProductoInvalidos) as exc:
            logger.warning(
                "Rechazo al agregar producto a venta (CU 6.1 Extension 2a): codigo '%s' inexistente o no disponible.",
                codigo_limpio,
            )
            raise ErrorProductoNoDisponibleVenta(codigo_limpio) from exc

        if not producto.activo:
            logger.warning(
                "Rechazo al agregar producto a venta (CU 6.1 Extension 2a): codigo '%s' desactivado.",
                codigo_limpio,
            )
            raise ErrorProductoNoDisponibleVenta(codigo_limpio)

        # Validar parametros de precio/descuento antes de verificar stock
        precio_calculado = _calcular_precio_unitario_item(
            producto.precio_venta,
            precio_unitario=precio_unitario,
            porcentaje_descuento=porcentaje_descuento,
            monto_descuento_unitario=monto_descuento_unitario,
        )
        tiene_ajuste_explicito = any(
            opt is not None
            for opt in (precio_unitario, porcentaje_descuento, monto_descuento_unitario)
        )

        # Paso 2 y Extension 2b: verificar disponibilidad de stock (prohibido vender con stock 0 o insuficiente)
        cantidad_previa = sum(
            r.cantidad
            for r in venta_interna.renglones
            if r.codigo_producto == codigo_limpio
        )
        cantidad_total_solicitada = cantidad_previa + cantidad_valida
        stock_disponible = producto.stock

        if stock_disponible <= 0 or cantidad_total_solicitada > stock_disponible:
            es_admin = actor.rol == RolUsuario.ADMINISTRADOR
            logger.warning(
                "Bloqueo por stock insuficiente en venta (CU 6.1 Extension 2b): codigo='%s', disponible=%d, solicitado=%d, actor_rol=%s.",
                codigo_limpio,
                stock_disponible,
                cantidad_total_solicitada,
                actor.rol.value,
            )
            raise ErrorStockInsuficienteVenta(
                codigo_producto=codigo_limpio,
                stock_disponible=stock_disponible,
                cantidad_solicitada=cantidad_total_solicitada,
                ofrece_ajuste_stock=es_admin,
            )

        renglon_existente = next(
            (r for r in venta_interna.renglones if r.codigo_producto == codigo_limpio),
            None,
        )
        if renglon_existente is not None:
            renglon_existente.cantidad += cantidad_valida
            if tiene_ajuste_explicito:
                renglon_existente.precio_unitario_base = precio_calculado
        else:
            venta_interna.renglones.append(
                _RenglonEnCurso(
                    codigo_producto=producto.codigo,
                    nombre=producto.nombre,
                    talle=producto.talle,
                    cantidad=cantidad_valida,
                    precio_lista=producto.precio_venta.quantize(_CUANTIZACION_MONEDA),
                    precio_unitario_base=precio_calculado,
                )
            )

        return self._construir_datos_venta_en_curso(venta_interna)

    def quitar_producto_de_venta(
        self,
        venta_id: UUID,
        codigo_producto: str,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Quita un renglon de producto de la venta en curso y recalcula el total."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)
        codigo_limpio = _normalizar_codigo(codigo_producto)

        indice = next(
            (
                idx
                for idx, r in enumerate(venta_interna.renglones)
                if r.codigo_producto == codigo_limpio
            ),
            None,
        )
        if indice is None:
            raise ErrorDatosVentaInvalidos(
                f"El producto '{codigo_limpio}' no se encuentra en la venta en curso."
            )

        venta_interna.renglones.pop(indice)
        if venta_interna.monto_descuento_global is not None:
            subtotal_base = sum(
                (r.precio_unitario_base * r.cantidad for r in venta_interna.renglones),
                _CERO,
            ).quantize(_CUANTIZACION_MONEDA)
            if venta_interna.monto_descuento_global > subtotal_base:
                venta_interna.monto_descuento_global = subtotal_base

        return self._construir_datos_venta_en_curso(venta_interna)

    def actualizar_cantidad_producto_en_venta(
        self,
        venta_id: UUID,
        codigo_producto: str,
        cantidad_nueva: int,
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Actualiza la cantidad de un renglon en la venta en curso (o lo quita si es 0) verificando stock."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_VENTA
        )
        venta_interna = self._obtener_venta_interna(venta_id)
        codigo_limpio = _normalizar_codigo(codigo_producto)

        if isinstance(cantidad_nueva, bool) or not isinstance(cantidad_nueva, int):
            raise ErrorDatosVentaInvalidos(
                "El campo 'cantidad_nueva' debe ser un numero entero."
            )
        if cantidad_nueva < 0:
            raise ErrorDatosVentaInvalidos(
                "El campo 'cantidad_nueva' no puede ser negativo."
            )
        if cantidad_nueva == 0:
            return self.quitar_producto_de_venta(
                venta_id, codigo_limpio, actor_id=actor_id
            )

        renglon_existente = next(
            (r for r in venta_interna.renglones if r.codigo_producto == codigo_limpio),
            None,
        )
        if renglon_existente is None:
            raise ErrorDatosVentaInvalidos(
                f"El producto '{codigo_limpio}' no se encuentra en la venta en curso."
            )

        try:
            producto = self._gestion_catalogo.obtener_producto(
                codigo_limpio, actor_id=actor_id
            )
        except (ErrorProductoNoEncontrado, ErrorDatosProductoInvalidos) as exc:
            raise ErrorProductoNoDisponibleVenta(codigo_limpio) from exc

        if not producto.activo:
            raise ErrorProductoNoDisponibleVenta(codigo_limpio)

        if producto.stock <= 0 or cantidad_nueva > producto.stock:
            es_admin = actor.rol == RolUsuario.ADMINISTRADOR
            raise ErrorStockInsuficienteVenta(
                codigo_producto=codigo_limpio,
                stock_disponible=producto.stock,
                cantidad_solicitada=cantidad_nueva,
                ofrece_ajuste_stock=es_admin,
            )

        renglon_existente.cantidad = cantidad_nueva
        if venta_interna.monto_descuento_global is not None:
            subtotal_base = sum(
                (r.precio_unitario_base * r.cantidad for r in venta_interna.renglones),
                _CERO,
            ).quantize(_CUANTIZACION_MONEDA)
            if venta_interna.monto_descuento_global > subtotal_base:
                venta_interna.monto_descuento_global = subtotal_base

        return self._construir_datos_venta_en_curso(venta_interna)

    def aplicar_descuento_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        porcentaje_descuento: Decimal | None = None,
        monto_descuento: Decimal | None = None,
    ) -> DatosVentaEnCurso:
        """Aplica o actualiza un descuento global sobre la venta en curso sin alterar el catalogo."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)

        if porcentaje_descuento is not None and monto_descuento is not None:
            raise ErrorDatosVentaInvalidos(
                "No se puede indicar simultaneamente porcentaje_descuento y monto_descuento global."
            )

        if porcentaje_descuento is not None:
            porc = _normalizar_decimal_no_negativo(
                porcentaje_descuento, "porcentaje_descuento"
            )
            if porc > _CIEN:
                raise ErrorDatosVentaInvalidos(
                    "El porcentaje de descuento global no puede superar el 100%."
                )
            venta_interna.porcentaje_descuento_global = porc
            venta_interna.monto_descuento_global = None
        elif monto_descuento is not None:
            monto = _normalizar_decimal_no_negativo(
                monto_descuento, "monto_descuento"
            )
            subtotal_base = sum(
                (r.precio_unitario_base * r.cantidad for r in venta_interna.renglones),
                _CERO,
            ).quantize(_CUANTIZACION_MONEDA)
            if venta_interna.renglones and monto > subtotal_base:
                raise ErrorDatosVentaInvalidos(
                    f"El monto de descuento global ({monto}) no puede superar el subtotal de la venta ({subtotal_base})."
                )
            venta_interna.monto_descuento_global = monto
            venta_interna.porcentaje_descuento_global = None
        else:
            venta_interna.porcentaje_descuento_global = None
            venta_interna.monto_descuento_global = None

        return self._construir_datos_venta_en_curso(venta_interna)

    def seleccionar_comprobante_venta(
        self,
        venta_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str,
        *,
        actor_id: UUID,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosVentaEnCurso:
        """Elige el tipo de comprobante (factura_b o ticket_no_fiscal) para la venta en curso (CU 6.1 paso 4 y Extension 4a)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)
        tipo_valido = self._validar_tipo_comprobante_habilitado(tipo_comprobante)
        venta_interna.tipo_comprobante = tipo_valido
        venta_interna.doc_tipo_comprador = doc_tipo
        venta_interna.doc_nro_comprador = doc_nro
        return self._construir_datos_venta_en_curso(venta_interna)

    def registrar_pago_en_venta(
        self,
        venta_id: UUID,
        medio_pago: MedioPago | str,
        importe: Decimal,
        *,
        actor_id: UUID,
        promocion_id: UUID | None = None,
    ) -> DatosVentaEnCurso:
        """Registra un medio de pago y su importe en la venta en curso (CU 6.1 paso 5, 5a, 5b y 6.14)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)

        pago_valido = self._crear_pago_validado(
            medio_pago, importe, promocion_id=promocion_id
        )
        venta_interna.pagos.append(pago_valido)
        return self._construir_datos_venta_en_curso(venta_interna)

    def reemplazar_pagos_en_venta(
        self,
        venta_id: UUID,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ],
        *,
        actor_id: UUID,
    ) -> DatosVentaEnCurso:
        """Reemplaza la lista de pagos de la venta en curso (util para ajustar pagos tras Extension 6a)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._obtener_venta_interna(venta_id)

        pagos_normalizados = self._normalizar_secuencia_pagos(pagos)
        venta_interna.pagos = list(pagos_normalizados)
        return self._construir_datos_venta_en_curso(venta_interna)

    def confirmar_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ]
        | None = None,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
        doc_tipo: int | None = None,
        doc_nro: int | None = None,
    ) -> DatosVenta:
        """Verifica pagos, solicita CAE a ARCA si es factura_b, registra la venta, descuenta stock y emite el comprobante (CU 6.1 pasos 6 a 9)."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_VENTA
        )
        venta_interna = self._obtener_venta_interna(venta_id)

        if not venta_interna.renglones:
            raise ErrorDatosVentaInvalidos(
                "No se puede confirmar una venta sin productos agregados."
            )

        if tipo_comprobante is not None:
            venta_interna.tipo_comprobante = (
                self._validar_tipo_comprobante_habilitado(tipo_comprobante)
            )
        else:
            self._validar_tipo_comprobante_habilitado(venta_interna.tipo_comprobante)

        if doc_tipo is not None:
            venta_interna.doc_tipo_comprador = doc_tipo
        if doc_nro is not None:
            venta_interna.doc_nro_comprador = doc_nro

        if pagos is not None:
            if not pagos:
                raise ErrorPagoInsuficiente(
                    total_venta=self._construir_datos_venta_en_curso(venta_interna).total,
                    total_pagado=_CERO,
                )
            venta_interna.pagos = list(self._normalizar_secuencia_pagos(pagos))
        else:
            self._revalidar_promociones_pagos(venta_interna.pagos)

        estado_calculado = self._construir_datos_venta_en_curso(venta_interna)

        # Paso 6 y Extension 6a (Subfuncion 6.14 paso 4): verificar que los pagos cubran exactamente el total
        if estado_calculado.total_pagado < estado_calculado.total:
            logger.warning(
                "Confirmacion de venta rechazada (CU 6.1 Extension 6a): pagos=%s < total=%s (venta_id=%s).",
                estado_calculado.total_pagado,
                estado_calculado.total,
                venta_id,
            )
            raise ErrorPagoInsuficiente(
                total_venta=estado_calculado.total,
                total_pagado=estado_calculado.total_pagado,
            )

        if estado_calculado.total_pagado > estado_calculado.total:
            logger.warning(
                "Confirmacion de venta rechazada (Subfuncion 6.14): pagos=%s > total=%s (venta_id=%s).",
                estado_calculado.total_pagado,
                estado_calculado.total,
                venta_id,
            )
            raise ErrorPagoExcedeTotal(
                total_venta=estado_calculado.total,
                total_pagado=estado_calculado.total_pagado,
            )

        # Verificar que la jornada de caja siga abierta al momento de confirmar
        jornada_abierta = self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)
        venta_interna.jornada_id = jornada_abierta.id

        # Re-verificar disponibilidad de productos antes de autorizar en ARCA o descontar stock
        for item_calc in estado_calculado.items:
            try:
                prod_actual = self._gestion_catalogo.obtener_producto(
                    item_calc.codigo_producto, actor_id=actor_id
                )
            except ErrorProductoNoEncontrado as exc:
                raise ErrorProductoNoDisponibleVenta(item_calc.codigo_producto) from exc

            if not prod_actual.activo:
                raise ErrorProductoNoDisponibleVenta(item_calc.codigo_producto)

            if prod_actual.stock <= 0 or prod_actual.stock < item_calc.cantidad:
                raise ErrorStockInsuficienteVenta(
                    codigo_producto=item_calc.codigo_producto,
                    stock_disponible=prod_actual.stock,
                    cantidad_solicitada=item_calc.cantidad,
                    ofrece_ajuste_stock=(actor.rol == RolUsuario.ADMINISTRADOR),
                )

        # Paso 7 y Extension 7a (Subfuncion 6.14): si se eligio factura_b, solicitar autorizacion a ARCA
        comprobante_arca: ComprobanteEmitidoARCA | None = None
        if estado_calculado.tipo_comprobante == TipoComprobanteVenta.FACTURA_B:
            comprobante_arca = self._solicitar_factura_b_arca(
                venta_id=venta_id,
                importe_total=estado_calculado.total,
                doc_tipo=estado_calculado.doc_tipo_comprador,
                doc_nro=estado_calculado.doc_nro_comprador,
            )

        # Paso 8: descontar stock a traves de la interfaz GestionStock
        pares_descuento = [
            (item.codigo_producto, item.cantidad) for item in estado_calculado.items
        ]
        try:
            self._gestion_stock.descontar_stock(pares_descuento, actor_id=actor_id)
        except ErrorStockInsuficiente as exc:
            raise ErrorStockInsuficienteVenta(
                codigo_producto=exc.codigo_producto,
                stock_disponible=exc.stock_disponible,
                cantidad_solicitada=exc.cantidad_solicitada,
                ofrece_ajuste_stock=(actor.rol == RolUsuario.ADMINISTRADOR),
            ) from exc
        except ErrorProductoStockNoEncontrado as exc:
            raise ErrorProductoNoDisponibleVenta(
                pares_descuento[0][0], str(exc)
            ) from exc

        # Persistir la venta, sus items, pagos y el comprobante (factura_b con CAE o ticket_no_fiscal)
        try:
            datos_venta = self._persistir_venta_confirmada(
                estado_calculado=estado_calculado,
                jornada_id=jornada_abierta.id,
                actor_id=actor_id,
                comprobante_arca=comprobante_arca,
            )
        except Exception:
            self._revertir_descuento_stock_en_emergencia(pares_descuento)
            raise

        # Finalizar la venta en curso y liberar el bloqueo de cierre en Caja
        self._ventas_en_curso.pop(venta_id, None)
        self._gestion_caja.registrar_fin_operacion()

        # Paso 9: emitir el comprobante mediante la interfaz Impresion sin revertir la venta si falla la impresora
        self._imprimir_comprobante_seguro(datos_venta.comprobante, datos_venta)

        logger.info(
            "Venta confirmada (venta_id=%s, jornada_id=%s, total=%s, comprobante=%s #%d, cae=%s) por actor_id=%s.",
            datos_venta.id,
            datos_venta.jornada_id,
            datos_venta.total,
            datos_venta.comprobante.tipo_comprobante.value,
            datos_venta.comprobante.numero_comprobante,
            datos_venta.comprobante.cae,
            actor_id,
        )
        return datos_venta

    def cancelar_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
    ) -> None:
        """Cancela una venta en curso sin registrar nada ni descontar stock (CU 6.1 Extension 2c)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        venta_interna = self._ventas_en_curso.pop(venta_id, None)
        if venta_interna is None:
            raise ErrorVentaEnCursoNoEncontrada(
                f"No existe una venta en curso activa con id '{venta_id}'."
            )

        self._gestion_caja.registrar_fin_operacion()
        logger.info(
            "Venta en curso cancelada sin efectos (CU 6.1 Extension 2c, venta_id=%s) por actor_id=%s.",
            venta_id,
            actor_id,
        )

    def ajustar_stock_desde_venta(
        self,
        codigo_producto: str,
        cantidad_nueva: int,
        motivo: str = "Ajuste desde venta por stock 0",
        *,
        actor_id: UUID,
    ) -> DatosAjusteStock:
        """Permite al Administrador ajustar el stock de un producto bloqueado en la venta (CU 6.1 Extension 2b)."""
        return self._gestion_stock.ajustar_stock(
            codigo_producto=codigo_producto,
            cantidad_nueva=cantidad_nueva,
            motivo=motivo,
            actor_id=actor_id,
        )

    def realizar_venta(
        self,
        items: Sequence[ItemVentaEntrada | tuple[str, int]],
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ],
        *,
        actor_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str = TipoComprobanteVenta.TICKET_NO_FISCAL,
        porcentaje_descuento_global: Decimal | None = None,
        monto_descuento_global: Decimal | None = None,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosVenta:
        """Ejecuta el flujo completo de una venta en una sola operacion garantizando atomicidad (CU 6.1)."""
        if not items:
            self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
            self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)
            raise ErrorDatosVentaInvalidos(
                "Debe incluir al menos un producto para realizar una venta."
            )

        venta_en_curso = self.iniciar_venta(actor_id=actor_id)
        try:
            for item_raw in items:
                if isinstance(item_raw, ItemVentaEntrada):
                    self.agregar_producto_a_venta(
                        venta_en_curso.id,
                        item_raw.codigo_producto,
                        item_raw.cantidad,
                        actor_id=actor_id,
                        precio_unitario=item_raw.precio_unitario,
                        porcentaje_descuento=item_raw.porcentaje_descuento,
                        monto_descuento_unitario=item_raw.monto_descuento_unitario,
                    )
                elif isinstance(item_raw, tuple) and len(item_raw) == 2:
                    codigo_item, cantidad_item = item_raw
                    self.agregar_producto_a_venta(
                        venta_en_curso.id,
                        codigo_item,
                        cantidad_item,
                        actor_id=actor_id,
                    )
                else:
                    raise ErrorDatosVentaInvalidos(
                        "Cada item de la venta debe ser ItemVentaEntrada o una tupla (codigo_producto, cantidad)."
                    )

            if (
                porcentaje_descuento_global is not None
                or monto_descuento_global is not None
            ):
                self.aplicar_descuento_venta(
                    venta_en_curso.id,
                    actor_id=actor_id,
                    porcentaje_descuento=porcentaje_descuento_global,
                    monto_descuento=monto_descuento_global,
                )

            self.seleccionar_comprobante_venta(
                venta_en_curso.id,
                tipo_comprobante,
                actor_id=actor_id,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
            )

            return self.confirmar_venta(
                venta_en_curso.id,
                actor_id=actor_id,
                pagos=pagos,
            )
        except Exception:
            if venta_en_curso.id in self._ventas_en_curso:
                self.cancelar_venta(venta_en_curso.id, actor_id=actor_id)
            raise

    def emitir_nota_credito_fiscal(
        self,
        *,
        importe_total: Decimal,
        factura_asociada: ComprobanteAsociadoARCA | DatosComprobanteVenta,
        actor_id: UUID,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> ComprobanteEmitidoARCA:
        """Emite una Nota de Credito B ante ARCA vinculada a una Factura B; si ARCA falla solo ofrece reintentar (Subfuncion 6.14)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)

        if isinstance(factura_asociada, DatosComprobanteVenta):
            if (
                factura_asociada.tipo_comprobante != TipoComprobanteVenta.FACTURA_B
                or factura_asociada.punto_venta is None
                or not factura_asociada.cae
            ):
                raise ErrorDatosVentaInvalidos(
                    "Solo se puede emitir una Nota de Credito B sobre una Factura B autorizada con CAE."
                )
            asociado_arca = ComprobanteAsociadoARCA(
                punto_venta=factura_asociada.punto_venta,
                numero_comprobante=factura_asociada.numero_comprobante,
                tipo_comprobante=TipoComprobanteFiscal.FACTURA_B,
                fecha_comprobante=factura_asociada.emitido_en.date(),
            )
        elif isinstance(factura_asociada, ComprobanteAsociadoARCA):
            asociado_arca = factura_asociada
        else:
            raise ErrorDatosVentaInvalidos(
                "El campo 'factura_asociada' debe ser ComprobanteAsociadoARCA o DatosComprobanteVenta."
            )

        try:
            emitido = self._emision_comprobantes.emitir_nota_credito_b(
                importe_total=importe_total,
                comprobante_asociado=asociado_arca,
                punto_venta=asociado_arca.punto_venta,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
            )
        except ErrorDatosComprobanteARCA as exc:
            raise ErrorDatosVentaInvalidos(str(exc)) from exc
        except ErrorIntegracionARCA as exc:
            logger.error(
                "Falla de ARCA al emitir Nota de Credito B (factura_origen=%d-%d, total=%s): %s",
                asociado_arca.punto_venta,
                asociado_arca.numero_comprobante,
                importe_total,
                exc,
            )
            raise ErrorEmisionNotaCreditoARCA(causa=str(exc)) from exc

        cae_limpio = emitido.cae.strip() if isinstance(emitido.cae, str) else ""
        if not cae_limpio:
            logger.error(
                "ARCA devolvio una Nota de Credito B sin CAE (factura_origen=%d-%d, total=%s).",
                asociado_arca.punto_venta,
                asociado_arca.numero_comprobante,
                importe_total,
            )
            raise ErrorEmisionNotaCreditoARCA(
                causa="ARCA no devolvio un CAE valido para la Nota de Credito B."
            )

        return emitido

    def _solicitar_factura_b_arca(
        self,
        *,
        venta_id: UUID,
        importe_total: Decimal,
        doc_tipo: int,
        doc_nro: int,
    ) -> ComprobanteEmitidoARCA:
        """Invoca EmisionComprobantes para emitir una Factura B y traduce fallas a ErrorEmisionFacturaARCA."""
        try:
            emitido = self._emision_comprobantes.emitir_factura_b(
                importe_total=importe_total,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
            )
        except ErrorDatosComprobanteARCA as exc:
            raise ErrorDatosVentaInvalidos(str(exc)) from exc
        except ErrorIntegracionARCA as exc:
            logger.error(
                "Falla de ARCA al facturar venta (CU 6.1 Extension 7a, venta_id=%s, total=%s): %s",
                venta_id,
                importe_total,
                exc,
            )
            raise ErrorEmisionFacturaARCA(
                venta_id=venta_id,
                causa=str(exc),
            ) from exc

        cae_limpio = emitido.cae.strip() if isinstance(emitido.cae, str) else ""
        if not cae_limpio:
            logger.error(
                "ARCA devolvio una Factura B sin CAE (venta_id=%s, total=%s).",
                venta_id,
                importe_total,
            )
            raise ErrorEmisionFacturaARCA(
                venta_id=venta_id,
                causa="ARCA no devolvio un CAE valido para la Factura B.",
            )

        return emitido

    def _obtener_venta_interna(self, venta_id: UUID) -> _VentaEnCursoInterna:
        """Busca una venta en curso activa o lanza ErrorVentaEnCursoNoEncontrada."""
        venta_interna = self._ventas_en_curso.get(venta_id)
        if venta_interna is None:
            raise ErrorVentaEnCursoNoEncontrada(
                f"No existe una venta en curso activa con id '{venta_id}'."
            )
        return venta_interna

    @staticmethod
    def _validar_tipo_comprobante_habilitado(
        tipo_comprobante: TipoComprobanteVenta | str,
    ) -> TipoComprobanteVenta:
        """Verifica que el tipo de comprobante sea valido (ticket_no_fiscal o factura_b)."""
        return TipoComprobanteVenta.desde_valor(tipo_comprobante)

    def _obtener_promocion_vigente_para_pago(
        self,
        promocion_id: UUID,
    ) -> DatosPromocion:
        """Verifica que la promocion exista y se encuentre vigente al momento del pago (CU 6.1 paso 5b y 6.14)."""
        if not isinstance(promocion_id, UUID):
            raise ErrorPagoInvalidoVenta(
                "El identificador de la promocion ('promocion_id') debe ser un UUID valido."
            )
        with self._persistencia.sesion_lectura() as sesion:
            entidad = sesion.get(Promocion, promocion_id)
            if entidad is None:
                raise ErrorPromocionNoEncontrada(
                    f"No existe una promocion registrada con id '{promocion_id}'."
                )
            hoy = _hoy_buenos_aires()
            datos = _a_datos_promocion(entidad, hoy=hoy)

        if not datos.activa:
            raise ErrorPromocionNoVigente(
                f"La promocion '{datos.nombre}' ({datos.cuotas} cuotas) fue desactivada y no se encuentra vigente."
            )
        if datos.fecha_limite is not None and datos.fecha_limite < hoy:
            raise ErrorPromocionNoVigente(
                f"La promocion '{datos.nombre}' ({datos.cuotas} cuotas) vencio el {datos.fecha_limite.isoformat()} y no se encuentra vigente."
            )
        return datos

    def _revalidar_promociones_pagos(
        self,
        pagos: Sequence[DatosPagoVenta],
    ) -> None:
        """Reverifica que todas las promociones asociadas a los pagos sigan vigentes al confirmar."""
        for pago in pagos:
            if pago.medio_pago == MedioPago.CREDITO_CUOTAS or pago.promocion_id is not None:
                if pago.promocion_id is None:
                    raise ErrorPagoInvalidoVenta(
                        "El pago con credito en cuotas requiere una promocion vigente."
                    )
                self._obtener_promocion_vigente_para_pago(pago.promocion_id)

    def _crear_pago_validado(
        self,
        medio_pago: MedioPago | str,
        importe: Decimal,
        *,
        promocion_id: UUID | None = None,
    ) -> DatosPagoVenta:
        """Valida y construye un DatosPagoVenta para la subfuncion 6.14 Registrar pago (incluyendo cuotas con promocion)."""
        if isinstance(medio_pago, str) and medio_pago.strip().lower() == "saldo_a_favor":
            raise ErrorPagoInvalidoVenta(
                "El medio de pago 'saldo_a_favor' solo esta disponible en un cambio de mercaderia."
            )
        try:
            medio = MedioPago.desde_valor(medio_pago)
        except ErrorDatosCajaInvalidos as exc:
            raise ErrorPagoInvalidoVenta(str(exc)) from exc

        monto_base = _normalizar_importe_pago(importe)

        if medio == MedioPago.CREDITO_CUOTAS:
            if promocion_id is None:
                raise ErrorPagoInvalidoVenta(
                    "El pago con credito en cuotas requiere seleccionar una promocion vigente."
                )
            promo = self._obtener_promocion_vigente_para_pago(promocion_id)
            recargo = (monto_base * promo.porcentaje_recargo / _CIEN).quantize(
                _CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
            )
            importe_total = (monto_base + recargo).quantize(_CUANTIZACION_MONEDA)
            return DatosPagoVenta(
                medio_pago=medio,
                importe=importe_total,
                cuotas=promo.cuotas,
                recargo=recargo,
                promocion_id=promo.id,
            )

        if promocion_id is not None:
            raise ErrorPagoInvalidoVenta(
                f"No se puede asociar una promocion en cuotas al medio de pago '{medio.value}'."
            )

        if medio not in MEDIOS_PAGO_VENTA_MVP:
            raise ErrorPagoInvalidoVenta(
                f"El medio de pago '{medio.value}' no esta habilitado para esta venta."
            )

        return DatosPagoVenta(
            medio_pago=medio,
            importe=monto_base,
            cuotas=1,
            recargo=_CERO,
            promocion_id=None,
        )

    def _validar_datos_pago_existente(
        self,
        elemento: DatosPagoVenta,
    ) -> DatosPagoVenta:
        """Valida una instancia de DatosPagoVenta suministrada en una secuencia de pagos."""
        if elemento.medio_pago == MedioPago.CREDITO_CUOTAS:
            if elemento.promocion_id is None:
                raise ErrorPagoInvalidoVenta(
                    "Las ventas en cuotas con recargo requieren indicar una promocion vigente."
                )
            promo = self._obtener_promocion_vigente_para_pago(elemento.promocion_id)
            importe_elem = _normalizar_importe_pago(elemento.importe)
            recargo_elem = _normalizar_decimal_no_negativo(
                elemento.recargo, "recargo"
            )
            if recargo_elem == _CERO and promo.porcentaje_recargo > _CERO:
                # El llamador paso el monto base en importe sin precalcular recargo
                return self._crear_pago_validado(
                    elemento.medio_pago,
                    importe_elem,
                    promocion_id=elemento.promocion_id,
                )
            monto_base = (importe_elem - recargo_elem).quantize(
                _CUANTIZACION_MONEDA
            )
            if monto_base <= _CERO:
                raise ErrorPagoInvalidoVenta(
                    "El monto base cubierto por el pago en cuotas debe ser mayor a cero."
                )
            recargo_esperado = (
                monto_base * promo.porcentaje_recargo / _CIEN
            ).quantize(_CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP)
            if recargo_elem != recargo_esperado:
                raise ErrorPagoInvalidoVenta(
                    f"El recargo del pago ({recargo_elem}) no coincide con el porcentaje de la promocion ({promo.porcentaje_recargo}% -> {recargo_esperado})."
                )
            if elemento.cuotas not in (1, promo.cuotas):
                raise ErrorPagoInvalidoVenta(
                    f"La cantidad de cuotas del pago ({elemento.cuotas}) no coincide con la promocion seleccionada ({promo.cuotas} cuotas)."
                )
            return DatosPagoVenta(
                medio_pago=MedioPago.CREDITO_CUOTAS,
                importe=(monto_base + recargo_esperado).quantize(
                    _CUANTIZACION_MONEDA
                ),
                cuotas=promo.cuotas,
                recargo=recargo_esperado,
                promocion_id=promo.id,
            )

        if (
            elemento.promocion_id is not None
            or elemento.cuotas != 1
            or elemento.recargo != _CERO
        ):
            raise ErrorPagoInvalidoVenta(
                "Las ventas en cuotas con recargo requieren el medio de pago 'credito_cuotas' y una promocion vigente."
            )
        return self._crear_pago_validado(elemento.medio_pago, elemento.importe)

    def _normalizar_secuencia_pagos(
        self,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ],
    ) -> list[DatosPagoVenta]:
        """Valida una secuencia de pagos en formato DatosPagoVenta o tupla (medio, importe[, promocion_id])."""
        if not isinstance(pagos, Sequence) or isinstance(pagos, (str, bytes)):
            raise ErrorPagoInvalidoVenta(
                "Los pagos deben suministrarse como una secuencia de pagos."
            )

        resultado: list[DatosPagoVenta] = []
        for elemento in pagos:
            if isinstance(elemento, DatosPagoVenta):
                resultado.append(self._validar_datos_pago_existente(elemento))
            elif isinstance(elemento, tuple) and len(elemento) == 2:
                medio_raw, importe_raw = elemento
                resultado.append(self._crear_pago_validado(medio_raw, importe_raw))
            elif isinstance(elemento, tuple) and len(elemento) == 3:
                medio_raw, importe_raw, promocion_id_raw = elemento
                resultado.append(
                    self._crear_pago_validado(
                        medio_raw, importe_raw, promocion_id=promocion_id_raw
                    )
                )
            else:
                raise ErrorPagoInvalidoVenta(
                    "Cada pago debe ser una instancia de DatosPagoVenta o una tupla (medio_pago, importe[, promocion_id])."
                )
        return resultado

    @staticmethod
    def _construir_datos_venta_en_curso(
        venta_interna: _VentaEnCursoInterna,
    ) -> DatosVentaEnCurso:
        """Calcula los importes de cada renglon, descuentos, subtotal, total y saldo pendiente (CU 6.1 paso 3)."""
        subtotal_lista = _CERO
        subtotal_base = _CERO
        for r in venta_interna.renglones:
            subtotal_lista += (r.precio_lista * r.cantidad).quantize(
                _CUANTIZACION_MONEDA
            )
            subtotal_base += (r.precio_unitario_base * r.cantidad).quantize(
                _CUANTIZACION_MONEDA
            )

        items_calculados: list[DatosItemVenta] = []
        if venta_interna.porcentaje_descuento_global is not None:
            factor = (_CIEN - venta_interna.porcentaje_descuento_global) / _CIEN
            for r in venta_interna.renglones:
                precio_final = (r.precio_unitario_base * factor).quantize(
                    _CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
                )
                sub_renglon = (precio_final * r.cantidad).quantize(
                    _CUANTIZACION_MONEDA
                )
                items_calculados.append(
                    DatosItemVenta(
                        codigo_producto=r.codigo_producto,
                        nombre=r.nombre,
                        talle=r.talle,
                        cantidad=r.cantidad,
                        precio_lista=r.precio_lista,
                        precio_unitario=precio_final,
                        subtotal=sub_renglon,
                    )
                )
            subtotal_final = sum(
                (i.subtotal for i in items_calculados), _CERO
            ).quantize(_CUANTIZACION_MONEDA)
        elif (
            venta_interna.monto_descuento_global is not None
            and venta_interna.renglones
        ):
            descuento_global = venta_interna.monto_descuento_global
            if descuento_global > subtotal_base:
                raise ErrorDatosVentaInvalidos(
                    f"El monto de descuento global ({descuento_global}) supera el subtotal ({subtotal_base})."
                )
            subtotal_final = (subtotal_base - descuento_global).quantize(
                _CUANTIZACION_MONEDA
            )
            for r in venta_interna.renglones:
                if subtotal_base > _CERO:
                    proporcion = (r.precio_unitario_base * subtotal_final) / subtotal_base
                    precio_final = proporcion.quantize(
                        _CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
                    )
                else:
                    precio_final = _CERO
                sub_renglon = (precio_final * r.cantidad).quantize(
                    _CUANTIZACION_MONEDA
                )
                items_calculados.append(
                    DatosItemVenta(
                        codigo_producto=r.codigo_producto,
                        nombre=r.nombre,
                        talle=r.talle,
                        cantidad=r.cantidad,
                        precio_lista=r.precio_lista,
                        precio_unitario=precio_final,
                        subtotal=sub_renglon,
                    )
                )
            suma_subtotales_items = sum(
                (i.subtotal for i in items_calculados), _CERO
            ).quantize(_CUANTIZACION_MONEDA)
            diferencia_redondeo = (subtotal_final - suma_subtotales_items).quantize(
                _CUANTIZACION_MONEDA
            )
            if diferencia_redondeo != _CERO and items_calculados[-1].cantidad == 1:
                ultimo = items_calculados[-1]
                nuevo_precio_ultimo = (
                    ultimo.precio_unitario + diferencia_redondeo
                ).quantize(_CUANTIZACION_MONEDA)
                if nuevo_precio_ultimo >= _CERO:
                    items_calculados[-1] = DatosItemVenta(
                        codigo_producto=ultimo.codigo_producto,
                        nombre=ultimo.nombre,
                        talle=ultimo.talle,
                        cantidad=ultimo.cantidad,
                        precio_lista=ultimo.precio_lista,
                        precio_unitario=nuevo_precio_ultimo,
                        subtotal=nuevo_precio_ultimo,
                    )
        else:
            for r in venta_interna.renglones:
                sub_renglon = (r.precio_unitario_base * r.cantidad).quantize(
                    _CUANTIZACION_MONEDA
                )
                items_calculados.append(
                    DatosItemVenta(
                        codigo_producto=r.codigo_producto,
                        nombre=r.nombre,
                        talle=r.talle,
                        cantidad=r.cantidad,
                        precio_lista=r.precio_lista,
                        precio_unitario=r.precio_unitario_base,
                        subtotal=sub_renglon,
                    )
                )
            subtotal_final = subtotal_base

        descuento_total = (subtotal_lista - subtotal_final).quantize(
            _CUANTIZACION_MONEDA
        )
        if descuento_total < _CERO:
            descuento_total = _CERO

        recargo_total = sum(
            (p.recargo for p in venta_interna.pagos), _CERO
        ).quantize(_CUANTIZACION_MONEDA)
        total = (subtotal_final + recargo_total).quantize(_CUANTIZACION_MONEDA)
        total_pagado = sum(
            (p.importe for p in venta_interna.pagos), _CERO
        ).quantize(_CUANTIZACION_MONEDA)
        saldo_pendiente = max(_CERO, (total - total_pagado).quantize(_CUANTIZACION_MONEDA))

        return DatosVentaEnCurso(
            id=venta_interna.id,
            jornada_id=venta_interna.jornada_id,
            usuario_id=venta_interna.usuario_id,
            items=tuple(items_calculados),
            pagos=tuple(venta_interna.pagos),
            tipo_comprobante=venta_interna.tipo_comprobante,
            subtotal_lista=subtotal_lista,
            descuento_total=descuento_total,
            subtotal=subtotal_final,
            recargo_total=recargo_total,
            total=total,
            total_pagado=total_pagado,
            saldo_pendiente=saldo_pendiente,
            doc_tipo_comprador=venta_interna.doc_tipo_comprador,
            doc_nro_comprador=venta_interna.doc_nro_comprador,
        )

    def _persistir_venta_confirmada(
        self,
        *,
        estado_calculado: DatosVentaEnCurso,
        jornada_id: UUID,
        actor_id: UUID,
        comprobante_arca: ComprobanteEmitidoARCA | None = None,
    ) -> DatosVenta:
        """Persiste en una transaccion las entidades Venta, ItemVenta, Pago y Comprobante."""
        def _operacion_guardar(sesion: Session) -> DatosVenta:
            ahora = _ahora_buenos_aires()

            if comprobante_arca is not None:
                cae_limpio = (
                    comprobante_arca.cae.strip()
                    if isinstance(comprobante_arca.cae, str)
                    else ""
                )
                if not cae_limpio:
                    raise ErrorEmisionFacturaARCA(
                        venta_id=estado_calculado.id,
                        causa="Nunca se puede registrar un comprobante fiscal sin su CAE.",
                    )
                punto_venta_bd: int | None = comprobante_arca.punto_venta
                numero_comprobante_bd = comprobante_arca.numero_comprobante
                cae_bd: str | None = cae_limpio
                vencimiento_cae_bd: date | None = comprobante_arca.vencimiento_cae
                emitido_en_bd = comprobante_arca.emitido_en
            else:
                consulta_max_numero = select(
                    func.coalesce(func.max(Comprobante.numero_comprobante), 0)
                ).where(
                    Comprobante.tipo_comprobante
                    == TipoComprobanteVenta.TICKET_NO_FISCAL.value
                )
                ultimo_numero = int(sesion.scalar(consulta_max_numero) or 0)
                punto_venta_bd = None
                numero_comprobante_bd = ultimo_numero + 1
                cae_bd = None
                vencimiento_cae_bd = None
                emitido_en_bd = ahora

            entidad_venta = Venta(
                id=estado_calculado.id,
                jornada_id=jornada_id,
                usuario_id=actor_id,
                fecha_hora=ahora,
                subtotal=estado_calculado.subtotal,
                recargo_total=estado_calculado.recargo_total,
                total=estado_calculado.total,
                estado="completada",
                es_cambio=False,
                saldo_a_favor_aplicado=_CERO,
            )
            sesion.add(entidad_venta)
            sesion.flush()

            items_dto: list[DatosItemVenta] = []
            for item in estado_calculado.items:
                entidad_item = ItemVenta(
                    venta_id=entidad_venta.id,
                    codigo_producto=item.codigo_producto,
                    cantidad=item.cantidad,
                    precio_unitario=item.precio_unitario,
                    devuelto=False,
                )
                sesion.add(entidad_item)
                sesion.flush()
                items_dto.append(
                    DatosItemVenta(
                        id=entidad_item.id,
                        codigo_producto=item.codigo_producto,
                        nombre=item.nombre,
                        talle=item.talle,
                        cantidad=item.cantidad,
                        precio_lista=item.precio_lista,
                        precio_unitario=item.precio_unitario,
                        subtotal=item.subtotal,
                    )
                )

            pagos_dto: list[DatosPagoVenta] = []
            for pago in estado_calculado.pagos:
                entidad_pago = Pago(
                    venta_id=entidad_venta.id,
                    medio_pago=pago.medio_pago.value,
                    cuotas=pago.cuotas,
                    promocion_id=pago.promocion_id,
                    recargo=pago.recargo,
                    importe=pago.importe,
                )
                sesion.add(entidad_pago)
                sesion.flush()
                pagos_dto.append(
                    DatosPagoVenta(
                        id=entidad_pago.id,
                        medio_pago=pago.medio_pago,
                        importe=pago.importe,
                        cuotas=pago.cuotas,
                        recargo=pago.recargo,
                        promocion_id=entidad_pago.promocion_id,
                    )
                )

            entidad_comprobante = Comprobante(
                venta_id=entidad_venta.id,
                tipo_comprobante=estado_calculado.tipo_comprobante.value,
                punto_venta=punto_venta_bd,
                numero_comprobante=numero_comprobante_bd,
                cae=cae_bd,
                vencimiento_cae=vencimiento_cae_bd,
                importe_total=estado_calculado.total,
                comprobante_asociado_id=None,
                emitido_en=emitido_en_bd,
            )
            sesion.add(entidad_comprobante)
            sesion.flush()

            comprobante_dto = DatosComprobanteVenta(
                id=entidad_comprobante.id,
                venta_id=entidad_venta.id,
                tipo_comprobante=estado_calculado.tipo_comprobante,
                punto_venta=entidad_comprobante.punto_venta,
                numero_comprobante=entidad_comprobante.numero_comprobante,
                cae=entidad_comprobante.cae,
                vencimiento_cae=entidad_comprobante.vencimiento_cae,
                importe_total=entidad_comprobante.importe_total.quantize(
                    _CUANTIZACION_MONEDA
                ),
                emitido_en=entidad_comprobante.emitido_en,
            )

            return DatosVenta(
                id=entidad_venta.id,
                jornada_id=entidad_venta.jornada_id,
                usuario_id=entidad_venta.usuario_id,
                fecha_hora=entidad_venta.fecha_hora,
                subtotal_lista=estado_calculado.subtotal_lista,
                descuento_total=estado_calculado.descuento_total,
                subtotal=entidad_venta.subtotal.quantize(_CUANTIZACION_MONEDA),
                recargo_total=entidad_venta.recargo_total.quantize(
                    _CUANTIZACION_MONEDA
                ),
                total=entidad_venta.total.quantize(_CUANTIZACION_MONEDA),
                estado=entidad_venta.estado,
                items=tuple(items_dto),
                pagos=tuple(pagos_dto),
                comprobante=comprobante_dto,
            )

        return self._persistencia.ejecutar_escritura(_operacion_guardar)

    def _revertir_descuento_stock_en_emergencia(
        self,
        pares_descuento: Sequence[tuple[str, int]],
    ) -> None:
        """Restaura el stock descontado si ocurriera un fallo inesperado al persistir o emitir la venta."""
        def _operacion_restaurar(sesion: Session) -> None:
            ahora = _ahora_buenos_aires()
            for codigo, cantidad in pares_descuento:
                stk = sesion.get(Stock, codigo)
                if stk is not None:
                    stk.cantidad += cantidad
                    stk.actualizado_en = ahora
            sesion.flush()

        try:
            self._persistencia.ejecutar_escritura(_operacion_restaurar)
        except Exception:
            logger.exception(
                "Error al intentar revertir el descuento de stock tras una falla en confirmar_venta."
            )

    def _revertir_reposicion_stock_en_emergencia(
        self,
        pares_reposicion: Sequence[tuple[str, int]],
    ) -> None:
        """Restaura el stock si ocurriera un fallo inesperado luego de reponer stock en un cambio o anulacion."""
        def _operacion_restaurar(sesion: Session) -> None:
            ahora = _ahora_buenos_aires()
            for codigo, cantidad in pares_reposicion:
                stk = sesion.get(Stock, codigo)
                if stk is not None and stk.cantidad >= cantidad:
                    stk.cantidad -= cantidad
                    stk.actualizado_en = ahora
            sesion.flush()

        try:
            self._persistencia.ejecutar_escritura(_operacion_restaurar)
        except Exception:
            logger.exception(
                "Error al intentar revertir la reposicion de stock tras una falla inesperada."
            )

    # =========================================================================
    # Consulta de ventas registradas (CU 6.2 paso 2 y CU 6.10 paso 2)
    # =========================================================================

    def obtener_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosVenta:
        """Busca y devuelve el detalle de una venta registrada por su id (CU 6.2 paso 2 y CU 6.10 paso 2)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        if not isinstance(venta_id, UUID):
            raise ErrorDatosVentaInvalidos("El campo 'venta_id' debe ser un UUID valido.")

        with self._persistencia.sesion_lectura() as sesion:
            entidad = self._cargar_entidad_venta_en_sesion(sesion, venta_id)
            if entidad is None:
                logger.warning(
                    "Venta no encontrada en el historial (CU 6.2 / 6.10 Extension 2a): venta_id=%s.",
                    venta_id,
                )
                raise ErrorVentaNoEncontrada(
                    f"No se encontro una venta registrada con id '{venta_id}'."
                )
            return self._construir_datos_venta_desde_entidad(sesion, entidad)

    def buscar_venta_por_comprobante(
        self,
        numero_comprobante: int,
        *,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
        punto_venta: int | None = None,
        actor_id: UUID,
    ) -> DatosVenta:
        """Busca una venta registrada por su numero y tipo de comprobante (CU 6.2 paso 2 y CU 6.10 paso 2)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        numero_valido = _validar_cantidad_positiva(
            numero_comprobante, "numero_comprobante"
        )
        tipo_filtro: str | None = None
        if tipo_comprobante is not None:
            tipo_filtro = self._validar_tipo_comprobante_habilitado(
                tipo_comprobante
            ).value
        if punto_venta is not None:
            _validar_cantidad_positiva(punto_venta, "punto_venta")

        with self._persistencia.sesion_lectura() as sesion:
            consulta = select(Comprobante).where(
                Comprobante.numero_comprobante == numero_valido
            )
            if tipo_filtro is not None:
                consulta = consulta.where(Comprobante.tipo_comprobante == tipo_filtro)
            else:
                consulta = consulta.where(
                    Comprobante.tipo_comprobante.in_(
                        [
                            TipoComprobanteVenta.FACTURA_B.value,
                            TipoComprobanteVenta.TICKET_NO_FISCAL.value,
                        ]
                    )
                )
            if punto_venta is not None:
                consulta = consulta.where(Comprobante.punto_venta == punto_venta)

            consulta = consulta.order_by(Comprobante.emitido_en.desc())
            comprobante = sesion.scalars(consulta).first()
            if comprobante is None:
                logger.warning(
                    "Venta no encontrada por comprobante (CU 6.2 / 6.10 Extension 2a): numero=%d, tipo=%s, pto_vta=%s.",
                    numero_valido,
                    tipo_filtro,
                    punto_venta,
                )
                raise ErrorVentaNoEncontrada(
                    f"No se encontro una venta para el comprobante numero {numero_valido}."
                )

            entidad_venta = self._cargar_entidad_venta_en_sesion(
                sesion, comprobante.venta_id
            )
            if entidad_venta is None:
                raise ErrorVentaNoEncontrada(
                    f"No se encontro la venta asociada al comprobante numero {numero_valido}."
                )
            return self._construir_datos_venta_desde_entidad(sesion, entidad_venta)

    # =========================================================================
    # CU 6.2 — Realizar un cambio
    # =========================================================================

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
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        jornada = self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)

        if es_anterior_al_sistema and venta_origen_id is not None:
            raise ErrorDatosVentaInvalidos(
                "Una prenda anterior al sistema no puede tener una venta de origen asociada."
            )
        if not es_anterior_al_sistema and saldo_a_favor_manual is not None:
            raise ErrorDatosVentaInvalidos(
                "El saldo a favor manual solo se admite para prendas anteriores al sistema."
            )

        factura_origen_dto: DatosComprobanteVenta | None = None
        if venta_origen_id is not None:
            if not isinstance(venta_origen_id, UUID):
                raise ErrorDatosVentaInvalidos(
                    "El campo 'venta_origen_id' debe ser un UUID valido."
                )
            venta_origen = self.obtener_venta(venta_origen_id, actor_id=actor_id)
            if venta_origen.estado == "anulada":
                raise ErrorVentaYaAnulada(
                    f"No se puede realizar un cambio sobre la venta '{venta_origen_id}' porque esta anulada."
                )
            if (
                venta_origen.comprobante.tipo_comprobante
                == TipoComprobanteVenta.FACTURA_B
            ):
                factura_origen_dto = venta_origen.comprobante

        cambio_interno = _CambioEnCursoInterno(
            id=uuid.uuid4(),
            jornada_id=jornada.id,
            usuario_id=actor_id,
            venta_origen_id=venta_origen_id,
            es_anterior_al_sistema=bool(es_anterior_al_sistema),
            factura_origen=factura_origen_dto,
        )

        if codigo_prenda_devuelta is not None:
            es_anterior_efectivo = bool(es_anterior_al_sistema) or (
                venta_origen_id is None
            )
            prenda_dto, factura_dto = self._resolver_prenda_devuelta(
                codigo_prenda_devuelta=codigo_prenda_devuelta,
                venta_origen_id=venta_origen_id,
                es_anterior_al_sistema=es_anterior_efectivo,
                saldo_a_favor_manual=saldo_a_favor_manual,
                actor_id=actor_id,
            )
            cambio_interno.prenda_devuelta = prenda_dto
            cambio_interno.es_anterior_al_sistema = es_anterior_efectivo
            cambio_interno.factura_origen = factura_dto

        self._cambios_en_curso[cambio_interno.id] = cambio_interno
        self._gestion_caja.registrar_inicio_operacion()

        logger.info(
            "Cambio en curso iniciado (cambio_id=%s, jornada_id=%s, venta_origen_id=%s, anterior_sistema=%s) por actor_id=%s.",
            cambio_interno.id,
            jornada.id,
            cambio_interno.venta_origen_id,
            cambio_interno.es_anterior_al_sistema,
            actor_id,
        )
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def obtener_cambio_en_curso(
        self,
        cambio_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Devuelve el estado actual de un cambio en curso."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)
        return self._construir_datos_cambio_en_curso(cambio_interno)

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
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)

        if cambio_interno.nota_credito_arca is not None:
            raise ErrorCancelacionCambioConNotaCreditoEmitida(
                "No se puede modificar la prenda devuelta porque la Nota de Credito B ya fue autorizada ante ARCA."
            )

        venta_origen_efectiva = (
            venta_origen_id
            if venta_origen_id is not None
            else cambio_interno.venta_origen_id
        )
        if es_anterior_al_sistema and venta_origen_id is not None:
            raise ErrorDatosVentaInvalidos(
                "Una prenda anterior al sistema no puede tener una venta de origen asociada."
            )
        if es_anterior_al_sistema:
            venta_origen_efectiva = None

        es_anterior_efectivo = bool(es_anterior_al_sistema) or (
            venta_origen_efectiva is None and cambio_interno.es_anterior_al_sistema
        )
        if venta_origen_efectiva is None and not es_anterior_efectivo:
            es_anterior_efectivo = True

        prenda_dto, factura_dto = self._resolver_prenda_devuelta(
            codigo_prenda_devuelta=codigo_prenda_devuelta,
            venta_origen_id=venta_origen_efectiva,
            es_anterior_al_sistema=es_anterior_efectivo,
            saldo_a_favor_manual=saldo_a_favor_manual,
            actor_id=actor_id,
        )
        cambio_interno.venta_origen_id = venta_origen_efectiva
        cambio_interno.es_anterior_al_sistema = es_anterior_efectivo
        cambio_interno.prenda_devuelta = prenda_dto
        cambio_interno.factura_origen = factura_dto
        return self._construir_datos_cambio_en_curso(cambio_interno)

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
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_CAMBIO
        )
        cambio_interno = self._obtener_cambio_interno(cambio_id)

        codigo_limpio = _normalizar_codigo(codigo_producto)
        cantidad_valida = _validar_cantidad_positiva(cantidad, "cantidad")

        try:
            producto = self._gestion_catalogo.obtener_producto(
                codigo_limpio, actor_id=actor_id
            )
        except (ErrorProductoNoEncontrado, ErrorDatosProductoInvalidos) as exc:
            logger.warning(
                "Rechazo al agregar producto nuevo a cambio: codigo '%s' inexistente o no disponible.",
                codigo_limpio,
            )
            raise ErrorProductoNoDisponibleVenta(codigo_limpio) from exc

        if not producto.activo:
            raise ErrorProductoNoDisponibleVenta(codigo_limpio)

        precio_calculado = _calcular_precio_unitario_item(
            producto.precio_venta,
            precio_unitario=precio_unitario,
            porcentaje_descuento=porcentaje_descuento,
            monto_descuento_unitario=monto_descuento_unitario,
        )
        tiene_ajuste_explicito = any(
            opt is not None
            for opt in (precio_unitario, porcentaje_descuento, monto_descuento_unitario)
        )

        # Paso 6 y Extension 6a: verificar stock de la prenda nueva
        cantidad_previa = sum(
            r.cantidad
            for r in cambio_interno.renglones_nuevos
            if r.codigo_producto == codigo_limpio
        )
        cantidad_total_solicitada = cantidad_previa + cantidad_valida
        stock_disponible = producto.stock

        if stock_disponible <= 0 or cantidad_total_solicitada > stock_disponible:
            es_admin = actor.rol == RolUsuario.ADMINISTRADOR
            logger.warning(
                "Bloqueo por stock insuficiente en cambio (CU 6.2 Extension 6a): codigo='%s', disponible=%d, solicitado=%d.",
                codigo_limpio,
                stock_disponible,
                cantidad_total_solicitada,
            )
            raise ErrorStockInsuficienteVenta(
                codigo_producto=codigo_limpio,
                stock_disponible=stock_disponible,
                cantidad_solicitada=cantidad_total_solicitada,
                ofrece_ajuste_stock=es_admin,
            )

        renglon_existente = next(
            (
                r
                for r in cambio_interno.renglones_nuevos
                if r.codigo_producto == codigo_limpio
            ),
            None,
        )
        if renglon_existente is not None:
            renglon_existente.cantidad += cantidad_valida
            if tiene_ajuste_explicito:
                renglon_existente.precio_unitario_base = precio_calculado
        else:
            cambio_interno.renglones_nuevos.append(
                _RenglonEnCurso(
                    codigo_producto=producto.codigo,
                    nombre=producto.nombre,
                    talle=producto.talle,
                    cantidad=cantidad_valida,
                    precio_lista=producto.precio_venta.quantize(_CUANTIZACION_MONEDA),
                    precio_unitario_base=precio_calculado,
                )
            )

        return self._construir_datos_cambio_en_curso(cambio_interno)

    def quitar_producto_de_cambio(
        self,
        cambio_id: UUID,
        codigo_producto: str,
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Quita un renglon de prenda nueva del cambio en curso y recalcula la diferencia."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)
        codigo_limpio = _normalizar_codigo(codigo_producto)

        indice = next(
            (
                idx
                for idx, r in enumerate(cambio_interno.renglones_nuevos)
                if r.codigo_producto == codigo_limpio
            ),
            None,
        )
        if indice is None:
            raise ErrorDatosVentaInvalidos(
                f"El producto '{codigo_limpio}' no se encuentra entre las prendas nuevas del cambio."
            )

        cambio_interno.renglones_nuevos.pop(indice)
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def actualizar_cantidad_producto_en_cambio(
        self,
        cambio_id: UUID,
        codigo_producto: str,
        cantidad_nueva: int,
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Actualiza la cantidad de una prenda nueva en el cambio en curso (o la quita si es 0) verificando stock."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_CAMBIO
        )
        cambio_interno = self._obtener_cambio_interno(cambio_id)
        codigo_limpio = _normalizar_codigo(codigo_producto)

        if isinstance(cantidad_nueva, bool) or not isinstance(cantidad_nueva, int):
            raise ErrorDatosVentaInvalidos(
                "El campo 'cantidad_nueva' debe ser un numero entero."
            )
        if cantidad_nueva < 0:
            raise ErrorDatosVentaInvalidos(
                "El campo 'cantidad_nueva' no puede ser negativo."
            )
        if cantidad_nueva == 0:
            return self.quitar_producto_de_cambio(
                cambio_id, codigo_limpio, actor_id=actor_id
            )

        renglon_existente = next(
            (
                r
                for r in cambio_interno.renglones_nuevos
                if r.codigo_producto == codigo_limpio
            ),
            None,
        )
        if renglon_existente is None:
            raise ErrorDatosVentaInvalidos(
                f"El producto '{codigo_limpio}' no se encuentra entre las prendas nuevas del cambio."
            )

        try:
            producto = self._gestion_catalogo.obtener_producto(
                codigo_limpio, actor_id=actor_id
            )
        except (ErrorProductoNoEncontrado, ErrorDatosProductoInvalidos) as exc:
            raise ErrorProductoNoDisponibleVenta(codigo_limpio) from exc

        if not producto.activo:
            raise ErrorProductoNoDisponibleVenta(codigo_limpio)

        if producto.stock <= 0 or cantidad_nueva > producto.stock:
            es_admin = actor.rol == RolUsuario.ADMINISTRADOR
            raise ErrorStockInsuficienteVenta(
                codigo_producto=codigo_limpio,
                stock_disponible=producto.stock,
                cantidad_solicitada=cantidad_nueva,
                ofrece_ajuste_stock=es_admin,
            )

        renglon_existente.cantidad = cantidad_nueva
        return self._construir_datos_cambio_en_curso(cambio_interno)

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
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)
        tipo_valido = self._validar_tipo_comprobante_habilitado(tipo_comprobante)
        cambio_interno.tipo_comprobante = tipo_valido
        cambio_interno.doc_tipo_comprador = doc_tipo
        cambio_interno.doc_nro_comprador = doc_nro
        return self._construir_datos_cambio_en_curso(cambio_interno)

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
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)

        if isinstance(medio_pago, str) and medio_pago.strip().lower() == "saldo_a_favor":
            if promocion_id is not None:
                raise ErrorPagoInvalidoVenta(
                    "No se puede asociar una promocion al medio de pago 'saldo_a_favor'."
                )
            importe_valido = _normalizar_importe_pago(importe)
            saldo_actual = (
                cambio_interno.prenda_devuelta.saldo_a_favor
                if cambio_interno.prenda_devuelta is not None
                else _CERO
            )
            if importe_valido != saldo_actual:
                raise ErrorPagoInvalidoVenta(
                    f"El importe de 'saldo_a_favor' ({importe_valido}) debe coincidir con el saldo a favor de la prenda devuelta ({saldo_actual})."
                )
            return self._construir_datos_cambio_en_curso(cambio_interno)

        pago_valido = self._crear_pago_validado(
            medio_pago, importe, promocion_id=promocion_id
        )
        cambio_interno.pagos.append(pago_valido)
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def reemplazar_pagos_en_cambio(
        self,
        cambio_id: UUID,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ],
        *,
        actor_id: UUID,
    ) -> DatosCambioEnCurso:
        """Reemplaza la lista de pagos de la diferencia en un cambio en curso."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._obtener_cambio_interno(cambio_id)

        saldo_actual = (
            cambio_interno.prenda_devuelta.saldo_a_favor
            if cambio_interno.prenda_devuelta is not None
            else _CERO
        )
        pagos_normalizados = self._normalizar_secuencia_pagos_cambio(
            pagos, saldo_a_favor=saldo_actual
        )
        cambio_interno.pagos = list(pagos_normalizados)
        return self._construir_datos_cambio_en_curso(cambio_interno)

    def confirmar_cambio(
        self,
        cambio_id: UUID,
        *,
        actor_id: UUID,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ]
        | None = None,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
        doc_tipo: int | None = None,
        doc_nro: int | None = None,
    ) -> DatosCambio:
        """Verifica que el total cubra el saldo y los pagos la diferencia, emite comprobantes, actualiza stock y persiste (CU 6.2 pasos 7 a 13)."""
        actor = self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.REALIZAR_CAMBIO
        )
        cambio_interno = self._obtener_cambio_interno(cambio_id)

        if cambio_interno.prenda_devuelta is None:
            raise ErrorDatosVentaInvalidos(
                "Debe seleccionar la prenda a devolver antes de confirmar el cambio."
            )
        if not cambio_interno.renglones_nuevos:
            raise ErrorDatosVentaInvalidos(
                "Debe agregar al menos una prenda nueva para confirmar el cambio."
            )

        if tipo_comprobante is not None:
            cambio_interno.tipo_comprobante = (
                self._validar_tipo_comprobante_habilitado(tipo_comprobante)
            )
        else:
            self._validar_tipo_comprobante_habilitado(cambio_interno.tipo_comprobante)

        if doc_tipo is not None:
            cambio_interno.doc_tipo_comprador = doc_tipo
        if doc_nro is not None:
            cambio_interno.doc_nro_comprador = doc_nro

        if pagos is not None:
            cambio_interno.pagos = list(
                self._normalizar_secuencia_pagos_cambio(
                    pagos,
                    saldo_a_favor=cambio_interno.prenda_devuelta.saldo_a_favor,
                )
            )
        else:
            self._revalidar_promociones_pagos(cambio_interno.pagos)

        estado = self._construir_datos_cambio_en_curso(cambio_interno)

        # Paso 7 y Extension 7a: verificar que el total de las prendas nuevas cubra el saldo a favor
        if estado.total < estado.saldo_a_favor:
            logger.warning(
                "Cambio rechazado (CU 6.2 Extension 7a): total_nuevo=%s < saldo_a_favor=%s (cambio_id=%s).",
                estado.total,
                estado.saldo_a_favor,
                cambio_id,
            )
            raise ErrorCambioMenorAlSaldo(
                saldo_a_favor=estado.saldo_a_favor,
                total_nuevo=estado.total,
            )

        # Paso 9 (Subfuncion 6.14): verificar que los pagos cubran exactamente la diferencia
        if estado.total_pagado < estado.diferencia_a_pagar:
            logger.warning(
                "Confirmacion de cambio rechazada: pagos=%s < diferencia_a_pagar=%s (cambio_id=%s).",
                estado.total_pagado,
                estado.diferencia_a_pagar,
                cambio_id,
            )
            raise ErrorPagoInsuficiente(
                total_venta=estado.diferencia_a_pagar,
                total_pagado=estado.total_pagado,
            )

        if estado.total_pagado > estado.diferencia_a_pagar:
            logger.warning(
                "Confirmacion de cambio rechazada: pagos=%s > diferencia_a_pagar=%s (cambio_id=%s).",
                estado.total_pagado,
                estado.diferencia_a_pagar,
                cambio_id,
            )
            raise ErrorPagoExcedeTotal(
                total_venta=estado.diferencia_a_pagar,
                total_pagado=estado.total_pagado,
            )

        # Verificar caja abierta y disponibilidad de stock de las prendas nuevas antes de emitir en ARCA
        jornada_abierta = self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)
        cambio_interno.jornada_id = jornada_abierta.id

        for item_calc in estado.items_nuevos:
            try:
                prod_actual = self._gestion_catalogo.obtener_producto(
                    item_calc.codigo_producto, actor_id=actor_id
                )
            except ErrorProductoNoEncontrado as exc:
                raise ErrorProductoNoDisponibleVenta(item_calc.codigo_producto) from exc

            if not prod_actual.activo:
                raise ErrorProductoNoDisponibleVenta(item_calc.codigo_producto)

            if prod_actual.stock <= 0 or prod_actual.stock < item_calc.cantidad:
                raise ErrorStockInsuficienteVenta(
                    codigo_producto=item_calc.codigo_producto,
                    stock_disponible=prod_actual.stock,
                    cantidad_solicitada=item_calc.cantidad,
                    ofrece_ajuste_stock=(actor.rol == RolUsuario.ADMINISTRADOR),
                )

        # Si hay venta origen, re-verificar que la prenda devuelta no haya sido devuelta en paralelo
        if (
            not cambio_interno.es_anterior_al_sistema
            and cambio_interno.venta_origen_id is not None
        ):
            self._verificar_prenda_origen_aun_disponible(
                venta_origen_id=cambio_interno.venta_origen_id,
                codigo_prenda_devuelta=cambio_interno.prenda_devuelta.codigo_producto,
            )

        # Paso 10 y Extension 10a: si la venta original fue facturada, emitir Nota de Credito B por la prenda
        # y por el valor de la venta original (si aun no fue emitida en un intento previo de este cambio).
        if (
            cambio_interno.factura_origen is not None
            and cambio_interno.nota_credito_arca is None
        ):
            valor_nc = cambio_interno.prenda_devuelta.valor_venta_original
            if valor_nc is None or valor_nc <= _CERO:
                raise ErrorDatosVentaInvalidos(
                    "El valor de venta original de la prenda devuelta debe ser mayor a cero para emitir la Nota de Credito B."
                )
            cambio_interno.nota_credito_arca = self.emitir_nota_credito_fiscal(
                importe_total=valor_nc,
                factura_asociada=cambio_interno.factura_origen,
                actor_id=actor_id,
                doc_tipo=estado.doc_tipo_comprador,
                doc_nro=estado.doc_nro_comprador,
            )

        # Paso 11 y Extension 11a: si la nueva venta es facturada, emitir la Factura B
        comprobante_nueva_venta_arca: ComprobanteEmitidoARCA | None = None
        if estado.tipo_comprobante == TipoComprobanteVenta.FACTURA_B:
            comprobante_nueva_venta_arca = self._solicitar_factura_b_arca(
                venta_id=cambio_id,
                importe_total=estado.total,
                doc_tipo=estado.doc_tipo_comprador,
                doc_nro=estado.doc_nro_comprador,
            )

        # Paso 12: sumar la prenda devuelta al stock y descontar las prendas nuevas
        par_devolucion = [(cambio_interno.prenda_devuelta.codigo_producto, 1)]
        pares_descuento = [
            (item.codigo_producto, item.cantidad) for item in estado.items_nuevos
        ]
        self._gestion_stock.reponer_stock(par_devolucion, actor_id=actor_id)
        try:
            self._gestion_stock.descontar_stock(pares_descuento, actor_id=actor_id)
        except Exception as exc:
            self._revertir_reposicion_stock_en_emergencia(par_devolucion)
            if isinstance(exc, ErrorStockInsuficiente):
                raise ErrorStockInsuficienteVenta(
                    codigo_producto=exc.codigo_producto,
                    stock_disponible=exc.stock_disponible,
                    cantidad_solicitada=exc.cantidad_solicitada,
                    ofrece_ajuste_stock=(actor.rol == RolUsuario.ADMINISTRADOR),
                ) from exc
            if isinstance(exc, ErrorProductoStockNoEncontrado):
                raise ErrorProductoNoDisponibleVenta(
                    pares_descuento[0][0], str(exc)
                ) from exc
            raise

        # Persistir la nueva venta del cambio, el marcado de devuelto y los comprobantes
        try:
            datos_cambio = self._persistir_cambio_confirmado(
                cambio_interno=cambio_interno,
                estado=estado,
                jornada_id=jornada_abierta.id,
                actor_id=actor_id,
                comprobante_nueva_venta_arca=comprobante_nueva_venta_arca,
            )
        except Exception:
            self._revertir_descuento_stock_en_emergencia(pares_descuento)
            self._revertir_reposicion_stock_en_emergencia(par_devolucion)
            raise

        self._cambios_en_curso.pop(cambio_id, None)
        self._gestion_caja.registrar_fin_operacion()

        # Paso 13: emitir el comprobante mediante la interfaz Impresion sin revertir el cambio si falla la impresora
        self._imprimir_comprobante_seguro(
            datos_cambio.venta_nueva.comprobante, datos_cambio.venta_nueva
        )

        logger.info(
            "Cambio confirmado (cambio_id=%s, venta_nueva_id=%s, prenda_devuelta=%s, saldo_a_favor=%s, diferencia=%s, nc_cae=%s, comprobante_nuevo=%s #%d) por actor_id=%s.",
            cambio_id,
            datos_cambio.venta_nueva.id,
            datos_cambio.prenda_devuelta.codigo_producto,
            datos_cambio.saldo_a_favor_aplicado,
            datos_cambio.diferencia_abonada,
            datos_cambio.nota_credito.cae if datos_cambio.nota_credito else None,
            datos_cambio.venta_nueva.comprobante.tipo_comprobante,
            datos_cambio.venta_nueva.comprobante.numero_comprobante,
            actor_id,
        )
        return datos_cambio

    def cancelar_cambio(
        self,
        cambio_id: UUID,
        *,
        actor_id: UUID,
    ) -> None:
        """Cancela un cambio en curso salvo que ya se haya emitido la Nota de Credito B en ARCA (CU 6.2 Ext *a)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
        cambio_interno = self._cambios_en_curso.get(cambio_id)
        if cambio_interno is None:
            raise ErrorCambioEnCursoNoEncontrado(
                f"No existe un cambio en curso activo con id '{cambio_id}'."
            )

        if cambio_interno.nota_credito_arca is not None:
            logger.warning(
                "Intento rechazado de cancelar cambio con Nota de Credito B ya emitida (cambio_id=%s, cae_nc=%s).",
                cambio_id,
                cambio_interno.nota_credito_arca.cae,
            )
            raise ErrorCancelacionCambioConNotaCreditoEmitida(
                "No se puede cancelar el cambio porque la Nota de Credito B ya fue emitida ante ARCA. "
                "Debe reintentar la emision de la nueva Factura B o finalizar emitiendo un Ticket no fiscal."
            )

        self._cambios_en_curso.pop(cambio_id, None)
        self._gestion_caja.registrar_fin_operacion()
        logger.info(
            "Cambio en curso cancelado sin efectos (CU 6.2 Extension *a, cambio_id=%s) por actor_id=%s.",
            cambio_id,
            actor_id,
        )

    def realizar_cambio(
        self,
        *,
        codigo_prenda_devuelta: str,
        items_nuevos: Sequence[ItemVentaEntrada | tuple[str, int]],
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ] = (),
        actor_id: UUID,
        venta_origen_id: UUID | None = None,
        es_anterior_al_sistema: bool = False,
        saldo_a_favor_manual: Decimal | None = None,
        tipo_comprobante: TipoComprobanteVenta | str = TipoComprobanteVenta.TICKET_NO_FISCAL,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosCambio:
        """Ejecuta el flujo completo de un cambio en una sola operacion (CU 6.2)."""
        if not items_nuevos:
            self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_CAMBIO)
            self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)
            raise ErrorDatosVentaInvalidos(
                "Debe incluir al menos una prenda nueva para realizar un cambio."
            )

        cambio_en_curso = self.iniciar_cambio(
            actor_id=actor_id,
            venta_origen_id=venta_origen_id,
            codigo_prenda_devuelta=codigo_prenda_devuelta,
            es_anterior_al_sistema=es_anterior_al_sistema,
            saldo_a_favor_manual=saldo_a_favor_manual,
        )
        try:
            for item_raw in items_nuevos:
                if isinstance(item_raw, ItemVentaEntrada):
                    self.agregar_producto_a_cambio(
                        cambio_en_curso.id,
                        item_raw.codigo_producto,
                        item_raw.cantidad,
                        actor_id=actor_id,
                        precio_unitario=item_raw.precio_unitario,
                        porcentaje_descuento=item_raw.porcentaje_descuento,
                        monto_descuento_unitario=item_raw.monto_descuento_unitario,
                    )
                elif isinstance(item_raw, tuple) and len(item_raw) == 2:
                    codigo_item, cantidad_item = item_raw
                    self.agregar_producto_a_cambio(
                        cambio_en_curso.id,
                        codigo_item,
                        cantidad_item,
                        actor_id=actor_id,
                    )
                else:
                    raise ErrorDatosVentaInvalidos(
                        "Cada item nuevo del cambio debe ser ItemVentaEntrada o una tupla (codigo_producto, cantidad)."
                    )

            self.seleccionar_comprobante_cambio(
                cambio_en_curso.id,
                tipo_comprobante,
                actor_id=actor_id,
                doc_tipo=doc_tipo,
                doc_nro=doc_nro,
            )

            return self.confirmar_cambio(
                cambio_en_curso.id,
                actor_id=actor_id,
                pagos=pagos,
            )
        except Exception:
            interno = self._cambios_en_curso.get(cambio_en_curso.id)
            if interno is not None and interno.nota_credito_arca is None:
                self.cancelar_cambio(cambio_en_curso.id, actor_id=actor_id)
            raise

    # =========================================================================
    # CU 6.10 — Anular una venta
    # =========================================================================

    def anular_venta(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        doc_tipo: int = DOC_TIPO_CONSUMIDOR_FINAL,
        doc_nro: int = 0,
    ) -> DatosAnulacionVenta:
        """Anula una venta como Administrador con caja abierta, emite NC si fue facturada, repone stock y refleja en la jornada actual (CU 6.10)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.ANULAR_VENTA)
        jornada_actual = self._gestion_caja.exigir_caja_abierta(actor_id=actor_id)

        if not isinstance(venta_id, UUID):
            raise ErrorDatosVentaInvalidos("El campo 'venta_id' debe ser un UUID valido.")

        with self._persistencia.sesion_lectura() as sesion:
            entidad_venta = self._cargar_entidad_venta_en_sesion(sesion, venta_id)
            if entidad_venta is None:
                logger.warning(
                    "Anulacion rechazada (CU 6.10 Extension 2a): la venta '%s' no existe.",
                    venta_id,
                )
                raise ErrorVentaNoEncontrada(
                    f"No existe una venta registrada con id '{venta_id}'."
                )

            if entidad_venta.estado == "anulada":
                logger.warning(
                    "Anulacion rechazada (CU 6.10 Extension 3a): la venta '%s' ya se encuentra anulada.",
                    venta_id,
                )
                raise ErrorVentaYaAnulada(
                    f"La venta con id '{venta_id}' ya se encuentra anulada."
                )

            datos_venta_previa = self._construir_datos_venta_desde_entidad(
                sesion, entidad_venta
            )
            total_nc_previas = sum(
                (
                    c.importe_total.quantize(_CUANTIZACION_MONEDA)
                    for c in entidad_venta.comprobantes
                    if c.tipo_comprobante == TipoComprobanteFiscal.NOTA_CREDITO_B.value
                ),
                _CERO,
            ).quantize(_CUANTIZACION_MONEDA)

        # Reponer solo los items no devueltos previamente en un cambio
        items_a_reponer: list[tuple[str, int]] = [
            (item.codigo_producto, item.cantidad)
            for item in datos_venta_previa.items
            if not item.devuelto and item.cantidad > 0
        ]

        # Paso 5 y Extension 5a: si la venta fue facturada, emitir la Nota de Credito B ante ARCA
        comprobante_nc_arca: ComprobanteEmitidoARCA | None = None
        importe_nc = _CERO
        if (
            datos_venta_previa.comprobante.tipo_comprobante
            == TipoComprobanteVenta.FACTURA_B
        ):
            importe_nc = (
                datos_venta_previa.comprobante.importe_total - total_nc_previas
            ).quantize(_CUANTIZACION_MONEDA)
            if importe_nc > _CERO:
                comprobante_nc_arca = self.emitir_nota_credito_fiscal(
                    importe_total=importe_nc,
                    factura_asociada=datos_venta_previa.comprobante,
                    actor_id=actor_id,
                    doc_tipo=doc_tipo,
                    doc_nro=doc_nro,
                )

        # Paso 6: reponer stock de los items no devueltos
        if items_a_reponer:
            self._gestion_stock.reponer_stock(items_a_reponer, actor_id=actor_id)

        # Marcar la venta como anulada, asociar a la jornada actual y persistir la Nota de Credito B
        def _operacion_anular(sesion: Session) -> tuple[DatosVenta, DatosComprobanteVenta | None]:
            entidad = self._cargar_entidad_venta_en_sesion(sesion, venta_id)
            if entidad is None:
                raise ErrorVentaNoEncontrada(
                    f"No existe una venta registrada con id '{venta_id}'."
                )
            if entidad.estado == "anulada":
                raise ErrorVentaYaAnulada(
                    f"La venta con id '{venta_id}' ya se encuentra anulada."
                )

            ahora = _ahora_buenos_aires()
            entidad.estado = "anulada"
            entidad.anulada_en = ahora
            entidad.anulada_por_id = actor_id
            entidad.jornada_anulacion_id = jornada_actual.id

            nc_dto: DatosComprobanteVenta | None = None
            if comprobante_nc_arca is not None:
                cae_nc = (
                    comprobante_nc_arca.cae.strip()
                    if isinstance(comprobante_nc_arca.cae, str)
                    else ""
                )
                if not cae_nc:
                    raise ErrorEmisionNotaCreditoARCA(
                        causa="Nunca se puede registrar una Nota de Credito B sin su CAE."
                    )
                entidad_nc = Comprobante(
                    venta_id=entidad.id,
                    tipo_comprobante=TipoComprobanteFiscal.NOTA_CREDITO_B.value,
                    punto_venta=comprobante_nc_arca.punto_venta,
                    numero_comprobante=comprobante_nc_arca.numero_comprobante,
                    cae=cae_nc,
                    vencimiento_cae=comprobante_nc_arca.vencimiento_cae,
                    importe_total=importe_nc,
                    comprobante_asociado_id=datos_venta_previa.comprobante.id,
                    emitido_en=comprobante_nc_arca.emitido_en,
                )
                entidad.comprobantes.append(entidad_nc)
                sesion.add(entidad_nc)
                sesion.flush()
                nc_dto = DatosComprobanteVenta(
                    id=entidad_nc.id,
                    venta_id=entidad.id,
                    tipo_comprobante=entidad_nc.tipo_comprobante,
                    punto_venta=entidad_nc.punto_venta,
                    numero_comprobante=entidad_nc.numero_comprobante,
                    cae=entidad_nc.cae,
                    vencimiento_cae=entidad_nc.vencimiento_cae,
                    importe_total=entidad_nc.importe_total.quantize(
                        _CUANTIZACION_MONEDA
                    ),
                    emitido_en=entidad_nc.emitido_en,
                    comprobante_asociado_id=entidad_nc.comprobante_asociado_id,
                )

            sesion.flush()
            datos_venta_anulada = self._construir_datos_venta_desde_entidad(
                sesion, entidad
            )
            return datos_venta_anulada, nc_dto

        try:
            venta_anulada_dto, nota_credito_dto = (
                self._persistencia.ejecutar_escritura(_operacion_anular)
            )
        except Exception:
            if items_a_reponer:
                self._revertir_reposicion_stock_en_emergencia(items_a_reponer)
            raise

        if nota_credito_dto is not None:
            self._imprimir_comprobante_seguro(
                nota_credito_dto, venta_anulada_dto
            )

        logger.info(
            "Venta anulada (venta_id=%s, jornada_origen=%s, jornada_anulacion=%s, total=%s, nc_cae=%s) por actor_id=%s.",
            venta_anulada_dto.id,
            venta_anulada_dto.jornada_id,
            jornada_actual.id,
            venta_anulada_dto.total,
            nota_credito_dto.cae if nota_credito_dto is not None else None,
            actor_id,
        )
        return DatosAnulacionVenta(
            venta=venta_anulada_dto,
            jornada_anulacion_id=jornada_actual.id,
            nota_credito=nota_credito_dto,
            items_stock_repuesto=tuple(items_a_reponer),
        )

    def reimprimir_comprobante(
        self,
        venta_id: UUID,
        *,
        actor_id: UUID,
        tipo_comprobante: TipoComprobanteVenta | str | None = None,
    ) -> DatosComprobanteVenta:
        """Reimprime el comprobante de una venta registrada (o su Nota de Credito B asociada)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        datos_venta = self.obtener_venta(venta_id, actor_id=actor_id)

        comprobante_objetivo = datos_venta.comprobante
        if tipo_comprobante is not None:
            tipo_limpio = (
                tipo_comprobante.value
                if isinstance(tipo_comprobante, TipoComprobanteVenta)
                else str(tipo_comprobante).strip().lower()
            )
            if tipo_limpio == TipoComprobanteFiscal.NOTA_CREDITO_B.value:
                if datos_venta.nota_credito is None:
                    raise ErrorDatosVentaInvalidos(
                        f"La venta '{venta_id}' no posee una Nota de Credito B asociada para reimprimir."
                    )
                comprobante_objetivo = datos_venta.nota_credito
            else:
                tipo_valido = self._validar_tipo_comprobante_habilitado(
                    tipo_comprobante
                )
                if datos_venta.comprobante.tipo_comprobante != tipo_valido:
                    raise ErrorDatosVentaInvalidos(
                        f"El comprobante principal de la venta '{venta_id}' es "
                        f"'{datos_venta.comprobante.tipo_comprobante}', no '{tipo_valido.value}'."
                    )
                comprobante_objetivo = datos_venta.comprobante

        try:
            self._impresion.imprimir_comprobante(
                comprobante_objetivo, datos_venta
            )
        except ErrorImpresionComprobante:
            raise
        except Exception as exc:
            raise ErrorImpresionComprobante(
                f"Fallo al reimprimir el comprobante #{comprobante_objetivo.numero_comprobante}: {exc}"
            ) from exc

        logger.info(
            "Comprobante reimpreso (venta_id=%s, tipo=%s, nro=%d) por actor_id=%s.",
            venta_id,
            comprobante_objetivo.tipo_comprobante,
            comprobante_objetivo.numero_comprobante,
            actor_id,
        )
        return comprobante_objetivo

    def _imprimir_comprobante_seguro(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> None:
        """Invoca la interfaz Impresion registrando en log cualquier error fisico sin revertir la operacion ya confirmada."""
        try:
            self._impresion.imprimir_comprobante(comprobante, venta)
        except Exception as exc:
            logger.error(
                "Error de impresora al emitir comprobante (venta_id=%s, tipo=%s, nro=%d, cae=%s). "
                "La operacion ya fue confirmada y puede reimprimirse: %s",
                venta.id,
                comprobante.tipo_comprobante,
                comprobante.numero_comprobante,
                comprobante.cae,
                exc,
            )

    # =========================================================================
    # Helpers internos para cambios y anulaciones
    # =========================================================================

    def _obtener_cambio_interno(self, cambio_id: UUID) -> _CambioEnCursoInterno:
        """Busca un cambio en curso activo o lanza ErrorCambioEnCursoNoEncontrado."""
        cambio_interno = self._cambios_en_curso.get(cambio_id)
        if cambio_interno is None:
            raise ErrorCambioEnCursoNoEncontrado(
                f"No existe un cambio en curso activo con id '{cambio_id}'."
            )
        return cambio_interno

    def _resolver_prenda_devuelta(
        self,
        *,
        codigo_prenda_devuelta: str,
        venta_origen_id: UUID | None,
        es_anterior_al_sistema: bool,
        saldo_a_favor_manual: Decimal | None,
        actor_id: UUID,
    ) -> tuple[DatosPrendaDevuelta, DatosComprobanteVenta | None]:
        """Valida la prenda devuelta y calcula su saldo a favor (precio actual o manual) y valor de venta original."""
        codigo_limpio = _normalizar_codigo(codigo_prenda_devuelta)

        if not es_anterior_al_sistema and saldo_a_favor_manual is not None:
            raise ErrorDatosVentaInvalidos(
                "El saldo a favor manual solo se admite para prendas anteriores al sistema."
            )

        with self._persistencia.sesion_lectura() as sesion:
            # Permitir devolver la prenda aunque el producto haya sido desactivado en el catalogo
            producto = sesion.get(Producto, codigo_limpio)
            if producto is None:
                raise ErrorPrendaDevueltaInvalida(
                    f"El producto con codigo '{codigo_limpio}' no existe en el catalogo."
                )

            precio_actual = producto.precio_venta.quantize(_CUANTIZACION_MONEDA)

            if es_anterior_al_sistema:
                if saldo_a_favor_manual is not None:
                    saldo_a_favor = _normalizar_importe_pago(saldo_a_favor_manual)
                else:
                    saldo_a_favor = precio_actual
                return (
                    DatosPrendaDevuelta(
                        codigo_producto=producto.codigo,
                        nombre=producto.nombre,
                        talle=producto.talle,
                        saldo_a_favor=saldo_a_favor,
                        valor_venta_original=None,
                        es_anterior_al_sistema=True,
                        item_venta_origen_id=None,
                    ),
                    None,
                )

            if venta_origen_id is None:
                raise ErrorDatosVentaInvalidos(
                    "Debe indicar 'venta_origen_id' o marcar 'es_anterior_al_sistema=True'."
                )

            entidad_venta = self._cargar_entidad_venta_en_sesion(
                sesion, venta_origen_id
            )
            if entidad_venta is None:
                raise ErrorVentaNoEncontrada(
                    f"No se encontro una venta registrada con id '{venta_origen_id}'."
                )
            if entidad_venta.estado == "anulada":
                raise ErrorVentaYaAnulada(
                    f"No se puede realizar un cambio sobre la venta '{venta_origen_id}' porque esta anulada."
                )

            items_del_codigo = [
                item
                for item in entidad_venta.items
                if item.codigo_producto == codigo_limpio
            ]
            if not items_del_codigo:
                raise ErrorPrendaDevueltaInvalida(
                    f"La prenda con codigo '{codigo_limpio}' no pertenece a la venta original '{venta_origen_id}'."
                )

            item_disponible = next(
                (
                    item
                    for item in items_del_codigo
                    if not item.devuelto and item.cantidad > 0
                ),
                None,
            )
            if item_disponible is None:
                logger.warning(
                    "Rechazo de segundo cambio sobre la misma prenda (CU 6.2): codigo='%s', venta_origen_id=%s.",
                    codigo_limpio,
                    venta_origen_id,
                )
                raise ErrorPrendaYaDevuelta(codigo_limpio)

            datos_venta_origen = self._construir_datos_venta_desde_entidad(
                sesion, entidad_venta
            )
            factura_origen_dto: DatosComprobanteVenta | None = None
            if (
                datos_venta_origen.comprobante.tipo_comprobante
                == TipoComprobanteVenta.FACTURA_B
            ):
                factura_origen_dto = datos_venta_origen.comprobante

            valor_original = item_disponible.precio_unitario.quantize(
                _CUANTIZACION_MONEDA
            )

            return (
                DatosPrendaDevuelta(
                    codigo_producto=producto.codigo,
                    nombre=producto.nombre,
                    talle=producto.talle,
                    saldo_a_favor=precio_actual,
                    valor_venta_original=valor_original,
                    es_anterior_al_sistema=False,
                    item_venta_origen_id=item_disponible.id,
                ),
                factura_origen_dto,
            )

    def _verificar_prenda_origen_aun_disponible(
        self,
        *,
        venta_origen_id: UUID,
        codigo_prenda_devuelta: str,
    ) -> None:
        """Verifica en lectura que la prenda de la venta origen siga disponible para devolucion."""
        with self._persistencia.sesion_lectura() as sesion:
            entidad_venta = self._cargar_entidad_venta_en_sesion(
                sesion, venta_origen_id
            )
            if entidad_venta is None:
                raise ErrorVentaNoEncontrada(
                    f"No se encontro una venta registrada con id '{venta_origen_id}'."
                )
            if entidad_venta.estado == "anulada":
                raise ErrorVentaYaAnulada(
                    f"No se puede realizar un cambio sobre la venta '{venta_origen_id}' porque esta anulada."
                )
            items_del_codigo = [
                item
                for item in entidad_venta.items
                if item.codigo_producto == codigo_prenda_devuelta
            ]
            if not items_del_codigo:
                raise ErrorPrendaDevueltaInvalida(
                    f"La prenda con codigo '{codigo_prenda_devuelta}' no pertenece a la venta original '{venta_origen_id}'."
                )
            item_disponible = next(
                (
                    item
                    for item in items_del_codigo
                    if not item.devuelto and item.cantidad > 0
                ),
                None,
            )
            if item_disponible is None:
                raise ErrorPrendaYaDevuelta(codigo_prenda_devuelta)

    def _normalizar_secuencia_pagos_cambio(
        self,
        pagos: Sequence[
            DatosPagoVenta
            | tuple[MedioPago | str, Decimal]
            | tuple[MedioPago | str, Decimal, UUID | None]
        ],
        *,
        saldo_a_favor: Decimal,
    ) -> list[DatosPagoVenta]:
        """Valida los pagos de la diferencia en un cambio, admitiendo opcionalmente la mencion de 'saldo_a_favor'."""
        if not isinstance(pagos, Sequence) or isinstance(pagos, (str, bytes)):
            raise ErrorPagoInvalidoVenta(
                "Los pagos deben suministrarse como una secuencia de pagos."
            )

        resultado: list[DatosPagoVenta] = []
        for elemento in pagos:
            if isinstance(elemento, DatosPagoVenta):
                resultado.append(self._validar_datos_pago_existente(elemento))
            elif isinstance(elemento, tuple) and len(elemento) in (2, 3):
                medio_raw = elemento[0]
                importe_raw = elemento[1]
                promocion_id_raw = elemento[2] if len(elemento) == 3 else None
                if (
                    isinstance(medio_raw, str)
                    and medio_raw.strip().lower() == "saldo_a_favor"
                ):
                    if promocion_id_raw is not None:
                        raise ErrorPagoInvalidoVenta(
                            "No se puede asociar una promocion al medio de pago 'saldo_a_favor'."
                        )
                    importe_valido = _normalizar_importe_pago(importe_raw)
                    if importe_valido != saldo_a_favor:
                        raise ErrorPagoInvalidoVenta(
                            f"El importe de 'saldo_a_favor' ({importe_valido}) debe coincidir con el saldo a favor de la prenda devuelta ({saldo_a_favor})."
                        )
                    continue
                resultado.append(
                    self._crear_pago_validado(
                        medio_raw, importe_raw, promocion_id=promocion_id_raw
                    )
                )
            else:
                raise ErrorPagoInvalidoVenta(
                    "Cada pago debe ser una instancia de DatosPagoVenta o una tupla (medio_pago, importe[, promocion_id])."
                )
        return resultado

    @staticmethod
    def _construir_datos_cambio_en_curso(
        cambio_interno: _CambioEnCursoInterno,
    ) -> DatosCambioEnCurso:
        """Calcula importes, saldo a favor, diferencia a pagar y saldo pendiente de un cambio en curso (CU 6.2)."""
        subtotal_lista = _CERO
        subtotal_final = _CERO
        items_calculados: list[DatosItemVenta] = []

        for r in cambio_interno.renglones_nuevos:
            sub_lista = (r.precio_lista * r.cantidad).quantize(_CUANTIZACION_MONEDA)
            sub_renglon = (r.precio_unitario_base * r.cantidad).quantize(
                _CUANTIZACION_MONEDA
            )
            subtotal_lista += sub_lista
            subtotal_final += sub_renglon
            items_calculados.append(
                DatosItemVenta(
                    codigo_producto=r.codigo_producto,
                    nombre=r.nombre,
                    talle=r.talle,
                    cantidad=r.cantidad,
                    precio_lista=r.precio_lista,
                    precio_unitario=r.precio_unitario_base,
                    subtotal=sub_renglon,
                )
            )

        descuento_total = max(
            _CERO, (subtotal_lista - subtotal_final).quantize(_CUANTIZACION_MONEDA)
        )
        recargo_total = sum(
            (p.recargo for p in cambio_interno.pagos), _CERO
        ).quantize(_CUANTIZACION_MONEDA)
        total = (subtotal_final + recargo_total).quantize(_CUANTIZACION_MONEDA)

        saldo_a_favor = (
            cambio_interno.prenda_devuelta.saldo_a_favor.quantize(
                _CUANTIZACION_MONEDA
            )
            if cambio_interno.prenda_devuelta is not None
            else _CERO
        )
        diferencia_a_pagar = max(
            _CERO, (total - saldo_a_favor).quantize(_CUANTIZACION_MONEDA)
        )
        total_pagado = sum(
            (p.importe for p in cambio_interno.pagos), _CERO
        ).quantize(_CUANTIZACION_MONEDA)
        saldo_pendiente = max(
            _CERO, (diferencia_a_pagar - total_pagado).quantize(_CUANTIZACION_MONEDA)
        )

        return DatosCambioEnCurso(
            id=cambio_interno.id,
            jornada_id=cambio_interno.jornada_id,
            usuario_id=cambio_interno.usuario_id,
            venta_origen_id=cambio_interno.venta_origen_id,
            prenda_devuelta=cambio_interno.prenda_devuelta,
            es_anterior_al_sistema=cambio_interno.es_anterior_al_sistema,
            requiere_nota_credito=(cambio_interno.factura_origen is not None),
            nota_credito_emitida=(cambio_interno.nota_credito_arca is not None),
            items_nuevos=tuple(items_calculados),
            pagos=tuple(cambio_interno.pagos),
            tipo_comprobante=cambio_interno.tipo_comprobante,
            subtotal_lista=subtotal_lista,
            descuento_total=descuento_total,
            subtotal=subtotal_final,
            recargo_total=recargo_total,
            total=total,
            saldo_a_favor=saldo_a_favor,
            diferencia_a_pagar=diferencia_a_pagar,
            total_pagado=total_pagado,
            saldo_pendiente=saldo_pendiente,
            doc_tipo_comprador=cambio_interno.doc_tipo_comprador,
            doc_nro_comprador=cambio_interno.doc_nro_comprador,
        )

    def _persistir_cambio_confirmado(
        self,
        *,
        cambio_interno: _CambioEnCursoInterno,
        estado: DatosCambioEnCurso,
        jornada_id: UUID,
        actor_id: UUID,
        comprobante_nueva_venta_arca: ComprobanteEmitidoARCA | None,
    ) -> DatosCambio:
        """Persiste en una transaccion el marcado de prenda devuelta, la Nota de Credito B (si aplica) y la nueva venta del cambio."""
        assert cambio_interno.prenda_devuelta is not None
        prenda_devuelta = cambio_interno.prenda_devuelta

        def _operacion_guardar_cambio(sesion: Session) -> DatosCambio:
            ahora = _ahora_buenos_aires()
            nota_credito_dto: DatosComprobanteVenta | None = None

            # 1. Si hay venta origen, marcar la prenda devuelta como devuelto=True
            if (
                not cambio_interno.es_anterior_al_sistema
                and cambio_interno.venta_origen_id is not None
            ):
                venta_origen = self._cargar_entidad_venta_en_sesion(
                    sesion, cambio_interno.venta_origen_id
                )
                if venta_origen is None:
                    raise ErrorVentaNoEncontrada(
                        f"No se encontro la venta original '{cambio_interno.venta_origen_id}'."
                    )
                if venta_origen.estado == "anulada":
                    raise ErrorVentaYaAnulada(
                        f"La venta original '{cambio_interno.venta_origen_id}' se encuentra anulada."
                    )

                item_objetivo = next(
                    (
                        it
                        for it in venta_origen.items
                        if it.codigo_producto == prenda_devuelta.codigo_producto
                        and not it.devuelto
                        and it.cantidad > 0
                    ),
                    None,
                )
                if item_objetivo is None:
                    raise ErrorPrendaYaDevuelta(prenda_devuelta.codigo_producto)

                if item_objetivo.cantidad == 1:
                    item_objetivo.devuelto = True
                else:
                    # Si el renglon original tenia cantidad > 1, se desglosa 1 unidad devuelta
                    item_objetivo.cantidad -= 1
                    item_devuelto_unidad = ItemVenta(
                        venta_id=venta_origen.id,
                        codigo_producto=item_objetivo.codigo_producto,
                        cantidad=1,
                        precio_unitario=item_objetivo.precio_unitario,
                        devuelto=True,
                    )
                    sesion.add(item_devuelto_unidad)
                sesion.flush()

                # Si se emitio Nota de Credito B ante ARCA, persistirla vinculada a la venta origen y factura origen
                if (
                    cambio_interno.nota_credito_arca is not None
                    and cambio_interno.factura_origen is not None
                ):
                    nc_arca = cambio_interno.nota_credito_arca
                    cae_nc = (
                        nc_arca.cae.strip() if isinstance(nc_arca.cae, str) else ""
                    )
                    if not cae_nc:
                        raise ErrorEmisionNotaCreditoARCA(
                            causa="Nunca se puede registrar una Nota de Credito B sin su CAE."
                        )
                    importe_nc = (
                        prenda_devuelta.valor_venta_original
                        if prenda_devuelta.valor_venta_original is not None
                        else nc_arca.importe_total
                    ).quantize(_CUANTIZACION_MONEDA)
                    entidad_nc = Comprobante(
                        venta_id=venta_origen.id,
                        tipo_comprobante=TipoComprobanteFiscal.NOTA_CREDITO_B.value,
                        punto_venta=nc_arca.punto_venta,
                        numero_comprobante=nc_arca.numero_comprobante,
                        cae=cae_nc,
                        vencimiento_cae=nc_arca.vencimiento_cae,
                        importe_total=importe_nc,
                        comprobante_asociado_id=cambio_interno.factura_origen.id,
                        emitido_en=nc_arca.emitido_en,
                    )
                    sesion.add(entidad_nc)
                    sesion.flush()
                    nota_credito_dto = DatosComprobanteVenta(
                        id=entidad_nc.id,
                        venta_id=venta_origen.id,
                        tipo_comprobante=entidad_nc.tipo_comprobante,
                        punto_venta=entidad_nc.punto_venta,
                        numero_comprobante=entidad_nc.numero_comprobante,
                        cae=entidad_nc.cae,
                        vencimiento_cae=entidad_nc.vencimiento_cae,
                        importe_total=entidad_nc.importe_total.quantize(
                            _CUANTIZACION_MONEDA
                        ),
                        emitido_en=entidad_nc.emitido_en,
                        comprobante_asociado_id=entidad_nc.comprobante_asociado_id,
                    )

            # 2. Determinar datos del comprobante de la nueva venta del cambio
            if comprobante_nueva_venta_arca is not None:
                cae_nuevo = (
                    comprobante_nueva_venta_arca.cae.strip()
                    if isinstance(comprobante_nueva_venta_arca.cae, str)
                    else ""
                )
                if not cae_nuevo:
                    raise ErrorEmisionFacturaARCA(
                        venta_id=estado.id,
                        causa="Nunca se puede registrar un comprobante fiscal sin su CAE.",
                    )
                punto_venta_bd: int | None = comprobante_nueva_venta_arca.punto_venta
                numero_comprobante_bd = (
                    comprobante_nueva_venta_arca.numero_comprobante
                )
                cae_bd: str | None = cae_nuevo
                vencimiento_cae_bd: date | None = (
                    comprobante_nueva_venta_arca.vencimiento_cae
                )
                emitido_en_bd = comprobante_nueva_venta_arca.emitido_en
            else:
                consulta_max_numero = select(
                    func.coalesce(func.max(Comprobante.numero_comprobante), 0)
                ).where(
                    Comprobante.tipo_comprobante
                    == TipoComprobanteVenta.TICKET_NO_FISCAL.value
                )
                ultimo_numero = int(sesion.scalar(consulta_max_numero) or 0)
                punto_venta_bd = None
                numero_comprobante_bd = ultimo_numero + 1
                cae_bd = None
                vencimiento_cae_bd = None
                emitido_en_bd = ahora

            # 3. Persistir la nueva Venta correspondiente al cambio
            entidad_venta = Venta(
                id=estado.id,
                jornada_id=jornada_id,
                usuario_id=actor_id,
                fecha_hora=ahora,
                subtotal=estado.subtotal,
                recargo_total=estado.recargo_total,
                total=estado.total,
                estado="completada",
                es_cambio=True,
                venta_origen_id=cambio_interno.venta_origen_id,
                codigo_prenda_devuelta=prenda_devuelta.codigo_producto,
                saldo_a_favor_aplicado=estado.saldo_a_favor,
            )
            sesion.add(entidad_venta)
            sesion.flush()

            items_dto: list[DatosItemVenta] = []
            for item in estado.items_nuevos:
                entidad_item = ItemVenta(
                    venta_id=entidad_venta.id,
                    codigo_producto=item.codigo_producto,
                    cantidad=item.cantidad,
                    precio_unitario=item.precio_unitario,
                    devuelto=False,
                )
                sesion.add(entidad_item)
                sesion.flush()
                items_dto.append(
                    DatosItemVenta(
                        id=entidad_item.id,
                        codigo_producto=item.codigo_producto,
                        nombre=item.nombre,
                        talle=item.talle,
                        cantidad=item.cantidad,
                        precio_lista=item.precio_lista,
                        precio_unitario=item.precio_unitario,
                        subtotal=item.subtotal,
                        devuelto=False,
                    )
                )

            pagos_dto: list[DatosPagoVenta] = []
            for pago in estado.pagos:
                entidad_pago = Pago(
                    venta_id=entidad_venta.id,
                    medio_pago=pago.medio_pago.value,
                    cuotas=pago.cuotas,
                    promocion_id=pago.promocion_id,
                    recargo=pago.recargo,
                    importe=pago.importe,
                )
                sesion.add(entidad_pago)
                sesion.flush()
                pagos_dto.append(
                    DatosPagoVenta(
                        id=entidad_pago.id,
                        medio_pago=pago.medio_pago,
                        importe=pago.importe,
                        cuotas=pago.cuotas,
                        recargo=pago.recargo,
                        promocion_id=entidad_pago.promocion_id,
                    )
                )

            entidad_comprobante = Comprobante(
                venta_id=entidad_venta.id,
                tipo_comprobante=estado.tipo_comprobante.value,
                punto_venta=punto_venta_bd,
                numero_comprobante=numero_comprobante_bd,
                cae=cae_bd,
                vencimiento_cae=vencimiento_cae_bd,
                importe_total=estado.total,
                comprobante_asociado_id=None,
                emitido_en=emitido_en_bd,
            )
            sesion.add(entidad_comprobante)
            sesion.flush()

            comprobante_dto = DatosComprobanteVenta(
                id=entidad_comprobante.id,
                venta_id=entidad_venta.id,
                tipo_comprobante=estado.tipo_comprobante,
                punto_venta=entidad_comprobante.punto_venta,
                numero_comprobante=entidad_comprobante.numero_comprobante,
                cae=entidad_comprobante.cae,
                vencimiento_cae=entidad_comprobante.vencimiento_cae,
                importe_total=entidad_comprobante.importe_total.quantize(
                    _CUANTIZACION_MONEDA
                ),
                emitido_en=entidad_comprobante.emitido_en,
            )

            venta_nueva_dto = DatosVenta(
                id=entidad_venta.id,
                jornada_id=entidad_venta.jornada_id,
                usuario_id=entidad_venta.usuario_id,
                fecha_hora=entidad_venta.fecha_hora,
                subtotal_lista=estado.subtotal_lista,
                descuento_total=estado.descuento_total,
                subtotal=entidad_venta.subtotal.quantize(_CUANTIZACION_MONEDA),
                recargo_total=entidad_venta.recargo_total.quantize(
                    _CUANTIZACION_MONEDA
                ),
                total=entidad_venta.total.quantize(_CUANTIZACION_MONEDA),
                estado=entidad_venta.estado,
                items=tuple(items_dto),
                pagos=tuple(pagos_dto),
                comprobante=comprobante_dto,
                es_cambio=True,
                venta_origen_id=entidad_venta.venta_origen_id,
                codigo_prenda_devuelta=entidad_venta.codigo_prenda_devuelta,
                saldo_a_favor_aplicado=entidad_venta.saldo_a_favor_aplicado.quantize(
                    _CUANTIZACION_MONEDA
                ),
                nota_credito=nota_credito_dto,
            )

            return DatosCambio(
                venta_nueva=venta_nueva_dto,
                venta_origen_id=cambio_interno.venta_origen_id,
                prenda_devuelta=prenda_devuelta,
                saldo_a_favor_aplicado=estado.saldo_a_favor,
                diferencia_abonada=estado.diferencia_a_pagar,
                nota_credito=nota_credito_dto,
            )

        return self._persistencia.ejecutar_escritura(_operacion_guardar_cambio)

    @staticmethod
    def _cargar_entidad_venta_en_sesion(
        sesion: Session,
        venta_id: UUID,
    ) -> Venta | None:
        """Carga una entidad Venta con sus items, pagos y comprobantes dentro de la sesion."""
        consulta = (
            select(Venta)
            .options(
                joinedload(Venta.items),
                joinedload(Venta.pagos),
                joinedload(Venta.comprobantes),
            )
            .where(Venta.id == venta_id)
        )
        return sesion.scalars(consulta).unique().first()

    @staticmethod
    def _construir_datos_venta_desde_entidad(
        sesion: Session,
        entidad_venta: Venta,
    ) -> DatosVenta:
        """Reconstruye un DTO inmutable DatosVenta a partir de una entidad ORM Venta."""
        codigos = list({it.codigo_producto for it in entidad_venta.items})
        productos_por_codigo: dict[str, Producto] = {}
        if codigos:
            consulta_prods = select(Producto).where(Producto.codigo.in_(codigos))
            for prod in sesion.scalars(consulta_prods).all():
                productos_por_codigo[prod.codigo] = prod

        items_dto: list[DatosItemVenta] = []
        subtotal_lista = _CERO
        for it in entidad_venta.items:
            prod = productos_por_codigo.get(it.codigo_producto)
            nombre = prod.nombre if prod is not None else it.codigo_producto
            talle = prod.talle if prod is not None else ""
            precio_lista = (
                prod.precio_venta.quantize(_CUANTIZACION_MONEDA)
                if prod is not None
                else it.precio_unitario.quantize(_CUANTIZACION_MONEDA)
            )
            precio_unit = it.precio_unitario.quantize(_CUANTIZACION_MONEDA)
            sub_item = (precio_unit * it.cantidad).quantize(_CUANTIZACION_MONEDA)
            subtotal_lista += (precio_lista * it.cantidad).quantize(
                _CUANTIZACION_MONEDA
            )
            items_dto.append(
                DatosItemVenta(
                    id=it.id,
                    codigo_producto=it.codigo_producto,
                    nombre=nombre,
                    talle=talle,
                    cantidad=it.cantidad,
                    precio_lista=precio_lista,
                    precio_unitario=precio_unit,
                    subtotal=sub_item,
                    devuelto=it.devuelto,
                )
            )

        pagos_dto: list[DatosPagoVenta] = [
            DatosPagoVenta(
                id=p.id,
                medio_pago=MedioPago.desde_valor(p.medio_pago),
                importe=p.importe.quantize(_CUANTIZACION_MONEDA),
                cuotas=p.cuotas,
                recargo=p.recargo.quantize(_CUANTIZACION_MONEDA),
                promocion_id=p.promocion_id,
            )
            for p in entidad_venta.pagos
        ]

        comprobantes_ordenados = sorted(
            entidad_venta.comprobantes,
            key=lambda c: c.emitido_en,
        )
        comp_principal = next(
            (
                c
                for c in comprobantes_ordenados
                if c.tipo_comprobante
                in (
                    TipoComprobanteVenta.FACTURA_B.value,
                    TipoComprobanteVenta.TICKET_NO_FISCAL.value,
                )
            ),
            comprobantes_ordenados[0],
        )
        comp_principal_dto = DatosComprobanteVenta(
            id=comp_principal.id,
            venta_id=entidad_venta.id,
            tipo_comprobante=TipoComprobanteVenta.desde_valor(
                comp_principal.tipo_comprobante
            ),
            punto_venta=comp_principal.punto_venta,
            numero_comprobante=comp_principal.numero_comprobante,
            cae=comp_principal.cae,
            vencimiento_cae=comp_principal.vencimiento_cae,
            importe_total=comp_principal.importe_total.quantize(
                _CUANTIZACION_MONEDA
            ),
            emitido_en=comp_principal.emitido_en,
            comprobante_asociado_id=comp_principal.comprobante_asociado_id,
        )

        notas_credito = [
            c
            for c in comprobantes_ordenados
            if c.tipo_comprobante == TipoComprobanteFiscal.NOTA_CREDITO_B.value
        ]
        nc_dto: DatosComprobanteVenta | None = None
        if notas_credito:
            ultima_nc = notas_credito[-1]
            nc_dto = DatosComprobanteVenta(
                id=ultima_nc.id,
                venta_id=entidad_venta.id,
                tipo_comprobante=ultima_nc.tipo_comprobante,
                punto_venta=ultima_nc.punto_venta,
                numero_comprobante=ultima_nc.numero_comprobante,
                cae=ultima_nc.cae,
                vencimiento_cae=ultima_nc.vencimiento_cae,
                importe_total=ultima_nc.importe_total.quantize(
                    _CUANTIZACION_MONEDA
                ),
                emitido_en=ultima_nc.emitido_en,
                comprobante_asociado_id=ultima_nc.comprobante_asociado_id,
            )

        subtotal_venta = entidad_venta.subtotal.quantize(_CUANTIZACION_MONEDA)
        descuento_total = max(
            _CERO, (subtotal_lista - subtotal_venta).quantize(_CUANTIZACION_MONEDA)
        )

        return DatosVenta(
            id=entidad_venta.id,
            jornada_id=entidad_venta.jornada_id,
            usuario_id=entidad_venta.usuario_id,
            fecha_hora=entidad_venta.fecha_hora,
            subtotal_lista=subtotal_lista,
            descuento_total=descuento_total,
            subtotal=subtotal_venta,
            recargo_total=entidad_venta.recargo_total.quantize(
                _CUANTIZACION_MONEDA
            ),
            total=entidad_venta.total.quantize(_CUANTIZACION_MONEDA),
            estado=entidad_venta.estado,
            items=tuple(items_dto),
            pagos=tuple(pagos_dto),
            comprobante=comp_principal_dto,
            es_cambio=entidad_venta.es_cambio,
            venta_origen_id=entidad_venta.venta_origen_id,
            codigo_prenda_devuelta=entidad_venta.codigo_prenda_devuelta,
            saldo_a_favor_aplicado=entidad_venta.saldo_a_favor_aplicado.quantize(
                _CUANTIZACION_MONEDA
            ),
            anulada_en=entidad_venta.anulada_en,
            anulada_por_id=entidad_venta.anulada_por_id,
            jornada_anulacion_id=entidad_venta.jornada_anulacion_id,
            nota_credito=nc_dto,
        )

    # =========================================================================
    # CU 6.11 — Gestionar promociones
    # =========================================================================

    def listar_promociones(
        self,
        *,
        actor_id: UUID,
        solo_vigentes: bool = False,
    ) -> list[DatosPromocion]:
        """Lista las promociones registradas o solo las vigentes para ventas en cuotas (CU 6.11 paso 1 y CU 6.1 paso 5b)."""
        if solo_vigentes:
            self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        else:
            self._gestion_usuarios.exigir_permiso(
                actor_id, Permiso.GESTIONAR_PROMOCIONES
            )

        hoy = _hoy_buenos_aires()
        with self._persistencia.sesion_lectura() as sesion:
            consulta = select(Promocion).order_by(
                Promocion.cuotas.asc(),
                Promocion.nombre.asc(),
                Promocion.creado_en.desc(),
            )
            entidades = sesion.scalars(consulta).all()
            promociones = [_a_datos_promocion(e, hoy=hoy) for e in entidades]

        if solo_vigentes:
            return [p for p in promociones if p.vigente]
        return promociones

    def obtener_promocion(
        self,
        promocion_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosPromocion:
        """Obtiene una promocion por su identificador."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.REALIZAR_VENTA)
        if not isinstance(promocion_id, UUID):
            raise ErrorPromocionInvalida(
                "El campo 'promocion_id' debe ser un UUID valido."
            )

        with self._persistencia.sesion_lectura() as sesion:
            entidad = sesion.get(Promocion, promocion_id)
            if entidad is None:
                raise ErrorPromocionNoEncontrada(
                    f"No existe una promocion registrada con id '{promocion_id}'."
                )
            return _a_datos_promocion(entidad)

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
        """Crea y activa una nueva promocion en cuotas (CU 6.11 pasos 2 a 4 y Extensiones 3a y 3b)."""
        self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.GESTIONAR_PROMOCIONES
        )
        hoy = _hoy_buenos_aires()
        nombre_limpio = _normalizar_nombre_promocion(nombre)
        medio_valido = _validar_medio_pago_promocion(medio_pago)
        cuotas_validas = _validar_cuotas_promocion(cuotas)
        recargo_valido = _validar_porcentaje_recargo_promocion(porcentaje_recargo)
        fecha_valida = _validar_fecha_limite_promocion(fecha_limite, hoy=hoy)

        def _operacion_crear(sesion: Session) -> DatosPromocion:
            self._verificar_sin_promocion_activa_duplicada(
                sesion,
                nombre_limpio=nombre_limpio,
                cuotas=cuotas_validas,
                hoy=hoy,
            )
            entidad = Promocion(
                nombre=nombre_limpio,
                medio_pago=medio_valido.value,
                cuotas=cuotas_validas,
                porcentaje_recargo=recargo_valido,
                fecha_limite=fecha_valida,
                activa=True,
                creado_en=_ahora_buenos_aires(),
            )
            sesion.add(entidad)
            sesion.flush()
            return _a_datos_promocion(entidad, hoy=hoy)

        datos = self._persistencia.ejecutar_escritura(_operacion_crear)
        logger.info(
            "Promocion creada (id=%s, nombre='%s', cuotas=%d, recargo=%s%%, fecha_limite=%s) por actor_id=%s.",
            datos.id,
            datos.nombre,
            datos.cuotas,
            datos.porcentaje_recargo,
            datos.fecha_limite,
            actor_id,
        )
        return datos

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
        """Modifica los datos de una promocion existente sin alterar ventas historicas (CU 6.11 paso 2 y Extensiones 3a y 3b)."""
        self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.GESTIONAR_PROMOCIONES
        )
        if not isinstance(promocion_id, UUID):
            raise ErrorPromocionInvalida(
                "El campo 'promocion_id' debe ser un UUID valido."
            )
        if limpiar_fecha_limite and fecha_limite is not None:
            raise ErrorPromocionInvalida(
                "No se puede indicar simultaneamente 'fecha_limite' y 'limpiar_fecha_limite=True'."
            )

        hoy = _hoy_buenos_aires()
        nombre_nuevo = (
            _normalizar_nombre_promocion(nombre) if nombre is not None else None
        )
        cuotas_nuevas = (
            _validar_cuotas_promocion(cuotas) if cuotas is not None else None
        )
        recargo_nuevo = (
            _validar_porcentaje_recargo_promocion(porcentaje_recargo)
            if porcentaje_recargo is not None
            else None
        )
        fecha_nueva = (
            _validar_fecha_limite_promocion(fecha_limite, hoy=hoy)
            if fecha_limite is not None
            else None
        )

        def _operacion_modificar(sesion: Session) -> DatosPromocion:
            entidad = sesion.get(Promocion, promocion_id)
            if entidad is None:
                raise ErrorPromocionNoEncontrada(
                    f"No existe una promocion registrada con id '{promocion_id}'."
                )

            nombre_final = (
                nombre_nuevo if nombre_nuevo is not None else entidad.nombre
            )
            cuotas_final = (
                cuotas_nuevas if cuotas_nuevas is not None else entidad.cuotas
            )
            recargo_final = (
                recargo_nuevo
                if recargo_nuevo is not None
                else entidad.porcentaje_recargo
            )
            if limpiar_fecha_limite:
                fecha_final: date | None = None
            elif fecha_nueva is not None:
                fecha_final = fecha_nueva
            else:
                fecha_final = entidad.fecha_limite

            # Si la promocion esta activa y conserva una fecha limite que ya vencio, exigir actualizarla si se modifica
            if (
                entidad.activa
                and fecha_final is not None
                and fecha_final < hoy
            ):
                raise ErrorPromocionInvalida(
                    f"La fecha limite ({fecha_final.isoformat()}) ya paso respecto de la fecha actual ({hoy.isoformat()})."
                )

            if entidad.activa:
                self._verificar_sin_promocion_activa_duplicada(
                    sesion,
                    nombre_limpio=nombre_final,
                    cuotas=cuotas_final,
                    hoy=hoy,
                    excluir_id=entidad.id,
                )

            entidad.nombre = nombre_final
            entidad.cuotas = cuotas_final
            entidad.porcentaje_recargo = recargo_final
            entidad.fecha_limite = fecha_final
            sesion.flush()
            return _a_datos_promocion(entidad, hoy=hoy)

        datos = self._persistencia.ejecutar_escritura(_operacion_modificar)
        logger.info(
            "Promocion modificada (id=%s, nombre='%s', cuotas=%d, recargo=%s%%, fecha_limite=%s, activa=%s) por actor_id=%s.",
            datos.id,
            datos.nombre,
            datos.cuotas,
            datos.porcentaje_recargo,
            datos.fecha_limite,
            datos.activa,
            actor_id,
        )
        return datos

    def desactivar_promocion(
        self,
        promocion_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosPromocion:
        """Desactiva manualmente una promocion para que deje de ofrecerse en nuevas ventas (CU 6.11 pasos 2 y 4)."""
        self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.GESTIONAR_PROMOCIONES
        )
        if not isinstance(promocion_id, UUID):
            raise ErrorPromocionInvalida(
                "El campo 'promocion_id' debe ser un UUID valido."
            )

        hoy = _hoy_buenos_aires()

        def _operacion_desactivar(sesion: Session) -> DatosPromocion:
            entidad = sesion.get(Promocion, promocion_id)
            if entidad is None:
                raise ErrorPromocionNoEncontrada(
                    f"No existe una promocion registrada con id '{promocion_id}'."
                )
            entidad.activa = False
            sesion.flush()
            return _a_datos_promocion(entidad, hoy=hoy)

        datos = self._persistencia.ejecutar_escritura(_operacion_desactivar)
        logger.info(
            "Promocion desactivada (id=%s, nombre='%s', cuotas=%d) por actor_id=%s.",
            datos.id,
            datos.nombre,
            datos.cuotas,
            actor_id,
        )
        return datos

    def reactivar_promocion(
        self,
        promocion_id: UUID,
        *,
        actor_id: UUID,
    ) -> DatosPromocion:
        """Reactiva una promocion desactivada verificando que no este vencida ni duplique otra vigente (CU 6.11)."""
        self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.GESTIONAR_PROMOCIONES
        )
        if not isinstance(promocion_id, UUID):
            raise ErrorPromocionInvalida(
                "El campo 'promocion_id' debe ser un UUID valido."
            )

        hoy = _hoy_buenos_aires()

        def _operacion_reactivar(sesion: Session) -> DatosPromocion:
            entidad = sesion.get(Promocion, promocion_id)
            if entidad is None:
                raise ErrorPromocionNoEncontrada(
                    f"No existe una promocion registrada con id '{promocion_id}'."
                )
            if entidad.fecha_limite is not None and entidad.fecha_limite < hoy:
                raise ErrorPromocionInvalida(
                    f"No se puede reactivar la promocion '{entidad.nombre}' porque su fecha limite ({entidad.fecha_limite.isoformat()}) ya paso."
                )
            self._verificar_sin_promocion_activa_duplicada(
                sesion,
                nombre_limpio=entidad.nombre,
                cuotas=entidad.cuotas,
                hoy=hoy,
                excluir_id=entidad.id,
            )
            entidad.activa = True
            sesion.flush()
            return _a_datos_promocion(entidad, hoy=hoy)

        datos = self._persistencia.ejecutar_escritura(_operacion_reactivar)
        logger.info(
            "Promocion reactivada (id=%s, nombre='%s', cuotas=%d) por actor_id=%s.",
            datos.id,
            datos.nombre,
            datos.cuotas,
            actor_id,
        )
        return datos

    @staticmethod
    def _verificar_sin_promocion_activa_duplicada(
        sesion: Session,
        *,
        nombre_limpio: str,
        cuotas: int,
        hoy: date,
        excluir_id: UUID | None = None,
    ) -> None:
        """Rechaza si ya existe otra promocion vigente con el mismo nombre y cantidad de cuotas (CU 6.11 Extension 3b)."""
        consulta = select(Promocion).where(
            Promocion.activa.is_(True),
            Promocion.cuotas == cuotas,
            func.lower(Promocion.nombre) == nombre_limpio.lower(),
        )
        if excluir_id is not None:
            consulta = consulta.where(Promocion.id != excluir_id)

        candidatas = sesion.scalars(consulta).all()
        for existente in candidatas:
            if _es_promocion_vigente(existente, hoy=hoy):
                raise ErrorPromocionDuplicada(
                    f"Ya existe una promocion activa y vigente con el nombre '{existente.nombre}' para {cuotas} cuotas."
                )

