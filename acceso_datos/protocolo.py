"""Protocolos del componente de Acceso a datos (Tabla 2.3)."""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from typing import Any, Protocol, TypeVar, runtime_checkable

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from configuracion import ModoBaseDatos

T = TypeVar("T")


@runtime_checkable
class BaseDeDatosLocal(Protocol):
    """Interfaz requerida por Acceso a datos para PostgreSQL local."""

    @property
    def motor(self) -> Engine:
        """Devuelve el motor SQLAlchemy conectado a la base local."""
        ...

    def crear_sesion(self) -> Session:
        """Crea y devuelve una nueva sesion de SQLAlchemy para la base local."""
        ...

    def verificar_conexion(self) -> bool:
        """Verifica si la base de datos local responde correctamente."""
        ...

    def cerrar(self) -> None:
        """Libera los recursos de conexion de la base local."""
        ...


@runtime_checkable
class BaseDeDatosNube(Protocol):
    """Interfaz requerida por Acceso a datos para PostgreSQL en Supabase (modo nube)."""

    @property
    def motor(self) -> Engine:
        """Devuelve el motor SQLAlchemy conectado a la base en la nube."""
        ...

    def crear_sesion(self) -> Session:
        """Crea y devuelve una nueva sesion de SQLAlchemy para la base en la nube."""
        ...

    def verificar_conexion(self) -> bool:
        """Verifica si la base de datos en la nube responde correctamente."""
        ...

    def cerrar(self) -> None:
        """Libera los recursos de conexion de la base en la nube."""
        ...


@runtime_checkable
class Persistencia(Protocol):
    """Interfaz provista por Acceso a datos y requerida por las partes de la Logica."""

    @property
    def modo(self) -> ModoBaseDatos:
        """Modo de operacion configurado (LOCAL o NUBE)."""
        ...

    def sesion_lectura(self) -> AbstractContextManager[Session]:
        """Provee un contexto de sesion de solo lectura segun el modo configurado."""
        ...

    def ejecutar_escritura(self, operacion: Callable[[Session], T]) -> T:
        """Ejecuta una operacion de escritura aplicando doble escritura o cola offline en modo nube."""
        ...

    def guardar_entidades(self, entidades: Sequence[Any]) -> None:
        """Persiste una secuencia de entidades ORM en las bases correspondientes segun el modo."""
        ...

    def sincronizar_pendientes(self) -> int:
        """Reproduce en la base nube las operaciones pendientes de la cola local. Devuelve cantidad sincronizada."""
        ...
