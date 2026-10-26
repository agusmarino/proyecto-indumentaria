"""Implementacion del servicio de Informes: Consultar informes de ventas por jornada, semana y mes (CU 6.12)."""

import calendar
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import logging
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from acceso_datos import Comprobante, JornadaCaja, Persistencia, Venta
from configuracion import ZONA_HORARIA
from logica.informes.errores import (
    ErrorDatosInformeInvalidos,
    ErrorJornadaInformeNoEncontrada,
)
from logica.informes.modelos import (
    DatosPagoMovimiento,
    InformeVentas,
    MedioPagoInforme,
    MovimientoInforme,
    TipoMovimientoInforme,
    TipoPeriodoInforme,
    TotalMedioPagoInforme,
)
from logica.usuarios import GestionUsuarios, Permiso

logger = logging.getLogger("indumentaria.logica.informes")

_CUANTIZACION_MONEDA = Decimal("0.01")
_CERO = Decimal("0.00")

_MEDIOS_PAGO_BASE: tuple[MedioPagoInforme, ...] = (
    MedioPagoInforme.EFECTIVO,
    MedioPagoInforme.DEBITO,
    MedioPagoInforme.CREDITO_1_PAGO,
    MedioPagoInforme.QR,
    MedioPagoInforme.TRANSFERENCIA,
)

_ORDEN_MEDIOS_PAGO: dict[MedioPagoInforme, int] = {
    medio: indice for indice, medio in enumerate(MedioPagoInforme)
}

_ORDEN_TIPO_MOVIMIENTO: dict[TipoMovimientoInforme, int] = {
    TipoMovimientoInforme.VENTA: 1,
    TipoMovimientoInforme.NOTA_CREDITO: 2,
    TipoMovimientoInforme.CAMBIO: 3,
    TipoMovimientoInforme.ANULACION: 4,
}


def _asegurar_zona_buenos_aires(instante: datetime) -> datetime:
    """Normaliza un datetime a la zona horaria de Buenos Aires."""
    if instante.tzinfo is None:
        return instante.replace(tzinfo=ZONA_HORARIA)
    return instante.astimezone(ZONA_HORARIA)


def _validar_uuid(valor: UUID, nombre_campo: str) -> UUID:
    """Valida que el identificador sea una instancia de UUID."""
    if not isinstance(valor, UUID):
        raise ErrorDatosInformeInvalidos(
            f"El campo '{nombre_campo}' debe ser un UUID valido."
        )
    return valor


def _validar_fecha(valor: date, nombre_campo: str) -> date:
    """Valida que el valor sea una instancia de ``datetime.date`` (y no ``datetime``)."""
    if isinstance(valor, datetime) or not isinstance(valor, date):
        raise ErrorDatosInformeInvalidos(
            f"El campo '{nombre_campo}' debe ser una fecha valida (datetime.date)."
        )
    return valor


def _validar_anio_y_mes(anio: int, mes: int) -> tuple[int, int]:
    """Valida que el anio y el mes calendario sean enteros validos."""
    if isinstance(anio, bool) or not isinstance(anio, int):
        raise ErrorDatosInformeInvalidos(
            "El campo 'anio' debe ser un numero entero."
        )
    if anio < 1900 or anio > 9999:
        raise ErrorDatosInformeInvalidos(
            "El campo 'anio' debe estar comprendido entre 1900 y 9999."
        )
    if isinstance(mes, bool) or not isinstance(mes, int):
        raise ErrorDatosInformeInvalidos(
            "El campo 'mes' debe ser un numero entero."
        )
    if mes < 1 or mes > 12:
        raise ErrorDatosInformeInvalidos(
            "El campo 'mes' debe estar comprendido entre 1 y 12."
        )
    return anio, mes


def _normalizar_filtros_opcionales(
    medio_pago: MedioPagoInforme | str | None,
    tipo_movimiento: TipoMovimientoInforme | str | None,
) -> tuple[MedioPagoInforme | None, TipoMovimientoInforme | None]:
    """Valida y normaliza los filtros opcionales de medio de pago y tipo de movimiento."""
    medio_norm = (
        MedioPagoInforme.desde_valor(medio_pago)
        if medio_pago is not None
        else None
    )
    tipo_norm = (
        TipoMovimientoInforme.desde_valor(tipo_movimiento)
        if tipo_movimiento is not None
        else None
    )
    return medio_norm, tipo_norm


class ServicioInformes:
    """Implementacion de la interfaz ``ConsultaInformes`` (CU 6.12 Consultar informes de ventas)."""

    def __init__(
        self,
        persistencia: Persistencia,
        gestion_usuarios: GestionUsuarios,
    ) -> None:
        self._persistencia = persistencia
        self._gestion_usuarios = gestion_usuarios

    def consultar_informe_jornada(
        self,
        jornada_id: UUID,
        *,
        actor_id: UUID,
        medio_pago: MedioPagoInforme | str | None = None,
        tipo_movimiento: TipoMovimientoInforme | str | None = None,
    ) -> InformeVentas:
        """Genera el informe de ventas para una jornada de caja especifica (CU 6.12)."""
        self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.CONSULTAR_INFORMES
        )
        jornada_uuid = _validar_uuid(jornada_id, "jornada_id")
        filtro_medio, filtro_tipo = _normalizar_filtros_opcionales(
            medio_pago, tipo_movimiento
        )

        with self._persistencia.sesion_lectura() as sesion:
            jornada = sesion.get(JornadaCaja, jornada_uuid)
            if jornada is None:
                logger.warning(
                    "Consulta de informe rechazada: no existe la jornada de caja '%s'.",
                    jornada_uuid,
                )
                raise ErrorJornadaInformeNoEncontrada(
                    f"No existe una jornada de caja registrada con id '{jornada_uuid}'."
                )

            movimientos_jornada = self._recolectar_movimientos_por_jornada(
                sesion, jornada_uuid
            )
            abierta = bool(jornada.abierta)
            fecha_apertura_ba = _asegurar_zona_buenos_aires(
                jornada.fecha_apertura
            ).date()
            fecha_cierre_ba = (
                _asegurar_zona_buenos_aires(jornada.fecha_cierre).date()
                if jornada.fecha_cierre is not None
                else None
            )

        informe = self._construir_informe(
            tipo_periodo=TipoPeriodoInforme.JORNADA,
            movimientos_base=movimientos_jornada,
            es_parcial=abierta,
            jornada_id=jornada_uuid,
            jornada_abierta=abierta,
            fecha_desde=fecha_apertura_ba,
            fecha_hasta=fecha_cierre_ba,
            filtro_medio_pago=filtro_medio,
            filtro_tipo_movimiento=filtro_tipo,
        )

        if informe.sin_movimientos:
            logger.info(
                "Informe por jornada sin movimientos (CU 6.12 Extension 3a, jornada_id=%s) consultado por actor_id=%s.",
                jornada_uuid,
                actor_id,
            )
        elif informe.es_parcial:
            logger.info(
                "Informe parcial de jornada abierta (CU 6.12 Extension 3b, jornada_id=%s, movimientos=%d, total=%s) consultado por actor_id=%s.",
                jornada_uuid,
                len(informe.movimientos),
                informe.total_general,
                actor_id,
            )
        else:
            logger.info(
                "Informe de jornada cerrada (jornada_id=%s, movimientos=%d, total=%s) consultado por actor_id=%s.",
                jornada_uuid,
                len(informe.movimientos),
                informe.total_general,
                actor_id,
            )

        return informe

    def consultar_informe_semanal(
        self,
        fecha_referencia: date,
        *,
        actor_id: UUID,
        medio_pago: MedioPagoInforme | str | None = None,
        tipo_movimiento: TipoMovimientoInforme | str | None = None,
    ) -> InformeVentas:
        """Genera el informe de ventas para la semana (lunes a domingo) que contiene la fecha indicada (CU 6.12)."""
        self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.CONSULTAR_INFORMES
        )
        fecha_valida = _validar_fecha(fecha_referencia, "fecha_referencia")
        filtro_medio, filtro_tipo = _normalizar_filtros_opcionales(
            medio_pago, tipo_movimiento
        )

        lunes = fecha_valida - timedelta(days=fecha_valida.weekday())
        domingo = lunes + timedelta(days=6)

        with self._persistencia.sesion_lectura() as sesion:
            movimientos_rango, hay_jornada_abierta = (
                self._recolectar_movimientos_por_rango_fechas(
                    sesion, fecha_desde=lunes, fecha_hasta=domingo
                )
            )

        informe = self._construir_informe(
            tipo_periodo=TipoPeriodoInforme.SEMANAL,
            movimientos_base=movimientos_rango,
            es_parcial=hay_jornada_abierta,
            fecha_desde=lunes,
            fecha_hasta=domingo,
            filtro_medio_pago=filtro_medio,
            filtro_tipo_movimiento=filtro_tipo,
        )

        if informe.sin_movimientos:
            logger.info(
                "Informe semanal sin movimientos (CU 6.12 Extension 3a, desde=%s, hasta=%s) consultado por actor_id=%s.",
                lunes,
                domingo,
                actor_id,
            )
        else:
            logger.info(
                "Informe semanal generado (desde=%s, hasta=%s, movimientos=%d, total=%s) consultado por actor_id=%s.",
                lunes,
                domingo,
                len(informe.movimientos),
                informe.total_general,
                actor_id,
            )

        return informe

    def consultar_informe_mensual(
        self,
        anio: int,
        mes: int,
        *,
        actor_id: UUID,
        medio_pago: MedioPagoInforme | str | None = None,
        tipo_movimiento: TipoMovimientoInforme | str | None = None,
    ) -> InformeVentas:
        """Genera el informe de ventas para el mes calendario indicado (CU 6.12)."""
        self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.CONSULTAR_INFORMES
        )
        anio_valido, mes_valido = _validar_anio_y_mes(anio, mes)
        filtro_medio, filtro_tipo = _normalizar_filtros_opcionales(
            medio_pago, tipo_movimiento
        )

        _, ultimo_dia = calendar.monthrange(anio_valido, mes_valido)
        primer_dia_mes = date(anio_valido, mes_valido, 1)
        ultimo_dia_mes = date(anio_valido, mes_valido, ultimo_dia)

        with self._persistencia.sesion_lectura() as sesion:
            movimientos_rango, hay_jornada_abierta = (
                self._recolectar_movimientos_por_rango_fechas(
                    sesion,
                    fecha_desde=primer_dia_mes,
                    fecha_hasta=ultimo_dia_mes,
                )
            )

        informe = self._construir_informe(
            tipo_periodo=TipoPeriodoInforme.MENSUAL,
            movimientos_base=movimientos_rango,
            es_parcial=hay_jornada_abierta,
            fecha_desde=primer_dia_mes,
            fecha_hasta=ultimo_dia_mes,
            anio=anio_valido,
            mes=mes_valido,
            filtro_medio_pago=filtro_medio,
            filtro_tipo_movimiento=filtro_tipo,
        )

        if informe.sin_movimientos:
            logger.info(
                "Informe mensual sin movimientos (CU 6.12 Extension 3a, anio=%d, mes=%02d) consultado por actor_id=%s.",
                anio_valido,
                mes_valido,
                actor_id,
            )
        else:
            logger.info(
                "Informe mensual generado (anio=%d, mes=%02d, movimientos=%d, total=%s) consultado por actor_id=%s.",
                anio_valido,
                mes_valido,
                len(informe.movimientos),
                informe.total_general,
                actor_id,
            )

        return informe

    def consultar_informe(
        self,
        tipo_periodo: TipoPeriodoInforme | str,
        *,
        actor_id: UUID,
        jornada_id: UUID | None = None,
        fecha_referencia: date | None = None,
        anio: int | None = None,
        mes: int | None = None,
        medio_pago: MedioPagoInforme | str | None = None,
        tipo_movimiento: TipoMovimientoInforme | str | None = None,
    ) -> InformeVentas:
        """Punto de entrada unificado para consultar informes por jornada, semana o mes (CU 6.12 pasos 1 a 3)."""
        self._gestion_usuarios.exigir_permiso(
            actor_id, Permiso.CONSULTAR_INFORMES
        )
        periodo = TipoPeriodoInforme.desde_valor(tipo_periodo)

        if periodo == TipoPeriodoInforme.JORNADA:
            if jornada_id is None:
                raise ErrorDatosInformeInvalidos(
                    "Para el informe por jornada debe indicar 'jornada_id'."
                )
            return self.consultar_informe_jornada(
                jornada_id,
                actor_id=actor_id,
                medio_pago=medio_pago,
                tipo_movimiento=tipo_movimiento,
            )

        if periodo == TipoPeriodoInforme.SEMANAL:
            if fecha_referencia is None:
                raise ErrorDatosInformeInvalidos(
                    "Para el informe semanal debe indicar 'fecha_referencia'."
                )
            return self.consultar_informe_semanal(
                fecha_referencia,
                actor_id=actor_id,
                medio_pago=medio_pago,
                tipo_movimiento=tipo_movimiento,
            )

        if anio is None or mes is None:
            raise ErrorDatosInformeInvalidos(
                "Para el informe mensual debe indicar 'anio' y 'mes'."
            )
        return self.consultar_informe_mensual(
            anio,
            mes,
            actor_id=actor_id,
            medio_pago=medio_pago,
            tipo_movimiento=tipo_movimiento,
        )

    # =========================================================================
    # Recoleccion y reconstruccion de movimientos en solo lectura
    # =========================================================================

    def _recolectar_movimientos_por_jornada(
        self,
        sesion: Session,
        jornada_id: UUID,
    ) -> list[MovimientoInforme]:
        """Reconstruye todos los movimientos ocurridos dentro de la jornada indicada."""
        # 1. Ventas y cambios originados en la jornada, o anulados en la jornada
        consulta_ventas = (
            select(Venta)
            .options(
                joinedload(Venta.pagos),
                joinedload(Venta.comprobantes),
            )
            .where(
                or_(
                    Venta.jornada_id == jornada_id,
                    Venta.jornada_anulacion_id == jornada_id,
                )
            )
        )
        ventas_directas = list(sesion.scalars(consulta_ventas).unique().all())

        # Si hay cambios en esta jornada cuya venta_origen sea de otra jornada,
        # cargamos tambien esas ventas_origen para resolver sus Notas de Credito B.
        ids_cargados = {v.id for v in ventas_directas}
        ids_origen_faltantes = {
            v.venta_origen_id
            for v in ventas_directas
            if v.es_cambio
            and v.venta_origen_id is not None
            and v.venta_origen_id not in ids_cargados
        }
        ventas_origen_extra: list[Venta] = []
        if ids_origen_faltantes:
            consulta_origen = (
                select(Venta)
                .options(
                    joinedload(Venta.pagos),
                    joinedload(Venta.comprobantes),
                )
                .where(Venta.id.in_(ids_origen_faltantes))
            )
            ventas_origen_extra = list(
                sesion.scalars(consulta_origen).unique().all()
            )

        todas_las_ventas = ventas_directas + ventas_origen_extra

        # Cargar todos los cambios hijos de las ventas que tienen Notas de Credito B
        # para asociar con exactitud cada NC de cambio a la jornada en que se realizo el cambio.
        mapa_jornada_nc = self._mapear_jornada_y_fecha_notas_credito(
            sesion, todas_las_ventas
        )

        movimientos: list[MovimientoInforme] = []

        for venta in ventas_directas:
            if venta.jornada_id == jornada_id:
                movimientos.append(
                    self._construir_movimiento_venta_o_cambio(venta)
                )

            if (
                venta.estado == "anulada"
                and (venta.jornada_anulacion_id or venta.jornada_id)
                == jornada_id
            ):
                movimientos.append(self._construir_movimiento_anulacion(venta))

        for venta in todas_las_ventas:
            for comp in venta.comprobantes:
                if comp.tipo_comprobante != "nota_credito_b":
                    continue
                jornada_nc, fecha_nc = mapa_jornada_nc.get(
                    comp.id,
                    (
                        venta.jornada_anulacion_id or venta.jornada_id,
                        _asegurar_zona_buenos_aires(comp.emitido_en),
                    ),
                )
                if jornada_nc == jornada_id:
                    movimientos.append(
                        self._construir_movimiento_nota_credito(
                            venta=venta,
                            comprobante_nc=comp,
                            jornada_id=jornada_nc,
                            fecha_hora=fecha_nc,
                        )
                    )

        return self._ordenar_movimientos(movimientos)

    def _recolectar_movimientos_por_rango_fechas(
        self,
        sesion: Session,
        *,
        fecha_desde: date,
        fecha_hasta: date,
    ) -> tuple[list[MovimientoInforme], bool]:
        """Reconstruye todos los movimientos cuya fecha/hora real en Buenos Aires cae entre fecha_desde y fecha_hasta."""
        inicio_dt = datetime.combine(
            fecha_desde, time.min, tzinfo=ZONA_HORARIA
        )
        fin_dt = datetime.combine(fecha_hasta, time.max, tzinfo=ZONA_HORARIA)

        # Consultamos ventas/cambios en el rango, anulaciones en el rango, o ventas con NCs en el rango
        ids_ventas_con_nc_en_rango = select(Comprobante.venta_id).where(
            Comprobante.tipo_comprobante == "nota_credito_b",
            Comprobante.emitido_en >= inicio_dt,
            Comprobante.emitido_en <= fin_dt,
        )

        consulta_ventas = (
            select(Venta)
            .options(
                joinedload(Venta.pagos),
                joinedload(Venta.comprobantes),
            )
            .where(
                or_(
                    Venta.fecha_hora.between(inicio_dt, fin_dt),
                    Venta.anulada_en.between(inicio_dt, fin_dt),
                    Venta.id.in_(ids_ventas_con_nc_en_rango),
                )
            )
        )
        ventas = list(sesion.scalars(consulta_ventas).unique().all())

        # Si hay cambios en el rango cuya venta_origen no entro en la consulta, cargarla
        ids_cargados = {v.id for v in ventas}
        ids_origen_faltantes = {
            v.venta_origen_id
            for v in ventas
            if v.es_cambio
            and v.venta_origen_id is not None
            and v.venta_origen_id not in ids_cargados
        }
        if ids_origen_faltantes:
            consulta_origen = (
                select(Venta)
                .options(
                    joinedload(Venta.pagos),
                    joinedload(Venta.comprobantes),
                )
                .where(Venta.id.in_(ids_origen_faltantes))
            )
            ventas.extend(sesion.scalars(consulta_origen).unique().all())

        mapa_jornada_nc = self._mapear_jornada_y_fecha_notas_credito(
            sesion, ventas
        )

        movimientos: list[MovimientoInforme] = []
        jornadas_involucradas: set[UUID] = set()

        for venta in ventas:
            fecha_venta_ba = _asegurar_zona_buenos_aires(venta.fecha_hora)
            if inicio_dt <= fecha_venta_ba <= fin_dt:
                mov = self._construir_movimiento_venta_o_cambio(venta)
                movimientos.append(mov)
                jornadas_involucradas.add(mov.jornada_id)

            if venta.estado == "anulada":
                instante_anulacion = _asegurar_zona_buenos_aires(
                    venta.anulada_en
                    if venta.anulada_en is not None
                    else venta.fecha_hora
                )
                if inicio_dt <= instante_anulacion <= fin_dt:
                    mov_anul = self._construir_movimiento_anulacion(venta)
                    movimientos.append(mov_anul)
                    jornadas_involucradas.add(mov_anul.jornada_id)

            for comp in venta.comprobantes:
                if comp.tipo_comprobante != "nota_credito_b":
                    continue
                jornada_nc, fecha_nc = mapa_jornada_nc.get(
                    comp.id,
                    (
                        venta.jornada_anulacion_id or venta.jornada_id,
                        _asegurar_zona_buenos_aires(comp.emitido_en),
                    ),
                )
                if inicio_dt <= fecha_nc <= fin_dt:
                    mov_nc = self._construir_movimiento_nota_credito(
                        venta=venta,
                        comprobante_nc=comp,
                        jornada_id=jornada_nc,
                        fecha_hora=fecha_nc,
                    )
                    movimientos.append(mov_nc)
                    jornadas_involucradas.add(jornada_nc)

        hay_jornada_abierta = False
        if jornadas_involucradas:
            consulta_abiertas = select(JornadaCaja.id).where(
                JornadaCaja.id.in_(jornadas_involucradas),
                JornadaCaja.abierta.is_(True),
            )
            hay_jornada_abierta = (
                sesion.scalars(consulta_abiertas).first() is not None
            )

        if not hay_jornada_abierta:
            consulta_apertura_en_rango = select(JornadaCaja.id).where(
                JornadaCaja.abierta.is_(True),
                JornadaCaja.fecha_apertura >= inicio_dt,
                JornadaCaja.fecha_apertura <= fin_dt,
            )
            hay_jornada_abierta = (
                sesion.scalars(consulta_apertura_en_rango).first() is not None
            )

        return self._ordenar_movimientos(movimientos), hay_jornada_abierta

    @staticmethod
    def _mapear_jornada_y_fecha_notas_credito(
        sesion: Session,
        ventas: list[Venta],
    ) -> dict[UUID, tuple[UUID, datetime]]:
        """Asocia cada Nota de Credito B con la jornada y fecha/hora de su cambio o anulacion."""
        ventas_con_nc = [
            v
            for v in ventas
            if any(
                c.tipo_comprobante == "nota_credito_b" for c in v.comprobantes
            )
        ]
        if not ventas_con_nc:
            return {}

        ids_origen = [v.id for v in ventas_con_nc]
        consulta_cambios = select(Venta).where(
            Venta.es_cambio.is_(True),
            Venta.venta_origen_id.in_(ids_origen),
        )
        cambios_por_origen: dict[UUID, list[Venta]] = {}
        for cambio in sesion.scalars(consulta_cambios).all():
            if cambio.venta_origen_id is not None:
                cambios_por_origen.setdefault(
                    cambio.venta_origen_id, []
                ).append(cambio)

        for lista_cambios in cambios_por_origen.values():
            lista_cambios.sort(
                key=lambda c: _asegurar_zona_buenos_aires(c.fecha_hora)
            )

        resultado: dict[UUID, tuple[UUID, datetime]] = {}
        for venta in ventas_con_nc:
            ncs_ordenadas = sorted(
                (
                    c
                    for c in venta.comprobantes
                    if c.tipo_comprobante == "nota_credito_b"
                ),
                key=lambda c: _asegurar_zona_buenos_aires(c.emitido_en),
            )
            cambios_hijos = cambios_por_origen.get(venta.id, [])

            for indice, nc in enumerate(ncs_ordenadas):
                if indice < len(cambios_hijos):
                    cambio_asociado = cambios_hijos[indice]
                    resultado[nc.id] = (
                        cambio_asociado.jornada_id,
                        _asegurar_zona_buenos_aires(nc.emitido_en),
                    )
                else:
                    jornada_destino = (
                        venta.jornada_anulacion_id
                        if venta.jornada_anulacion_id is not None
                        else venta.jornada_id
                    )
                    resultado[nc.id] = (
                        jornada_destino,
                        _asegurar_zona_buenos_aires(nc.emitido_en),
                    )

        return resultado

    @staticmethod
    def _obtener_comprobante_principal(venta: Venta) -> Comprobante | None:
        """Devuelve el comprobante principal (factura_b o ticket_no_fiscal) de una venta."""
        comprobantes_ordenados = sorted(
            venta.comprobantes,
            key=lambda c: _asegurar_zona_buenos_aires(c.emitido_en),
        )
        return next(
            (
                c
                for c in comprobantes_ordenados
                if c.tipo_comprobante in ("factura_b", "ticket_no_fiscal")
            ),
            comprobantes_ordenados[0] if comprobantes_ordenados else None,
        )

    @classmethod
    def _construir_movimiento_venta_o_cambio(
        cls,
        venta: Venta,
    ) -> MovimientoInforme:
        """Construye un MovimientoInforme de tipo VENTA o CAMBIO a partir de la entidad Venta."""
        pagos_dto = tuple(
            DatosPagoMovimiento(
                medio_pago=MedioPagoInforme.desde_valor(p.medio_pago),
                importe=p.importe.quantize(_CUANTIZACION_MONEDA),
                cuotas=p.cuotas,
                recargo=p.recargo.quantize(_CUANTIZACION_MONEDA),
            )
            for p in venta.pagos
        )
        comp_principal = cls._obtener_comprobante_principal(venta)
        total_venta = venta.total.quantize(_CUANTIZACION_MONEDA)

        if venta.es_cambio:
            saldo_aplicado = venta.saldo_a_favor_aplicado.quantize(
                _CUANTIZACION_MONEDA
            )
            diferencia = sum((p.importe for p in pagos_dto), _CERO).quantize(
                _CUANTIZACION_MONEDA
            )
            return MovimientoInforme(
                tipo=TipoMovimientoInforme.CAMBIO,
                fecha_hora=_asegurar_zona_buenos_aires(venta.fecha_hora),
                total=total_venta,
                medios_pago=pagos_dto,
                venta_id=venta.id,
                jornada_id=venta.jornada_id,
                comprobante_id=(
                    comp_principal.id if comp_principal is not None else None
                ),
                tipo_comprobante=(
                    comp_principal.tipo_comprobante
                    if comp_principal is not None
                    else None
                ),
                numero_comprobante=(
                    comp_principal.numero_comprobante
                    if comp_principal is not None
                    else None
                ),
                punto_venta=(
                    comp_principal.punto_venta
                    if comp_principal is not None
                    else None
                ),
                cae=comp_principal.cae if comp_principal is not None else None,
                saldo_a_favor_aplicado=saldo_aplicado,
                diferencia_abonada=diferencia,
                codigo_prenda_devuelta=venta.codigo_prenda_devuelta,
                venta_origen_id=venta.venta_origen_id,
            )

        return MovimientoInforme(
            tipo=TipoMovimientoInforme.VENTA,
            fecha_hora=_asegurar_zona_buenos_aires(venta.fecha_hora),
            total=total_venta,
            medios_pago=pagos_dto,
            venta_id=venta.id,
            jornada_id=venta.jornada_id,
            comprobante_id=(
                comp_principal.id if comp_principal is not None else None
            ),
            tipo_comprobante=(
                comp_principal.tipo_comprobante
                if comp_principal is not None
                else None
            ),
            numero_comprobante=(
                comp_principal.numero_comprobante
                if comp_principal is not None
                else None
            ),
            punto_venta=(
                comp_principal.punto_venta
                if comp_principal is not None
                else None
            ),
            cae=comp_principal.cae if comp_principal is not None else None,
        )

    @classmethod
    def _construir_movimiento_anulacion(
        cls,
        venta: Venta,
    ) -> MovimientoInforme:
        """Construye un MovimientoInforme de tipo ANULACION con importes negativos en la jornada de anulacion."""
        pagos_negativos = tuple(
            DatosPagoMovimiento(
                medio_pago=MedioPagoInforme.desde_valor(p.medio_pago),
                importe=(-p.importe).quantize(_CUANTIZACION_MONEDA),
                cuotas=p.cuotas,
                recargo=(-p.recargo).quantize(_CUANTIZACION_MONEDA),
            )
            for p in venta.pagos
        )
        comp_principal = cls._obtener_comprobante_principal(venta)
        total_negativo = (-venta.total).quantize(_CUANTIZACION_MONEDA)
        fecha_anulacion = _asegurar_zona_buenos_aires(
            venta.anulada_en
            if venta.anulada_en is not None
            else venta.fecha_hora
        )
        jornada_anulacion = (
            venta.jornada_anulacion_id
            if venta.jornada_anulacion_id is not None
            else venta.jornada_id
        )

        return MovimientoInforme(
            tipo=TipoMovimientoInforme.ANULACION,
            fecha_hora=fecha_anulacion,
            total=total_negativo,
            medios_pago=pagos_negativos,
            venta_id=venta.id,
            jornada_id=jornada_anulacion,
            comprobante_id=(
                comp_principal.id if comp_principal is not None else None
            ),
            tipo_comprobante=(
                comp_principal.tipo_comprobante
                if comp_principal is not None
                else None
            ),
            numero_comprobante=(
                comp_principal.numero_comprobante
                if comp_principal is not None
                else None
            ),
            punto_venta=(
                comp_principal.punto_venta
                if comp_principal is not None
                else None
            ),
            cae=comp_principal.cae if comp_principal is not None else None,
        )

    @staticmethod
    def _construir_movimiento_nota_credito(
        *,
        venta: Venta,
        comprobante_nc: Comprobante,
        jornada_id: UUID,
        fecha_hora: datetime,
    ) -> MovimientoInforme:
        """Construye un MovimientoInforme de tipo NOTA_CREDITO para una Nota de Credito B emitida."""
        pagos_origen = tuple(
            DatosPagoMovimiento(
                medio_pago=MedioPagoInforme.desde_valor(p.medio_pago),
                importe=p.importe.quantize(_CUANTIZACION_MONEDA),
                cuotas=p.cuotas,
                recargo=p.recargo.quantize(_CUANTIZACION_MONEDA),
            )
            for p in venta.pagos
        )
        return MovimientoInforme(
            tipo=TipoMovimientoInforme.NOTA_CREDITO,
            fecha_hora=fecha_hora,
            total=comprobante_nc.importe_total.quantize(_CUANTIZACION_MONEDA),
            medios_pago=pagos_origen,
            venta_id=venta.id,
            jornada_id=jornada_id,
            comprobante_id=comprobante_nc.id,
            tipo_comprobante=comprobante_nc.tipo_comprobante,
            numero_comprobante=comprobante_nc.numero_comprobante,
            punto_venta=comprobante_nc.punto_venta,
            cae=comprobante_nc.cae,
        )

    @staticmethod
    def _ordenar_movimientos(
        movimientos: list[MovimientoInforme],
    ) -> list[MovimientoInforme]:
        """Ordena los movimientos cronologicamente por fecha y hora."""
        return sorted(
            movimientos,
            key=lambda m: (
                m.fecha_hora,
                _ORDEN_TIPO_MOVIMIENTO.get(m.tipo, 99),
                str(m.venta_id),
            ),
        )

    @classmethod
    def _construir_informe(
        cls,
        *,
        tipo_periodo: TipoPeriodoInforme,
        movimientos_base: list[MovimientoInforme],
        es_parcial: bool,
        jornada_id: UUID | None = None,
        jornada_abierta: bool | None = None,
        fecha_desde: date | None = None,
        fecha_hasta: date | None = None,
        anio: int | None = None,
        mes: int | None = None,
        filtro_medio_pago: MedioPagoInforme | None = None,
        filtro_tipo_movimiento: TipoMovimientoInforme | None = None,
    ) -> InformeVentas:
        """Aplica filtros opcionales y calcula los totales por medio de pago, saldo a favor y notas de credito."""
        movimientos_filtrados = list(movimientos_base)

        if filtro_tipo_movimiento is not None:
            movimientos_filtrados = [
                m
                for m in movimientos_filtrados
                if m.tipo == filtro_tipo_movimiento
            ]

        if filtro_medio_pago is not None:
            movimientos_filtrados = [
                m
                for m in movimientos_filtrados
                if any(
                    p.medio_pago == filtro_medio_pago for p in m.medios_pago
                )
            ]

        # Inicializar acumulador por medio de pago
        acumulado_por_medio: dict[MedioPagoInforme, Decimal] = {
            medio: _CERO for medio in _MEDIOS_PAGO_BASE
        }
        if filtro_medio_pago is not None:
            acumulado_por_medio.setdefault(filtro_medio_pago, _CERO)

        total_saldo_a_favor = _CERO
        total_notas_credito = _CERO

        for mov in movimientos_filtrados:
            if mov.tipo == TipoMovimientoInforme.CAMBIO:
                total_saldo_a_favor = (
                    total_saldo_a_favor + mov.saldo_a_favor_aplicado
                ).quantize(_CUANTIZACION_MONEDA)

            if mov.tipo == TipoMovimientoInforme.NOTA_CREDITO:
                # Las Notas de Credito B son informativas en el listado y no restan dos veces en medios de pago
                total_notas_credito = (
                    total_notas_credito + mov.total
                ).quantize(_CUANTIZACION_MONEDA)
                continue

            # Para VENTA (+), CAMBIO (+ por la diferencia pagada) y ANULACION (- incluso efectivo)
            for pago in mov.medios_pago:
                if (
                    filtro_medio_pago is not None
                    and pago.medio_pago != filtro_medio_pago
                ):
                    continue
                acumulado_por_medio[pago.medio_pago] = (
                    acumulado_por_medio.get(pago.medio_pago, _CERO)
                    + pago.importe
                ).quantize(_CUANTIZACION_MONEDA)

        medios_ordenados = sorted(
            acumulado_por_medio.keys(),
            key=lambda m: _ORDEN_MEDIOS_PAGO.get(m, 999),
        )
        totales_tupla = tuple(
            TotalMedioPagoInforme(
                medio_pago=medio,
                total=acumulado_por_medio[medio].quantize(
                    _CUANTIZACION_MONEDA
                ),
            )
            for medio in medios_ordenados
        )

        total_general = sum((t.total for t in totales_tupla), _CERO).quantize(
            _CUANTIZACION_MONEDA
        )

        return InformeVentas(
            tipo_periodo=tipo_periodo,
            movimientos=tuple(movimientos_filtrados),
            totales_por_medio_pago=totales_tupla,
            total_general=total_general,
            total_saldo_a_favor_aplicado=total_saldo_a_favor,
            total_notas_credito=total_notas_credito,
            sin_movimientos=(len(movimientos_filtrados) == 0),
            es_parcial=es_parcial,
            jornada_id=jornada_id,
            jornada_abierta=jornada_abierta,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            anio=anio,
            mes=mes,
            filtro_medio_pago=filtro_medio_pago,
            filtro_tipo_movimiento=filtro_tipo_movimiento,
        )
