"""Mixin de anulacion de ventas y reimpresion de comprobantes (CU 6.10) para ServicioVentas."""

import logging
from uuid import UUID

from sqlalchemy.orm import Session

from acceso_datos import Comprobante
from integracion_arca import (
    DOC_TIPO_CONSUMIDOR_FINAL,
    ComprobanteEmitidoARCA,
    TipoComprobanteFiscal,
)
from logica.usuarios import Permiso
from logica.ventas._base import _BaseServicioVentas
from logica.ventas._estado import (
    CERO,
    CUANTIZACION_MONEDA,
    ahora_buenos_aires,
)
from logica.ventas.errores import (
    ErrorDatosVentaInvalidos,
    ErrorEmisionNotaCreditoARCA,
    ErrorImpresionComprobante,
    ErrorVentaNoEncontrada,
    ErrorVentaYaAnulada,
)
from logica.ventas.modelos import (
    DatosAnulacionVenta,
    DatosComprobanteVenta,
    DatosVenta,
    TipoComprobanteVenta,
)

logger = logging.getLogger("indumentaria.logica.ventas")


class _AnulacionesMixin(_BaseServicioVentas):
    """Operaciones de anulacion de ventas (CU 6.10) y reimpresion de comprobantes."""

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
                    c.importe_total.quantize(CUANTIZACION_MONEDA)
                    for c in entidad_venta.comprobantes
                    if c.tipo_comprobante == TipoComprobanteFiscal.NOTA_CREDITO_B.value
                ),
                CERO,
            ).quantize(CUANTIZACION_MONEDA)

        items_a_reponer: list[tuple[str, int]] = [
            (item.codigo_producto, item.cantidad)
            for item in datos_venta_previa.items
            if not item.devuelto and item.cantidad > 0
        ]

        comprobante_nc_arca: ComprobanteEmitidoARCA | None = None
        importe_nc = CERO
        if (
            datos_venta_previa.comprobante.tipo_comprobante
            == TipoComprobanteVenta.FACTURA_B
        ):
            importe_nc = (
                datos_venta_previa.comprobante.importe_total - total_nc_previas
            ).quantize(CUANTIZACION_MONEDA)
            if importe_nc > CERO:
                comprobante_nc_arca = self.emitir_nota_credito_fiscal(
                    importe_total=importe_nc,
                    factura_asociada=datos_venta_previa.comprobante,
                    actor_id=actor_id,
                    doc_tipo=doc_tipo,
                    doc_nro=doc_nro,
                )

        if items_a_reponer:
            self._gestion_stock.reponer_stock(items_a_reponer, actor_id=actor_id)

        def _operacion_anular(
            sesion: Session,
        ) -> tuple[DatosVenta, DatosComprobanteVenta | None]:
            entidad = self._cargar_entidad_venta_en_sesion(sesion, venta_id)
            if entidad is None:
                raise ErrorVentaNoEncontrada(
                    f"No existe una venta registrada con id '{venta_id}'."
                )
            if entidad.estado == "anulada":
                raise ErrorVentaYaAnulada(
                    f"La venta con id '{venta_id}' ya se encuentra anulada."
                )

            ahora = ahora_buenos_aires()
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
                    doc_tipo_receptor=comprobante_nc_arca.doc_tipo,
                    doc_nro_receptor=comprobante_nc_arca.doc_nro,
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
                        CUANTIZACION_MONEDA
                    ),
                    emitido_en=entidad_nc.emitido_en,
                    comprobante_asociado_id=entidad_nc.comprobante_asociado_id,
                    doc_tipo_receptor=entidad_nc.doc_tipo_receptor,
                    doc_nro_receptor=entidad_nc.doc_nro_receptor,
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

        advertencia_imp: str | None = None
        if nota_credito_dto is not None:
            advertencia_imp = self._imprimir_comprobante_seguro(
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
            advertencia_impresion=advertencia_imp,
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
