"""Clase base compartida para ServicioVentas y sus mixins internos."""

from collections.abc import Callable, Sequence
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import logging
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from acceso_datos import (
    Comprobante,
    Persistencia,
    Producto,
    Promocion,
    Stock,
    Venta,
)
from configuracion import Configuracion
from integracion_arca import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    ComprobanteAsociadoARCA,
    ComprobanteEmitidoARCA,
    EmisionComprobantes,
    ErrorDatosComprobanteARCA,
    ErrorIntegracionARCA,
    TipoComprobanteFiscal,
)
from logica.caja import ErrorDatosCajaInvalidos, GestionCaja, MedioPago
from logica.catalogo import GestionCatalogo
from logica.stock import GestionStock
from logica.usuarios import GestionUsuarios, Permiso
from logica.ventas._estado import (
    CERO,
    CIEN,
    CUANTIZACION_MONEDA,
    DobleEmisionComprobantes,
    _CambioEnCursoInterno,
    _VentaEnCursoInterna,
    ahora_buenos_aires,
    hoy_buenos_aires,
)
from logica.ventas._validaciones import (
    a_datos_promocion,
    normalizar_decimal_no_negativo,
    normalizar_importe_pago,
    validar_cantidad_positiva,
)
from logica.ventas.errores import (
    ErrorDatosVentaInvalidos,
    ErrorEmisionFacturaARCA,
    ErrorEmisionNotaCreditoARCA,
    ErrorPagoInvalidoVenta,
    ErrorPromocionNoEncontrada,
    ErrorPromocionNoVigente,
    ErrorVentaNoEncontrada,
)
from logica.ventas.impresion import DobleImpresion
from logica.ventas.modelos import (
    MEDIOS_PAGO_VENTA_MVP,
    DatosComprobanteVenta,
    DatosItemVenta,
    DatosPagoVenta,
    DatosPromocion,
    DatosVenta,
    TipoComprobanteVenta,
)
from logica.ventas.protocolo import Impresion

logger = logging.getLogger("indumentaria.logica.ventas")


class _BaseServicioVentas:
    """Estado compartido, consultas de ventas, emision fiscal e impresion para ServicioVentas."""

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

        self._emision_comprobantes = crear_emision_comprobantes_desde_configuracion(
            configuracion
        )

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
        ingresos_brutos: str = "",
        inicio_actividades: str = "",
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
            ingresos_brutos=ingresos_brutos,
            inicio_actividades=inicio_actividades,
        )
        return generar_vista_previa_ticket(datos_comercio)

    def _probar_dispositivo_escpos(
        self,
        fabrica_dispositivo: Callable[[], object],
        *,
        mensaje_exito: str,
        prefijo_error: str,
    ) -> tuple[bool, str]:
        """Ejecuta una prueba de apertura y cierre de conexion contra un transporte ESC/POS."""
        from logica.ventas.impresion import ErrorImpresionComprobante

        dispositivo = None
        try:
            dispositivo = fabrica_dispositivo()
            abrir = getattr(dispositivo, "open", None)
            if callable(abrir):
                abrir()
            return True, mensaje_exito
        except ErrorImpresionComprobante as exc:
            return False, str(exc)
        except Exception as exc:
            return False, f"{prefijo_error}: {exc}"
        finally:
            cerrar = getattr(dispositivo, "close", None)
            if callable(cerrar):
                try:
                    cerrar()
                except Exception:
                    logger.debug(
                        "Error menor al cerrar el dispositivo durante la prueba de conexion.",
                        exc_info=True,
                    )

    def listar_impresoras_windows(self) -> list[str]:
        """Devuelve los nombres de las impresoras instaladas en el sistema Windows."""
        from logica.ventas.impresion import listar_impresoras_windows

        return listar_impresoras_windows()

    def probar_impresora_windows(
        self,
        *,
        nombre_impresora: str | None = None,
    ) -> tuple[bool, str]:
        """Prueba la apertura de una impresora instalada en Windows (Spooler RAW)."""
        from logica.ventas.impresion import crear_dispositivo_windows_escpos

        etiqueta = (nombre_impresora or "").strip() or "impresora predeterminada"
        return self._probar_dispositivo_escpos(
            lambda: crear_dispositivo_windows_escpos(
                nombre_impresora=nombre_impresora
            ),
            mensaje_exito=(
                f"Impresora de Windows '{etiqueta}' disponible para impresión RAW."
            ),
            prefijo_error="Fallo al abrir la impresora de Windows",
        )

    def probar_impresora_usb(
        self,
        *,
        id_vendor: int,
        id_product: int,
        in_ep: int = 0x82,
        out_ep: int = 0x01,
    ) -> tuple[bool, str]:
        """Prueba la conexion fisica USB con la ticketera termica."""
        from logica.ventas.impresion import crear_dispositivo_usb_escpos

        return self._probar_dispositivo_escpos(
            lambda: crear_dispositivo_usb_escpos(
                id_vendor=id_vendor,
                id_product=id_product,
                in_ep=in_ep,
                out_ep=out_ep,
            ),
            mensaje_exito=(
                f"Impresora térmica USB conectada correctamente "
                f"(Vendor: 0x{id_vendor:04x}, Product: 0x{id_product:04x})."
            ),
            prefijo_error="Fallo al conectar con la impresora USB",
        )

    def probar_impresora_red(
        self,
        *,
        host: str,
        port: int = 9100,
        timeout: float = 5.0,
    ) -> tuple[bool, str]:
        """Prueba la conexion TCP/IP con una ticketera termica de red."""
        from logica.ventas.impresion import crear_dispositivo_red_escpos

        host_limpio = host.strip()
        return self._probar_dispositivo_escpos(
            lambda: crear_dispositivo_red_escpos(
                host=host_limpio,
                port=port,
                timeout=timeout,
            ),
            mensaje_exito=(
                f"Impresora térmica de red conectada correctamente "
                f"({host_limpio}:{port})."
            ),
            prefijo_error="Fallo al conectar con la impresora de red",
        )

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
        """Imprime el ticket de prueba (vista previa) en la impresora indicada."""
        from configuracion import ModoImpresion
        from logica.ventas.impresion import (
            DatosComercioImpresion,
            DispositivoEscpos,
            ErrorImpresionComprobante,
            _enriquecer_detalle_error_usb,
            crear_dispositivo_red_escpos,
            crear_dispositivo_usb_escpos,
            crear_dispositivo_windows_escpos,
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
            ingresos_brutos=ingresos_brutos,
            inicio_actividades=inicio_actividades,
        )
        texto_prueba = generar_vista_previa_ticket(datos_comercio)

        modo_norm = modo.strip().lower()
        dispositivo: DispositivoEscpos | None = None
        try:
            if modo_norm == ModoImpresion.WINDOWS.value:
                dispositivo = crear_dispositivo_windows_escpos(
                    nombre_impresora=windows_nombre
                )
                destino_lbl = (windows_nombre or "").strip() or "impresora predeterminada"
            elif modo_norm == ModoImpresion.USB.value:
                dispositivo = crear_dispositivo_usb_escpos(
                    id_vendor=id_vendor,
                    id_product=id_product,
                    in_ep=in_ep,
                    out_ep=out_ep,
                )
                destino_lbl = (
                    f"USB 0x{(id_vendor or 0):04x}:0x{(id_product or 0):04x}"
                )
            elif modo_norm == ModoImpresion.RED.value:
                dispositivo = crear_dispositivo_red_escpos(
                    host=red_host,
                    port=red_puerto,
                    timeout=red_timeout,
                )
                destino_lbl = f"Red {(red_host or '').strip()}:{red_puerto}"
            else:
                return (
                    False,
                    "Seleccione modo Windows, USB o Red para imprimir un ticket de prueba.",
                )

            dispositivo.text(texto_prueba)
            dispositivo.cut()
            return (
                True,
                f"Ticket de prueba enviado correctamente a la impresora ({destino_lbl}).",
            )
        except ErrorImpresionComprobante as exc:
            return False, str(exc)
        except Exception as exc:
            detalle = _enriquecer_detalle_error_usb(str(exc))
            return False, f"Fallo al imprimir el ticket de prueba: {detalle}"
        finally:
            cerrar = getattr(dispositivo, "close", None)
            if callable(cerrar):
                try:
                    cerrar()
                except Exception:
                    logger.debug(
                        "Error menor al cerrar la impresora tras ticket de prueba.",
                        exc_info=True,
                    )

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
            hoy = hoy_buenos_aires()
            datos = a_datos_promocion(entidad, hoy=hoy)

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

        monto_base = normalizar_importe_pago(importe)

        if medio == MedioPago.CREDITO_CUOTAS:
            if promocion_id is None:
                raise ErrorPagoInvalidoVenta(
                    "El pago con credito en cuotas requiere seleccionar una promocion vigente."
                )
            promo = self._obtener_promocion_vigente_para_pago(promocion_id)
            recargo = (monto_base * promo.porcentaje_recargo / CIEN).quantize(
                CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP
            )
            importe_total = (monto_base + recargo).quantize(CUANTIZACION_MONEDA)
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
            recargo=CERO,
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
            importe_elem = normalizar_importe_pago(elemento.importe)
            recargo_elem = normalizar_decimal_no_negativo(
                elemento.recargo, "recargo"
            )
            if recargo_elem == CERO and promo.porcentaje_recargo > CERO:
                return self._crear_pago_validado(
                    elemento.medio_pago,
                    importe_elem,
                    promocion_id=elemento.promocion_id,
                )
            monto_base = (importe_elem - recargo_elem).quantize(
                CUANTIZACION_MONEDA
            )
            if monto_base <= CERO:
                raise ErrorPagoInvalidoVenta(
                    "El monto base cubierto por el pago en cuotas debe ser mayor a cero."
                )
            recargo_esperado = (
                monto_base * promo.porcentaje_recargo / CIEN
            ).quantize(CUANTIZACION_MONEDA, rounding=ROUND_HALF_UP)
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
                    CUANTIZACION_MONEDA
                ),
                cuotas=promo.cuotas,
                recargo=recargo_esperado,
                promocion_id=promo.id,
            )

        if (
            elemento.promocion_id is not None
            or elemento.cuotas != 1
            or elemento.recargo != CERO
        ):
            raise ErrorPagoInvalidoVenta(
                "Las ventas en cuotas con recargo requieren el medio de pago 'credito_cuotas' y una promocion vigente."
            )
        return self._crear_pago_validado(elemento.medio_pago, elemento.importe)

    @staticmethod
    def _resolver_datos_comprobante_para_bd(
        sesion: Session,
        *,
        referencia_id: UUID,
        ahora: datetime,
        comprobante_arca: ComprobanteEmitidoARCA | None,
    ) -> tuple[int | None, int, str | None, date | None, datetime]:
        """Resuelve punto de venta, numero, CAE y fechas para persistir un comprobante fiscal o ticket no fiscal."""
        if comprobante_arca is not None:
            cae_limpio = (
                comprobante_arca.cae.strip()
                if isinstance(comprobante_arca.cae, str)
                else ""
            )
            if not cae_limpio:
                raise ErrorEmisionFacturaARCA(
                    venta_id=referencia_id,
                    causa="Nunca se puede registrar un comprobante fiscal sin su CAE.",
                )
            return (
                comprobante_arca.punto_venta,
                comprobante_arca.numero_comprobante,
                cae_limpio,
                comprobante_arca.vencimiento_cae,
                comprobante_arca.emitido_en,
            )

        consulta_max_numero = select(
            func.coalesce(func.max(Comprobante.numero_comprobante), 0)
        ).where(
            Comprobante.tipo_comprobante
            == TipoComprobanteVenta.TICKET_NO_FISCAL.value
        )
        ultimo_numero = int(sesion.scalar(consulta_max_numero) or 0)
        return None, ultimo_numero + 1, None, None, ahora

    def _revertir_descuento_stock_en_emergencia(
        self,
        pares_descuento: Sequence[tuple[str, int]],
    ) -> None:
        """Restaura el stock descontado si ocurriera un fallo inesperado al persistir o emitir la venta."""
        def _operacion_restaurar(sesion: Session) -> None:
            ahora = ahora_buenos_aires()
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
            ahora = ahora_buenos_aires()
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

    def _imprimir_comprobante_seguro(
        self,
        comprobante: DatosComprobanteVenta,
        venta: DatosVenta,
    ) -> str | None:
        """Invoca la interfaz Impresion registrando en log cualquier error fisico sin revertir la operacion ya confirmada.

        Devuelve ``None`` si la impresion fue exitosa o un mensaje de advertencia legible si fallo.
        """
        try:
            self._impresion.imprimir_comprobante(comprobante, venta)
            return None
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
            return (
                f"No se pudo imprimir el comprobante #{comprobante.numero_comprobante}: {exc}. "
                "Use 'Reimprimir comprobante' cuando la impresora esté disponible."
            )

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
        numero_valido = validar_cantidad_positiva(
            numero_comprobante, "numero_comprobante"
        )
        tipo_filtro: str | None = None
        if tipo_comprobante is not None:
            tipo_filtro = self._validar_tipo_comprobante_habilitado(
                tipo_comprobante
            ).value
        if punto_venta is not None:
            validar_cantidad_positiva(punto_venta, "punto_venta")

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
            for producto_entidad in sesion.scalars(consulta_prods).all():
                productos_por_codigo[producto_entidad.codigo] = producto_entidad

        items_dto: list[DatosItemVenta] = []
        subtotal_lista = CERO
        for it in entidad_venta.items:
            prod = productos_por_codigo.get(it.codigo_producto)
            nombre = prod.nombre if prod is not None else it.codigo_producto
            talle = prod.talle if prod is not None else ""
            precio_lista = (
                prod.precio_venta.quantize(CUANTIZACION_MONEDA)
                if prod is not None
                else it.precio_unitario.quantize(CUANTIZACION_MONEDA)
            )
            precio_unit = it.precio_unitario.quantize(CUANTIZACION_MONEDA)
            sub_item = (precio_unit * it.cantidad).quantize(CUANTIZACION_MONEDA)
            subtotal_lista += (precio_lista * it.cantidad).quantize(
                CUANTIZACION_MONEDA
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
                importe=p.importe.quantize(CUANTIZACION_MONEDA),
                cuotas=p.cuotas,
                recargo=p.recargo.quantize(CUANTIZACION_MONEDA),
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
                CUANTIZACION_MONEDA
            ),
            emitido_en=comp_principal.emitido_en,
            comprobante_asociado_id=comp_principal.comprobante_asociado_id,
            doc_tipo_receptor=comp_principal.doc_tipo_receptor,
            doc_nro_receptor=comp_principal.doc_nro_receptor,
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
                    CUANTIZACION_MONEDA
                ),
                emitido_en=ultima_nc.emitido_en,
                comprobante_asociado_id=ultima_nc.comprobante_asociado_id,
                doc_tipo_receptor=ultima_nc.doc_tipo_receptor,
                doc_nro_receptor=ultima_nc.doc_nro_receptor,
            )

        subtotal_venta = entidad_venta.subtotal.quantize(CUANTIZACION_MONEDA)
        descuento_total = max(
            CERO, (subtotal_lista - subtotal_venta).quantize(CUANTIZACION_MONEDA)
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
                CUANTIZACION_MONEDA
            ),
            total=entidad_venta.total.quantize(CUANTIZACION_MONEDA),
            estado=entidad_venta.estado,
            items=tuple(items_dto),
            pagos=tuple(pagos_dto),
            comprobante=comp_principal_dto,
            es_cambio=entidad_venta.es_cambio,
            venta_origen_id=entidad_venta.venta_origen_id,
            codigo_prenda_devuelta=entidad_venta.codigo_prenda_devuelta,
            saldo_a_favor_aplicado=entidad_venta.saldo_a_favor_aplicado.quantize(
                CUANTIZACION_MONEDA
            ),
            anulada_en=entidad_venta.anulada_en,
            anulada_por_id=entidad_venta.anulada_por_id,
            jornada_anulacion_id=entidad_venta.jornada_anulacion_id,
            nota_credito=nc_dto,
        )
