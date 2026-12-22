"""Implementacion de la interfaz Persistencia con soporte para modo local, modo nube y cola offline."""

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import json
import logging
from typing import Any, TypeVar
from uuid import UUID

from sqlalchemy import event, func, inspect, select, text
from sqlalchemy.exc import InterfaceError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from acceso_datos.modelos import Base, ColaSincronizacion, Usuario, ahora_buenos_aires
from acceso_datos.protocolo import BaseDeDatosLocal, BaseDeDatosNube
from configuracion import ModoBaseDatos

logger = logging.getLogger("indumentaria.acceso_datos.persistencia")

T = TypeVar("T")

_ORDEN_TABLAS: dict[str, int] = {
    tabla.name: indice
    for indice, tabla in enumerate(Base.metadata.sorted_tables)
}

_MODELOS_POR_TABLA: dict[str, type[Base]] = {
    subclase.__tablename__: subclase
    for subclase in Base.__subclasses__()
    if hasattr(subclase, "__tablename__")
}


@dataclass(frozen=True)
class _InstantaneaEntidad:
    """Estado serializable de una entidad ORM modificada o eliminada en una sesion."""

    tabla: str
    clave_primaria: str
    operacion: str  # 'UPSERT' o 'DELETE'
    datos_json: str


def _codificar_valor(valor: Any) -> Any:
    """Convierte tipos de dominio (UUID, Decimal, datetime, date) a estructuras JSON."""
    if isinstance(valor, UUID):
        return {"__tipo__": "uuid", "valor": str(valor)}
    if isinstance(valor, Decimal):
        return {"__tipo__": "decimal", "valor": str(valor)}
    if isinstance(valor, datetime):
        return {"__tipo__": "datetime", "valor": valor.isoformat()}
    if isinstance(valor, date):
        return {"__tipo__": "date", "valor": valor.isoformat()}
    return valor


def _decodificar_valor(valor: Any) -> Any:
    """Reconstruye tipos de dominio a partir de la estructura JSON serializada."""
    if isinstance(valor, dict) and "__tipo__" in valor:
        tipo = valor["__tipo__"]
        contenido = valor["valor"]
        if tipo == "uuid":
            return UUID(contenido)
        if tipo == "decimal":
            return Decimal(contenido)
        if tipo == "datetime":
            return datetime.fromisoformat(contenido)
        if tipo == "date":
            return date.fromisoformat(contenido)
    return valor


def _extraer_instantanea(entidad: Base, operacion: str) -> _InstantaneaEntidad:
    """Extrae los valores de las columnas de una entidad ORM tras el flush."""
    inspector_entidad = inspect(entidad)
    mapper = inspector_entidad.mapper
    nombre_tabla = str(entidad.__tablename__)

    datos_columnas: dict[str, Any] = {}
    for atributo_col in mapper.column_attrs:
        clave = atributo_col.key
        datos_columnas[clave] = _codificar_valor(getattr(entidad, clave))

    valores_pk = [
        str(getattr(entidad, col.name)) for col in mapper.primary_key
    ]
    clave_primaria = ":".join(valores_pk)

    payload = {
        "operacion": operacion,
        "columnas": datos_columnas,
    }
    return _InstantaneaEntidad(
        tabla=nombre_tabla,
        clave_primaria=clave_primaria,
        operacion=operacion,
        datos_json=json.dumps(payload, ensure_ascii=False, sort_keys=True),
    )


def _ordenar_instantaneas(
    instantaneas: list[_InstantaneaEntidad],
) -> list[_InstantaneaEntidad]:
    """Ordena las instantaneas respetando las dependencias de claves foraneas."""
    upserts = [i for i in instantaneas if i.operacion != "DELETE"]
    deletes = [i for i in instantaneas if i.operacion == "DELETE"]

    upserts.sort(key=lambda item: _ORDEN_TABLAS.get(item.tabla, 999))
    deletes.sort(key=lambda item: _ORDEN_TABLAS.get(item.tabla, 999), reverse=True)
    return upserts + deletes


def _aplicar_instantanea_en_sesion(
    sesion: Session,
    tabla: str,
    datos_json: str,
) -> None:
    """Reproduce una instantanea serializada dentro de la sesion destino."""
    clase_modelo = _MODELOS_POR_TABLA.get(tabla)
    if clase_modelo is None:
        raise ValueError(f"No se encontro un modelo ORM para la tabla '{tabla}'.")

    payload = json.loads(datos_json)
    operacion = payload.get("operacion", "UPSERT")
    columnas_raw: dict[str, Any] = payload["columnas"]
    columnas = {k: _decodificar_valor(v) for k, v in columnas_raw.items()}

    mapper = inspect(clase_modelo)
    if operacion == "DELETE":
        identificador_pk = tuple(columnas[col.name] for col in mapper.primary_key)
        existente = sesion.get(
            clase_modelo,
            identificador_pk[0] if len(identificador_pk) == 1 else identificador_pk,
        )
        if existente is not None:
            sesion.delete(existente)
    else:
        instancia = clase_modelo(**columnas)
        sesion.merge(instancia)


class _RastreadorSesion:
    """Captura las entidades creadas, modificadas o eliminadas durante los flushes de una sesion."""

    def __init__(self, sesion: Session) -> None:
        self._sesion = sesion
        self._upserts: dict[tuple[str, str], Base] = {}
        self._deletes: dict[tuple[str, str], _InstantaneaEntidad] = {}
        event.listen(sesion, "after_flush", self._al_hacer_flush)

    def _al_hacer_flush(self, sesion: Session, _contexto: Any) -> None:
        for obj in list(sesion.new) + list(sesion.dirty):
            if isinstance(obj, Base) and obj.__tablename__ != "cola_sincronizacion":
                inst = _extraer_instantanea(obj, "UPSERT")
                clave = (inst.tabla, inst.clave_primaria)
                self._deletes.pop(clave, None)
                self._upserts[clave] = obj

        for obj in list(sesion.deleted):
            if isinstance(obj, Base) and obj.__tablename__ != "cola_sincronizacion":
                inst = _extraer_instantanea(obj, "DELETE")
                clave = (inst.tabla, inst.clave_primaria)
                self._upserts.pop(clave, None)
                self._deletes[clave] = inst

    def cerrar_y_obtener_instantaneas(self) -> list[_InstantaneaEntidad]:
        """Desuscribe el listener y devuelve las instantaneas consolidadas en orden topologico."""
        event.remove(self._sesion, "after_flush", self._al_hacer_flush)
        resultado: list[_InstantaneaEntidad] = [
            _extraer_instantanea(obj, "UPSERT") for obj in self._upserts.values()
        ]
        resultado.extend(self._deletes.values())
        return _ordenar_instantaneas(resultado)


_COLUMNAS_FK_USUARIO: tuple[tuple[str, str], ...] = (
    ("recepciones", "usuario_id"),
    ("ajustes", "usuario_id"),
    ("jornadas_caja", "usuario_apertura_id"),
    ("jornadas_caja", "usuario_cierre_id"),
    ("ventas", "usuario_id"),
    ("ventas", "anulada_por_id"),
)


def _reasignar_id_usuario_local(
    sesion_local: Session,
    *,
    id_anterior: UUID,
    usuario_nube: Usuario,
) -> None:
    """Migra un usuario local al UUID de la nube actualizando referencias FK sin violar RESTRICT."""
    identificador_tmp = f"__sync_{usuario_nube.id.hex[:24]}"
    sesion_local.execute(
        text("UPDATE usuarios SET identificador = :ident_tmp WHERE id = :id_ant"),
        {"ident_tmp": identificador_tmp, "id_ant": id_anterior},
    )
    sesion_local.add(
        Usuario(
            id=usuario_nube.id,
            identificador=usuario_nube.identificador,
            nombre=usuario_nube.nombre,
            clave_hash=usuario_nube.clave_hash,
            rol=usuario_nube.rol,
            activo=usuario_nube.activo,
            creado_en=usuario_nube.creado_en,
        )
    )
    sesion_local.flush()

    for tabla, columna in _COLUMNAS_FK_USUARIO:
        sesion_local.execute(
            text(f"UPDATE {tabla} SET {columna} = :nuevo_id WHERE {columna} = :id_ant"),
            {"nuevo_id": usuario_nube.id, "id_ant": id_anterior},
        )

    sesion_local.execute(
        text("DELETE FROM usuarios WHERE id = :id_ant"),
        {"id_ant": id_anterior},
    )


def sincronizar_usuarios_base_nube(
    bd_local: BaseDeDatosLocal,
    bd_nube: BaseDeDatosNube,
) -> int:
    """Asegura que los usuarios existentes en la base nube existan en la base local con identicos IDs.

    Esto previene fallos de integridad referencial (ForeignKeyViolation) al replicar
    jornadas de caja, arqueos o ventas confirmadas por usuarios autenticados en la nube.
    """
    if not bd_nube.verificar_conexion() or not bd_local.verificar_conexion():
        return 0

    with bd_nube.crear_sesion() as s_nube:
        usuarios_nube = list(s_nube.scalars(select(Usuario)).all())

    if not usuarios_nube:
        return 0

    sincronizados = 0
    with bd_local.crear_sesion() as s_local:
        for u in usuarios_nube:
            existente = s_local.scalar(
                select(Usuario).where(Usuario.identificador == u.identificador)
            )
            if existente is not None:
                if existente.id != u.id:
                    _reasignar_id_usuario_local(
                        s_local,
                        id_anterior=existente.id,
                        usuario_nube=u,
                    )
                    sincronizados += 1
                elif (
                    existente.nombre != u.nombre
                    or existente.clave_hash != u.clave_hash
                    or existente.rol != u.rol
                    or existente.activo != u.activo
                ):
                    existente.nombre = u.nombre
                    existente.clave_hash = u.clave_hash
                    existente.rol = u.rol
                    existente.activo = u.activo
                    sincronizados += 1
            else:
                existente_por_id = s_local.get(Usuario, u.id)
                if existente_por_id is not None:
                    existente_por_id.identificador = u.identificador
                    existente_por_id.nombre = u.nombre
                    existente_por_id.clave_hash = u.clave_hash
                    existente_por_id.rol = u.rol
                    existente_por_id.activo = u.activo
                else:
                    s_local.add(
                        Usuario(
                            id=u.id,
                            identificador=u.identificador,
                            nombre=u.nombre,
                            clave_hash=u.clave_hash,
                            rol=u.rol,
                            activo=u.activo,
                            creado_en=u.creado_en,
                        )
                    )
                sincronizados += 1
        s_local.commit()
    return sincronizados


@dataclass(frozen=True)
class EstadoSincronizacion:
    """Resumen en tiempo real del estado de la persistencia y la cola offline."""

    modo: ModoBaseDatos
    nube_conectada: bool | None
    pendientes_cola: int
    pendientes_replica_local: int


class ServicioPersistencia:
    """Implementacion del componente Acceso a datos que provee la interfaz Persistencia."""

    def __init__(
        self,
        modo: ModoBaseDatos,
        bd_local: BaseDeDatosLocal,
        bd_nube: BaseDeDatosNube | None = None,
    ) -> None:
        if modo == ModoBaseDatos.NUBE and bd_nube is None:
            raise ValueError(
                "En modo 'nube' se requiere proveer una instancia de BaseDeDatosNube."
            )
        self._modo = modo
        self._bd_local = bd_local
        self._bd_nube = bd_nube
        self._pendientes_replica_local: list[_InstantaneaEntidad] = []

    @property
    def modo(self) -> ModoBaseDatos:
        """Modo de operacion configurado (LOCAL o NUBE)."""
        return self._modo

    @property
    def tiene_replica_local_pendiente(self) -> bool:
        """Indica si quedaron instantaneas confirmadas en la nube pendientes de replicar en local."""
        return bool(self._pendientes_replica_local)

    def contar_pendientes_cola(self) -> int:
        """Devuelve la cantidad de operaciones locales pendientes de sincronizar hacia la nube."""
        try:
            with self._bd_local.crear_sesion() as sesion_local:
                cantidad = sesion_local.scalar(
                    select(func.count())
                    .select_from(ColaSincronizacion)
                    .where(ColaSincronizacion.sincronizado.is_(False))
                )
            return int(cantidad or 0)
        except Exception as exc:
            logger.debug("No se pudo contar la cola de sincronizacion: %s", exc)
            return 0

    def obtener_estado_sincronizacion(self) -> EstadoSincronizacion:
        """Devuelve el estado actual de conectividad nube y registros pendientes de sincronizacion."""
        pendientes_replica = len(self._pendientes_replica_local)
        if self._modo == ModoBaseDatos.LOCAL or self._bd_nube is None:
            return EstadoSincronizacion(
                modo=self._modo,
                nube_conectada=None,
                pendientes_cola=0,
                pendientes_replica_local=pendientes_replica,
            )

        nube_ok = self._bd_nube.verificar_conexion()
        pendientes_cola = self.contar_pendientes_cola()
        return EstadoSincronizacion(
            modo=self._modo,
            nube_conectada=nube_ok,
            pendientes_cola=pendientes_cola,
            pendientes_replica_local=pendientes_replica,
        )

    def reintentar_replica_local(self) -> bool:
        """Reintenta aplicar en BaseDeDatosLocal las instantaneas que fallaron previamente."""
        if not self._pendientes_replica_local:
            return True
        pendientes = list(self._pendientes_replica_local)
        self._pendientes_replica_local.clear()
        self._replicar_instantaneas_en_local(pendientes)
        return not self._pendientes_replica_local

    @contextmanager
    def sesion_lectura(self) -> Iterator[Session]:
        """Provee una sesion de lectura desde la base correspondiente al modo activo.

        En modo LOCAL lee de BaseDeDatosLocal.
        En modo NUBE lee de BaseDeDatosNube; si la nube no esta disponible,
        recurre automaticamente a BaseDeDatosLocal registrando una advertencia.
        """
        if self._modo == ModoBaseDatos.LOCAL:
            sesion = self._bd_local.crear_sesion()
            try:
                yield sesion
            finally:
                sesion.close()
            return

        assert self._bd_nube is not None
        if self._bd_nube.verificar_conexion():
            sesion_nube = self._bd_nube.crear_sesion()
            try:
                yield sesion_nube
            finally:
                sesion_nube.close()
        else:
            logger.warning(
                "BaseDeDatosNube no disponible para lectura; usando BaseDeDatosLocal como respaldo."
            )
            sesion_local = self._bd_local.crear_sesion()
            try:
                yield sesion_local
            finally:
                sesion_local.close()

    def ejecutar_escritura(self, operacion: Callable[[Session], T]) -> T:
        """Ejecuta una operacion de escritura segun las reglas del modo configurado.

        - En modo LOCAL: escribe unicamente en BaseDeDatosLocal.
        - En modo NUBE:
          1. Si hay pendientes previos y la nube responde, intenta sincronizarlos primero.
          2. Intenta escribir en BaseDeDatosNube y replicar en BaseDeDatosLocal.
          3. Si BaseDeDatosNube falla, escribe en BaseDeDatosLocal y encola las
             entidades modificadas en `cola_sincronizacion` para sincronizar luego.
        """
        if self._modo == ModoBaseDatos.LOCAL:
            return self._escribir_solo_local(operacion)

        return self._escribir_modo_nube(operacion)

    def guardar_entidades(self, entidades: Sequence[Any]) -> None:
        """Persiste una secuencia de entidades ORM aplicando las reglas del modo activo."""
        def _operacion_guardar(sesion: Session) -> None:
            for entidad in entidades:
                sesion.merge(entidad)

        self.ejecutar_escritura(_operacion_guardar)

    def sincronizar_pendientes(self) -> int:
        """Reproduce en BaseDeDatosNube los registros pendientes de `cola_sincronizacion`.

        Devuelve la cantidad de registros sincronizados con exito.
        """
        if self._modo != ModoBaseDatos.NUBE or self._bd_nube is None:
            return 0

        if not self._bd_nube.verificar_conexion():
            logger.warning(
                "No se puede sincronizar la cola pendiente: BaseDeDatosNube sin conexion."
            )
            return 0

        sesion_local = self._bd_local.crear_sesion()
        sesion_nube = self._bd_nube.crear_sesion()
        sincronizados = 0

        try:
            consulta = (
                select(ColaSincronizacion)
                .where(ColaSincronizacion.sincronizado.is_(False))
                .order_by(ColaSincronizacion.orden.asc())
            )
            pendientes = list(sesion_local.scalars(consulta).all())
            if not pendientes:
                return 0

            for indice, registro_cola in enumerate(pendientes, start=1):
                _aplicar_instantanea_en_sesion(
                    sesion=sesion_nube,
                    tabla=registro_cola.tabla,
                    datos_json=registro_cola.datos_json,
                )
                registro_cola.sincronizado = True
                registro_cola.sincronizado_en = ahora_buenos_aires()
                registro_cola.ultimo_error = None
                sincronizados += 1
                if indice % 200 == 0:
                    sesion_nube.flush()

            sesion_nube.flush()

            sesion_nube.commit()
            sesion_local.commit()
            logger.info(
                "Se sincronizaron %d operaciones pendientes hacia BaseDeDatosNube.",
                sincronizados,
            )
            return sincronizados
        except SQLAlchemyError as exc:
            sesion_nube.rollback()
            sesion_local.rollback()
            logger.error(
                "Error al sincronizar operaciones pendientes hacia BaseDeDatosNube: %s",
                exc,
            )
            return 0
        finally:
            sesion_nube.close()
            sesion_local.close()

    def _escribir_solo_local(self, operacion: Callable[[Session], T]) -> T:
        """Ejecuta una transaccion de escritura exclusivamente sobre BaseDeDatosLocal."""
        sesion = self._bd_local.crear_sesion()
        try:
            resultado = operacion(sesion)
            sesion.commit()
            return resultado
        except Exception:
            sesion.rollback()
            raise
        finally:
            sesion.close()

    def _escribir_modo_nube(self, operacion: Callable[[Session], T]) -> T:
        """Ejecuta doble escritura (nube + local) con fallback offline a cola local."""
        assert self._bd_nube is not None

        error_nube: str | None = None
        if self._bd_nube.verificar_conexion():
            # Primero intentamos vaciar la cola pendiente para mantener orden causal
            self.sincronizar_pendientes()

            sesion_nube = self._bd_nube.crear_sesion()
            rastreador_nube = _RastreadorSesion(sesion_nube)
            try:
                resultado = operacion(sesion_nube)
                sesion_nube.flush()
                instantaneas = rastreador_nube.cerrar_y_obtener_instantaneas()
                sesion_nube.commit()
            except (OperationalError, InterfaceError) as exc:
                error_nube = str(exc)
                with suppress(Exception):
                    rastreador_nube.cerrar_y_obtener_instantaneas()
                sesion_nube.rollback()
                sesion_nube.expunge_all()
                logger.warning(
                    "Fallo la escritura en BaseDeDatosNube; activando respaldo offline en BaseDeDatosLocal: %s",
                    exc,
                )
            except Exception:
                with suppress(Exception):
                    rastreador_nube.cerrar_y_obtener_instantaneas()
                sesion_nube.rollback()
                raise
            finally:
                sesion_nube.close()

            if error_nube is None:
                self._replicar_instantaneas_en_local(instantaneas)
                return resultado
        else:
            error_nube = "BaseDeDatosNube sin respuesta en verificar_conexion()"
            logger.warning(
                "BaseDeDatosNube inaccesible; guardando en BaseDeDatosLocal y encolando sincronizacion."
            )

        return self._escribir_local_con_cola(operacion, motivo_error=error_nube)

    def _aplicar_lote_en_local(
        self, lote: list[_InstantaneaEntidad]
    ) -> None:
        """Aplica un lote de instantaneas dentro de una transaccion en BaseDeDatosLocal."""
        sesion_local = self._bd_local.crear_sesion()
        try:
            for indice, inst in enumerate(lote, start=1):
                _aplicar_instantanea_en_sesion(
                    sesion=sesion_local,
                    tabla=inst.tabla,
                    datos_json=inst.datos_json,
                )
                if indice % 500 == 0:
                    sesion_local.flush()
            sesion_local.flush()
            sesion_local.commit()
        except Exception:
            sesion_local.rollback()
            raise
        finally:
            sesion_local.close()

    def _replicar_instantaneas_en_local(
        self, instantaneas: list[_InstantaneaEntidad]
    ) -> None:
        """Replica en BaseDeDatosLocal las instantaneas confirmadas en BaseDeDatosNube."""
        lote = [*self._pendientes_replica_local, *instantaneas]
        if not lote:
            return
        self._pendientes_replica_local.clear()

        try:
            self._aplicar_lote_en_local(lote)
        except Exception as exc:
            if (
                self._bd_nube is not None
                and "violates foreign key constraint" in str(exc).lower()
            ):
                with suppress(Exception):
                    sincronizar_usuarios_base_nube(self._bd_local, self._bd_nube)
                try:
                    self._aplicar_lote_en_local(lote)
                    logger.info(
                        "Replicacion hacia BaseDeDatosLocal recuperada tras sincronizar usuarios desde la nube."
                    )
                    return
                except Exception as exc_reintento:
                    exc = exc_reintento

            self._pendientes_replica_local.extend(lote)
            logger.error(
                "Fallo la replicacion inmediata hacia BaseDeDatosLocal (%s). "
                "La operacion principal en BaseDeDatosNube ya fue confirmada; "
                "quedaron %d instantanea(s) pendientes de reconciliacion local.",
                exc,
                len(self._pendientes_replica_local),
            )

    def _escribir_local_con_cola(
        self,
        operacion: Callable[[Session], T],
        motivo_error: str | None,
    ) -> T:
        """Escribe en BaseDeDatosLocal y registra las instantaneas en `cola_sincronizacion`."""
        sesion_local = self._bd_local.crear_sesion()
        rastreador_local = _RastreadorSesion(sesion_local)
        try:
            resultado = operacion(sesion_local)
            sesion_local.flush()
            instantaneas = rastreador_local.cerrar_y_obtener_instantaneas()

            for inst in instantaneas:
                item_cola = ColaSincronizacion(
                    tabla=inst.tabla,
                    clave_primaria=inst.clave_primaria,
                    datos_json=inst.datos_json,
                    sincronizado=False,
                    ultimo_error=motivo_error,
                )
                sesion_local.add(item_cola)

            sesion_local.commit()
            logger.info(
                "Escritura guardada en BaseDeDatosLocal con %d registro(s) en cola_sincronizacion.",
                len(instantaneas),
            )
            return resultado
        except Exception:
            with suppress(Exception):
                rastreador_local.cerrar_y_obtener_instantaneas()
            sesion_local.rollback()
            raise
        finally:
            sesion_local.close()
