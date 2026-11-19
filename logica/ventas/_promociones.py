"""Mixin de gestion de promociones en cuotas (CU 6.11) para ServicioVentas."""

from datetime import date
from decimal import Decimal
import logging
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from acceso_datos import Promocion
from logica.caja import MedioPago
from logica.usuarios import Permiso
from logica.ventas._base import _BaseServicioVentas
from logica.ventas._estado import ahora_buenos_aires, hoy_buenos_aires
from logica.ventas._validaciones import (
    a_datos_promocion,
    es_promocion_vigente,
    normalizar_nombre_promocion,
    validar_cuotas_promocion,
    validar_fecha_limite_promocion,
    validar_medio_pago_promocion,
    validar_porcentaje_recargo_promocion,
)
from logica.ventas.errores import (
    ErrorPromocionDuplicada,
    ErrorPromocionInvalida,
    ErrorPromocionNoEncontrada,
)
from logica.ventas.modelos import DatosPromocion

logger = logging.getLogger("indumentaria.logica.ventas")


class _PromocionesMixin(_BaseServicioVentas):
    """Operaciones CRUD y validacion de vigencia de promociones en cuotas (CU 6.11)."""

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

        hoy = hoy_buenos_aires()
        with self._persistencia.sesion_lectura() as sesion:
            consulta = select(Promocion).order_by(
                Promocion.cuotas.asc(),
                Promocion.nombre.asc(),
                Promocion.creado_en.desc(),
            )
            entidades = sesion.scalars(consulta).all()
            promociones = [a_datos_promocion(e, hoy=hoy) for e in entidades]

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
            return a_datos_promocion(entidad)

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
        hoy = hoy_buenos_aires()
        nombre_limpio = normalizar_nombre_promocion(nombre)
        medio_valido = validar_medio_pago_promocion(medio_pago)
        cuotas_validas = validar_cuotas_promocion(cuotas)
        recargo_valido = validar_porcentaje_recargo_promocion(porcentaje_recargo)
        fecha_valida = validar_fecha_limite_promocion(fecha_limite, hoy=hoy)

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
                creado_en=ahora_buenos_aires(),
            )
            sesion.add(entidad)
            sesion.flush()
            return a_datos_promocion(entidad, hoy=hoy)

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

        hoy = hoy_buenos_aires()
        nombre_nuevo = (
            normalizar_nombre_promocion(nombre) if nombre is not None else None
        )
        cuotas_nuevas = (
            validar_cuotas_promocion(cuotas) if cuotas is not None else None
        )
        recargo_nuevo = (
            validar_porcentaje_recargo_promocion(porcentaje_recargo)
            if porcentaje_recargo is not None
            else None
        )
        fecha_nueva = (
            validar_fecha_limite_promocion(fecha_limite, hoy=hoy)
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
            return a_datos_promocion(entidad, hoy=hoy)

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

        hoy = hoy_buenos_aires()

        def _operacion_desactivar(sesion: Session) -> DatosPromocion:
            entidad = sesion.get(Promocion, promocion_id)
            if entidad is None:
                raise ErrorPromocionNoEncontrada(
                    f"No existe una promocion registrada con id '{promocion_id}'."
                )
            entidad.activa = False
            sesion.flush()
            return a_datos_promocion(entidad, hoy=hoy)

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

        hoy = hoy_buenos_aires()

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
            return a_datos_promocion(entidad, hoy=hoy)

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
            if es_promocion_vigente(existente, hoy=hoy):
                raise ErrorPromocionDuplicada(
                    f"Ya existe una promocion activa y vigente con el nombre '{existente.nombre}' para {cuotas} cuotas."
                )
