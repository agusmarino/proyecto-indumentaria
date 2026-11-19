"""Implementacion del servicio de Informes: Consultar informes de ventas por jornada, semana y mes (CU 6.12)."""

import calendar
from datetime import date, datetime, time, timedelta
import logging
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from acceso_datos import Comprobante, JornadaCaja, Persistencia, Venta
from configuracion import ZONA_HORARIA
from logica.informes._agregacion import (
    asegurar_zona_buenos_aires,
    construir_informe,
    construir_movimiento_anulacion,
    construir_movimiento_nota_credito,
    construir_movimiento_venta_o_cambio,
    normalizar_filtros_opcionales,
    ordenar_movimientos,
    validar_anio_y_mes,
    validar_fecha,
    validar_uuid,
)
from logica.informes.errores import (
    ErrorDatosInformeInvalidos,
    ErrorJornadaInformeNoEncontrada,
)
from logica.informes.modelos import (
    InformeVentas,
    MedioPagoInforme,
    MovimientoInforme,
    TipoMovimientoInforme,
    TipoPeriodoInforme,
)
from logica.usuarios import GestionUsuarios, Permiso

logger = logging.getLogger("indumentaria.logica.informes")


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
        jornada_uuid = validar_uuid(jornada_id, "jornada_id")
        filtro_medio, filtro_tipo = normalizar_filtros_opcionales(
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
            fecha_apertura_ba = asegurar_zona_buenos_aires(
                jornada.fecha_apertura
            ).date()
            fecha_cierre_ba = (
                asegurar_zona_buenos_aires(jornada.fecha_cierre).date()
                if jornada.fecha_cierre is not None
                else None
            )

        informe = construir_informe(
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
        fecha_valida = validar_fecha(fecha_referencia, "fecha_referencia")
        filtro_medio, filtro_tipo = normalizar_filtros_opcionales(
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

        informe = construir_informe(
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
        anio_valido, mes_valido = validar_anio_y_mes(anio, mes)
        filtro_medio, filtro_tipo = normalizar_filtros_opcionales(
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

        informe = construir_informe(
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

    @staticmethod
    def _cargar_ventas_origen_faltantes(
        sesion: Session, ventas: list[Venta]
    ) -> list[Venta]:
        """Carga ventas origen de cambios que no entraron en la consulta inicial para resolver sus Notas de Credito B."""
        ids_cargados = {v.id for v in ventas}
        ids_origen_faltantes = {
            v.venta_origen_id
            for v in ventas
            if v.es_cambio
            and v.venta_origen_id is not None
            and v.venta_origen_id not in ids_cargados
        }
        if not ids_origen_faltantes:
            return []
        consulta_origen = (
            select(Venta)
            .options(
                joinedload(Venta.pagos),
                joinedload(Venta.comprobantes),
            )
            .where(Venta.id.in_(ids_origen_faltantes))
        )
        return list(sesion.scalars(consulta_origen).unique().all())

    def _recolectar_movimientos_por_jornada(
        self,
        sesion: Session,
        jornada_id: UUID,
    ) -> list[MovimientoInforme]:
        """Reconstruye todos los movimientos ocurridos dentro de la jornada indicada."""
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
        ventas_origen_extra = self._cargar_ventas_origen_faltantes(
            sesion, ventas_directas
        )
        todas_las_ventas = ventas_directas + ventas_origen_extra
        mapa_jornada_nc = self._mapear_jornada_y_fecha_notas_credito(
            sesion, todas_las_ventas
        )

        movimientos: list[MovimientoInforme] = []

        for venta in ventas_directas:
            if venta.jornada_id == jornada_id:
                movimientos.append(construir_movimiento_venta_o_cambio(venta))

            if (
                venta.estado == "anulada"
                and (venta.jornada_anulacion_id or venta.jornada_id)
                == jornada_id
            ):
                movimientos.append(construir_movimiento_anulacion(venta))

        for venta in todas_las_ventas:
            for comp in venta.comprobantes:
                if comp.tipo_comprobante != "nota_credito_b":
                    continue
                jornada_nc, fecha_nc = mapa_jornada_nc.get(
                    comp.id,
                    (
                        venta.jornada_anulacion_id or venta.jornada_id,
                        asegurar_zona_buenos_aires(comp.emitido_en),
                    ),
                )
                if jornada_nc == jornada_id:
                    movimientos.append(
                        construir_movimiento_nota_credito(
                            venta=venta,
                            comprobante_nc=comp,
                            jornada_id=jornada_nc,
                            fecha_hora=fecha_nc,
                        )
                    )

        return ordenar_movimientos(movimientos)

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
        ventas.extend(self._cargar_ventas_origen_faltantes(sesion, ventas))

        mapa_jornada_nc = self._mapear_jornada_y_fecha_notas_credito(
            sesion, ventas
        )

        movimientos: list[MovimientoInforme] = []
        jornadas_involucradas: set[UUID] = set()

        for venta in ventas:
            fecha_venta_ba = asegurar_zona_buenos_aires(venta.fecha_hora)
            if inicio_dt <= fecha_venta_ba <= fin_dt:
                mov = construir_movimiento_venta_o_cambio(venta)
                movimientos.append(mov)
                jornadas_involucradas.add(mov.jornada_id)

            if venta.estado == "anulada":
                instante_anulacion = asegurar_zona_buenos_aires(
                    venta.anulada_en
                    if venta.anulada_en is not None
                    else venta.fecha_hora
                )
                if inicio_dt <= instante_anulacion <= fin_dt:
                    mov_anul = construir_movimiento_anulacion(venta)
                    movimientos.append(mov_anul)
                    jornadas_involucradas.add(mov_anul.jornada_id)

            for comp in venta.comprobantes:
                if comp.tipo_comprobante != "nota_credito_b":
                    continue
                jornada_nc, fecha_nc = mapa_jornada_nc.get(
                    comp.id,
                    (
                        venta.jornada_anulacion_id or venta.jornada_id,
                        asegurar_zona_buenos_aires(comp.emitido_en),
                    ),
                )
                if inicio_dt <= fecha_nc <= fin_dt:
                    mov_nc = construir_movimiento_nota_credito(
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

        return ordenar_movimientos(movimientos), hay_jornada_abierta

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
                key=lambda c: asegurar_zona_buenos_aires(c.fecha_hora)
            )

        resultado: dict[UUID, tuple[UUID, datetime]] = {}
        for venta in ventas_con_nc:
            ncs_ordenadas = sorted(
                (
                    c
                    for c in venta.comprobantes
                    if c.tipo_comprobante == "nota_credito_b"
                ),
                key=lambda c: asegurar_zona_buenos_aires(c.emitido_en),
            )
            cambios_hijos = cambios_por_origen.get(venta.id, [])

            for indice, nc in enumerate(ncs_ordenadas):
                if indice < len(cambios_hijos):
                    cambio_asociado = cambios_hijos[indice]
                    resultado[nc.id] = (
                        cambio_asociado.jornada_id,
                        asegurar_zona_buenos_aires(nc.emitido_en),
                    )
                else:
                    jornada_destino = (
                        venta.jornada_anulacion_id
                        if venta.jornada_anulacion_id is not None
                        else venta.jornada_id
                    )
                    resultado[nc.id] = (
                        jornada_destino,
                        asegurar_zona_buenos_aires(nc.emitido_en),
                    )

        return resultado
