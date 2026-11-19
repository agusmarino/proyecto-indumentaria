"""Implementacion del servicio de Caja: apertura, cierre y arqueo por medio de pago (CU 6.3 y 6.4)."""

from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from acceso_datos import ArqueoCaja, JornadaCaja, Pago, Persistencia, Venta
from configuracion import ZONA_HORARIA
from logica.caja.errores import (
    ErrorCajaCerrada,
    ErrorCajaYaAbierta,
    ErrorDatosCajaInvalidos,
    ErrorOperacionEnCurso,
)
from logica.caja.modelos import (
    MEDIOS_PAGO_ARQUEO_BASE,
    DatosArqueoMedioPago,
    DatosJornadaCaja,
    MedioPago,
    ResumenArqueoCaja,
)
from logica.usuarios import GestionUsuarios, Permiso

logger = logging.getLogger("indumentaria.logica.caja")

_CUANTIZACION_MONEDA = Decimal("0.01")
_CERO = Decimal("0.00")

_ORDEN_MEDIOS_PAGO: dict[MedioPago, int] = {
    medio: indice for indice, medio in enumerate(MedioPago)
}


def _ahora_buenos_aires() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Buenos Aires."""
    return datetime.now(tz=ZONA_HORARIA)


def _normalizar_monto_no_negativo(valor: Decimal, nombre_campo: str) -> Decimal:
    """Valida que un importe monetario sea un Decimal mayor o igual a 0.00 (prohibiendo float)."""
    if isinstance(valor, float) or not isinstance(valor, Decimal):
        raise ErrorDatosCajaInvalidos(
            f"El campo '{nombre_campo}' debe expresarse como Decimal (no se admite float)."
        )
    if valor.is_nan() or valor.is_infinite():
        raise ErrorDatosCajaInvalidos(
            f"El campo '{nombre_campo}' no contiene un importe Decimal valido."
        )
    try:
        cuantizado = valor.quantize(_CUANTIZACION_MONEDA)
    except InvalidOperation as exc:
        raise ErrorDatosCajaInvalidos(
            f"El campo '{nombre_campo}' excede la precision monetaria permitida."
        ) from exc

    if cuantizado < _CERO:
        raise ErrorDatosCajaInvalidos(
            f"El campo '{nombre_campo}' no puede ser negativo."
        )
    return cuantizado


def _normalizar_montos_contados(
    montos_contados: Mapping[MedioPago, Decimal] | Mapping[str, Decimal] | Mapping[MedioPago | str, Decimal],
) -> dict[MedioPago, Decimal]:
    """Valida y normaliza el mapa de montos contados por medio de pago (CU 6.4 paso 3)."""
    if not isinstance(montos_contados, Mapping):
        raise ErrorDatosCajaInvalidos(
            "Los montos contados deben suministrarse como un mapeo (medio_pago -> Decimal)."
        )

    normalizados: dict[MedioPago, Decimal] = {}
    for clave_medio, monto_raw in montos_contados.items():
        medio = MedioPago.desde_valor(clave_medio)
        if medio in normalizados:
            raise ErrorDatosCajaInvalidos(
                f"El medio de pago '{medio.value}' fue especificado mas de una vez en el arqueo."
            )
        normalizados[medio] = _normalizar_monto_no_negativo(
            monto_raw, f"monto_contado[{medio.value}]"
        )
    return normalizados


def _a_datos_arqueo(entidad: ArqueoCaja) -> DatosArqueoMedioPago:
    """Convierte una entidad ORM ArqueoCaja en su DTO inmutable DatosArqueoMedioPago."""
    return DatosArqueoMedioPago(
        id=entidad.id,
        medio_pago=MedioPago.desde_valor(entidad.medio_pago),
        monto_esperado=entidad.monto_esperado.quantize(_CUANTIZACION_MONEDA),
        monto_contado=entidad.monto_contado.quantize(_CUANTIZACION_MONEDA),
        diferencia=entidad.diferencia.quantize(_CUANTIZACION_MONEDA),
    )


def _a_datos_jornada(entidad: JornadaCaja) -> DatosJornadaCaja:
    """Convierte una entidad ORM JornadaCaja en su DTO inmutable DatosJornadaCaja."""
    arqueos_ordenados = sorted(
        (_a_datos_arqueo(a) for a in entidad.arqueos),
        key=lambda item: _ORDEN_MEDIOS_PAGO.get(item.medio_pago, 999),
    )
    return DatosJornadaCaja(
        id=entidad.id,
        fecha_apertura=entidad.fecha_apertura,
        fecha_cierre=entidad.fecha_cierre,
        monto_inicial_efectivo=entidad.monto_inicial_efectivo.quantize(
            _CUANTIZACION_MONEDA
        ),
        usuario_apertura_id=entidad.usuario_apertura_id,
        usuario_cierre_id=entidad.usuario_cierre_id,
        abierta=entidad.abierta,
        arqueos=tuple(arqueos_ordenados),
    )


class ServicioCaja:
    """Implementacion de la interfaz ``GestionCaja`` (CU 6.3 Abrir caja y CU 6.4 Cerrar caja)."""

    def __init__(
        self,
        persistencia: Persistencia,
        gestion_usuarios: GestionUsuarios,
        verificador_operacion_en_curso: Callable[[], bool] | None = None,
    ) -> None:
        self._persistencia = persistencia
        self._gestion_usuarios = gestion_usuarios
        self._verificador_operacion_en_curso = verificador_operacion_en_curso
        self._operaciones_en_curso = 0

    def configurar_verificador_operacion_en_curso(
        self,
        verificador: Callable[[], bool] | None,
    ) -> None:
        """Configura una funcion de consulta externa para saber si hay una venta o cambio en curso."""
        self._verificador_operacion_en_curso = verificador

    @property
    def hay_operacion_en_curso(self) -> bool:
        """Indica si existe una venta o cambio en curso que bloquea el cierre (CU 6.4 Extension 1a)."""
        if self._operaciones_en_curso > 0:
            return True
        if self._verificador_operacion_en_curso is not None:
            return bool(self._verificador_operacion_en_curso())
        return False

    def registrar_inicio_operacion(self) -> None:
        """Registra el inicio de una venta o cambio en curso (CU 6.4 Extension 1a)."""
        self._operaciones_en_curso += 1

    def registrar_fin_operacion(self) -> None:
        """Registra la finalizacion o cancelacion de una venta o cambio en curso (CU 6.4 Extension 1a)."""
        if self._operaciones_en_curso > 0:
            self._operaciones_en_curso -= 1

    def abrir_caja(
        self,
        *,
        actor_id: UUID,
        monto_inicial_efectivo: Decimal | None = None,
    ) -> DatosJornadaCaja:
        """Abre una nueva jornada de caja verificando que no exista otra abierta (CU 6.3)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.ABRIR_CAJA)

        monto_inicial = (
            _CERO
            if monto_inicial_efectivo is None
            else _normalizar_monto_no_negativo(
                monto_inicial_efectivo, "monto_inicial_efectivo"
            )
        )

        def _operacion_abrir(sesion: Session) -> DatosJornadaCaja:
            existente = self._obtener_jornada_abierta_en_sesion(
                sesion, bloquear=True
            )
            if existente is not None:
                logger.warning(
                    "Rechazo de apertura de caja (CU 6.3 Extension 2a): ya existe la jornada abierta id=%s.",
                    existente.id,
                )
                raise ErrorCajaYaAbierta(
                    "Ya existe una caja abierta. Debe cerrarse la jornada actual antes de abrir una nueva."
                )

            ahora = _ahora_buenos_aires()
            nueva_jornada = JornadaCaja(
                fecha_apertura=ahora,
                fecha_cierre=None,
                monto_inicial_efectivo=monto_inicial,
                usuario_apertura_id=actor_id,
                usuario_cierre_id=None,
                abierta=True,
            )
            sesion.add(nueva_jornada)
            sesion.flush()
            return _a_datos_jornada(nueva_jornada)

        jornada = self._persistencia.ejecutar_escritura(_operacion_abrir)
        logger.info(
            "Caja abierta (jornada_id=%s, monto_inicial_efectivo=%s) por actor_id=%s.",
            jornada.id,
            jornada.monto_inicial_efectivo,
            actor_id,
        )
        return jornada

    def obtener_jornada_abierta(
        self,
        *,
        actor_id: UUID | None = None,
    ) -> DatosJornadaCaja | None:
        """Devuelve la jornada de caja abierta actualmente, o None si no hay caja abierta."""
        if actor_id is not None:
            self._gestion_usuarios.obtener_usuario_autenticado(actor_id)

        with self._persistencia.sesion_lectura() as sesion:
            jornada = self._obtener_jornada_abierta_en_sesion(sesion)
            if jornada is None:
                return None
            return _a_datos_jornada(jornada)

    def exigir_caja_abierta(
        self,
        *,
        actor_id: UUID | None = None,
    ) -> DatosJornadaCaja:
        """Devuelve la jornada de caja abierta o lanza ErrorCajaCerrada si la caja esta cerrada."""
        jornada = self.obtener_jornada_abierta(actor_id=actor_id)
        if jornada is None:
            raise ErrorCajaCerrada(
                "No hay una caja abierta. Debe abrir la caja antes de realizar esta operacion."
            )
        return jornada

    def calcular_esperado_arqueo(
        self,
        *,
        actor_id: UUID,
    ) -> dict[MedioPago, Decimal]:
        """Calcula, por medio de pago, el total esperado de la jornada abierta (CU 6.4 paso 2)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.CERRAR_CAJA)

        with self._persistencia.sesion_lectura() as sesion:
            jornada = self._exigir_jornada_abierta_en_sesion(
                sesion, bloquear=True
            )
            return self._calcular_esperado_en_sesion(sesion, jornada)

    def previsualizar_arqueo(
        self,
        montos_contados: Mapping[MedioPago, Decimal] | Mapping[str, Decimal] | Mapping[MedioPago | str, Decimal],
        *,
        actor_id: UUID,
        operacion_en_curso: bool = False,
    ) -> ResumenArqueoCaja:
        """Calcula las diferencias por medio de pago entre lo esperado y lo contado sin cerrar la caja (CU 6.4 pasos 2 a 4)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.CERRAR_CAJA)
        self._verificar_sin_operacion_en_curso(operacion_en_curso=operacion_en_curso)
        contados_limpios = _normalizar_montos_contados(montos_contados)

        with self._persistencia.sesion_lectura() as sesion:
            jornada = self._exigir_jornada_abierta_en_sesion(
                sesion, bloquear=True
            )
            return self._construir_resumen_arqueo(sesion, jornada, contados_limpios)

    def cerrar_caja(
        self,
        montos_contados: Mapping[MedioPago, Decimal] | Mapping[str, Decimal] | Mapping[MedioPago | str, Decimal],
        *,
        actor_id: UUID,
        operacion_en_curso: bool = False,
    ) -> DatosJornadaCaja:
        """Cierra la jornada de caja abierta y registra el arqueo por medio de pago (CU 6.4 pasos 1 a 6)."""
        self._gestion_usuarios.exigir_permiso(actor_id, Permiso.CERRAR_CAJA)
        self._verificar_sin_operacion_en_curso(operacion_en_curso=operacion_en_curso)
        contados_limpios = _normalizar_montos_contados(montos_contados)

        def _operacion_cerrar(sesion: Session) -> DatosJornadaCaja:
            self._verificar_sin_operacion_en_curso(
                operacion_en_curso=operacion_en_curso
            )
            jornada = self._exigir_jornada_abierta_en_sesion(
                sesion, bloquear=True
            )
            resumen = self._construir_resumen_arqueo(
                sesion, jornada, contados_limpios
            )

            ahora = _ahora_buenos_aires()
            jornada.abierta = False
            jornada.fecha_cierre = ahora
            jornada.usuario_cierre_id = actor_id

            for item_arqueo in resumen.arqueos:
                entidad_arqueo = ArqueoCaja(
                    jornada_id=jornada.id,
                    medio_pago=item_arqueo.medio_pago.value,
                    monto_esperado=item_arqueo.monto_esperado,
                    monto_contado=item_arqueo.monto_contado,
                    diferencia=item_arqueo.diferencia,
                )
                jornada.arqueos.append(entidad_arqueo)
                sesion.add(entidad_arqueo)

            sesion.flush()
            return _a_datos_jornada(jornada)

        jornada_cerrada = self._persistencia.ejecutar_escritura(_operacion_cerrar)

        if jornada_cerrada.tiene_diferencias:
            detalle_dif = ", ".join(
                f"{a.medio_pago.value}: esperado={a.monto_esperado}, contado={a.monto_contado}, dif={a.diferencia}"
                for a in jornada_cerrada.arqueos
                if a.diferencia != _CERO
            )
            logger.warning(
                "Caja cerrada con diferencias en arqueo (CU 6.4 Extension 4a, jornada_id=%s, actor_id=%s): %s.",
                jornada_cerrada.id,
                actor_id,
                detalle_dif,
            )
        else:
            logger.info(
                "Caja cerrada sin diferencias (jornada_id=%s) por actor_id=%s.",
                jornada_cerrada.id,
                actor_id,
            )

        return jornada_cerrada

    def _verificar_sin_operacion_en_curso(
        self,
        *,
        operacion_en_curso: bool = False,
    ) -> None:
        """Verifica que no exista una venta o cambio en curso antes de permitir el cierre (CU 6.4 Extension 1a)."""
        if bool(operacion_en_curso) or self.hay_operacion_en_curso:
            logger.warning(
                "Rechazo de cierre de caja (CU 6.4 Extension 1a): hay una venta o cambio en curso."
            )
            raise ErrorOperacionEnCurso(
                "No se puede cerrar la caja mientras hay una venta o un cambio en curso. "
                "Complete o cancele la operacion antes de cerrar."
            )

    @staticmethod
    def _obtener_jornada_abierta_en_sesion(
        sesion: Session,
        *,
        bloquear: bool = False,
    ) -> JornadaCaja | None:
        """Busca la unica jornada de caja abierta dentro de la sesion provista."""
        if bloquear:
            consulta_bloqueo = select(JornadaCaja).where(
                JornadaCaja.abierta.is_(True)
            ).with_for_update()
            return sesion.scalars(consulta_bloqueo).first()
        consulta = (
            select(JornadaCaja)
            .options(joinedload(JornadaCaja.arqueos))
            .where(JornadaCaja.abierta.is_(True))
        )
        return sesion.scalars(consulta).unique().first()

    @classmethod
    def _exigir_jornada_abierta_en_sesion(
        cls,
        sesion: Session,
        *,
        bloquear: bool = False,
    ) -> JornadaCaja:
        """Obtiene la jornada abierta en la sesion o lanza ErrorCajaCerrada."""
        jornada = cls._obtener_jornada_abierta_en_sesion(
            sesion, bloquear=bloquear
        )
        if jornada is None:
            logger.warning(
                "Operacion de caja rechazada: no existe una jornada de caja abierta."
            )
            raise ErrorCajaCerrada(
                "No hay una caja abierta. Debe abrir la caja antes de realizar esta operacion."
            )
        return jornada

    @staticmethod
    def _calcular_esperado_en_sesion(
        sesion: Session,
        jornada: JornadaCaja,
    ) -> dict[MedioPago, Decimal]:
        """Calcula el monto esperado por medio de pago para la jornada indicada (CU 6.4 paso 2).

        Reglas aplicadas:
        - Efectivo: suma ``monto_inicial_efectivo`` mas todos los pagos en efectivo de las ventas
          originadas en la jornada actual (tanto ``completada`` como ``anulada``), ya que al anular
          una venta no se devuelve efectivo (CU 6.10). Las anulaciones de ventas en efectivo de
          jornadas anteriores tampoco restan del efectivo fisico esperado.
        - Medios electronicos (debito, credito_1_pago, credito_cuotas, qr, transferencia):
          suman los pagos de las ventas originadas en la jornada actual y restan los pagos de las
          ventas anuladas en la jornada actual (``jornada_anulacion_id == jornada.id``).
        """
        esperado: dict[MedioPago, Decimal] = {
            medio: _CERO for medio in MEDIOS_PAGO_ARQUEO_BASE
        }
        esperado[MedioPago.EFECTIVO] = jornada.monto_inicial_efectivo.quantize(
            _CUANTIZACION_MONEDA
        )

        # 1. Pagos de ventas y cambios originados en la jornada actual (completadas o anuladas)
        consulta_pagos_jornada = (
            select(Pago.medio_pago, Pago.importe)
            .join(Venta, Pago.venta_id == Venta.id)
            .where(Venta.jornada_id == jornada.id)
        )
        for medio_str, importe in sesion.execute(consulta_pagos_jornada).all():
            medio = MedioPago.desde_valor(medio_str)
            importe_cuantizado = importe.quantize(_CUANTIZACION_MONEDA)
            esperado[medio] = esperado.get(medio, _CERO) + importe_cuantizado

        # 2. Anulaciones registradas en la jornada actual (misma jornada o jornadas cerradas previas)
        consulta_pagos_anulados = (
            select(Pago.medio_pago, Pago.importe)
            .join(Venta, Pago.venta_id == Venta.id)
            .where(
                Venta.estado == "anulada",
                Venta.jornada_anulacion_id == jornada.id,
            )
        )
        for medio_str, importe in sesion.execute(consulta_pagos_anulados).all():
            medio = MedioPago.desde_valor(medio_str)
            if medio == MedioPago.EFECTIVO:
                # No se devuelve efectivo al anular (CU 6.10): el efectivo de ventas de esta
                # jornada permanece en caja y el de jornadas cerradas no retira billetes.
                continue
            importe_cuantizado = importe.quantize(_CUANTIZACION_MONEDA)
            esperado[medio] = esperado.get(medio, _CERO) - importe_cuantizado

        medios_ordenados = sorted(
            esperado.keys(),
            key=lambda m: _ORDEN_MEDIOS_PAGO.get(m, 999),
        )
        return {
            medio: esperado[medio].quantize(_CUANTIZACION_MONEDA)
            for medio in medios_ordenados
        }

    @classmethod
    def _construir_resumen_arqueo(
        cls,
        sesion: Session,
        jornada: JornadaCaja,
        contados_limpios: dict[MedioPago, Decimal],
    ) -> ResumenArqueoCaja:
        """Construye el resumen de arqueo combinando montos esperados y montos contados."""
        esperados = cls._calcular_esperado_en_sesion(sesion, jornada)

        todos_los_medios = sorted(
            set(esperados.keys()) | set(contados_limpios.keys()),
            key=lambda m: _ORDEN_MEDIOS_PAGO.get(m, 999),
        )

        renglones: list[DatosArqueoMedioPago] = []
        total_esperado = _CERO
        total_contado = _CERO

        for medio in todos_los_medios:
            monto_esperado = esperados.get(medio, _CERO).quantize(_CUANTIZACION_MONEDA)
            monto_contado = contados_limpios.get(medio, _CERO).quantize(
                _CUANTIZACION_MONEDA
            )
            diferencia = (monto_contado - monto_esperado).quantize(
                _CUANTIZACION_MONEDA
            )
            total_esperado = (total_esperado + monto_esperado).quantize(
                _CUANTIZACION_MONEDA
            )
            total_contado = (total_contado + monto_contado).quantize(
                _CUANTIZACION_MONEDA
            )
            renglones.append(
                DatosArqueoMedioPago(
                    id=None,
                    medio_pago=medio,
                    monto_esperado=monto_esperado,
                    monto_contado=monto_contado,
                    diferencia=diferencia,
                )
            )

        diferencia_total = (total_contado - total_esperado).quantize(
            _CUANTIZACION_MONEDA
        )
        tiene_diferencias = any(r.diferencia != _CERO for r in renglones)

        return ResumenArqueoCaja(
            jornada_id=jornada.id,
            arqueos=tuple(renglones),
            tiene_diferencias=tiene_diferencias,
            total_esperado=total_esperado,
            total_contado=total_contado,
            diferencia_total=diferencia_total,
        )
