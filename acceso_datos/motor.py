"""Proveedores de conexion a PostgreSQL local y en la nube (Supabase)."""

import logging

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from acceso_datos.protocolo import BaseDeDatosLocal, BaseDeDatosNube
from configuracion import Configuracion, ModoBaseDatos

logger = logging.getLogger("indumentaria.acceso_datos.motor")


class _ProveedorBaseDatos:
    """Implementacion base para administrar un motor SQLAlchemy y su fabrica de sesiones."""

    def __init__(self, url_bd: str, nombre_origen: str) -> None:
        if not url_bd or not url_bd.strip():
            raise ValueError(
                f"La URL de conexion para '{nombre_origen}' no puede estar vacia."
            )
        self._nombre_origen = nombre_origen
        connect_args: dict[str, object] = {}
        if url_bd.strip().lower().startswith("postgresql"):
            connect_args = {
                "connect_timeout": 5,
                "options": "-c lock_timeout=5000",
            }
        self._motor: Engine = create_engine(
            url_bd,
            pool_pre_ping=True,
            future=True,
            connect_args=connect_args,
        )
        self._fabrica_sesiones = sessionmaker(
            bind=self._motor,
            autoflush=False,
            expire_on_commit=False,
            class_=Session,
        )

    @property
    def motor(self) -> Engine:
        """Devuelve el motor SQLAlchemy configurado."""
        return self._motor

    def crear_sesion(self) -> Session:
        """Crea y devuelve una nueva sesion ORM."""
        return self._fabrica_sesiones()

    def verificar_conexion(self) -> bool:
        """Ejecuta una consulta minima para comprobar la conectividad con PostgreSQL."""
        try:
            with self._motor.connect() as conexion:
                conexion.execute(text("SELECT 1"))
            return True
        except SQLAlchemyError as exc:
            logger.warning(
                "Fallo la verificacion de conexion en %s: %s",
                self._nombre_origen,
                exc,
            )
            return False

    def cerrar(self) -> None:
        """Libera el pool de conexiones del motor."""
        self._motor.dispose()


class ProveedorBaseDatosLocal(_ProveedorBaseDatos):
    """Proveedor concreto de la interfaz requerida BaseDeDatosLocal."""

    def __init__(self, url_bd_local: str) -> None:
        super().__init__(url_bd=url_bd_local, nombre_origen="BaseDeDatosLocal")


class ProveedorBaseDatosNube(_ProveedorBaseDatos):
    """Proveedor concreto de la interfaz requerida BaseDeDatosNube (Supabase)."""

    def __init__(self, url_bd_nube: str) -> None:
        super().__init__(url_bd=url_bd_nube, nombre_origen="BaseDeDatosNube")


def crear_proveedores_desde_configuracion(
    configuracion: Configuracion,
) -> tuple[BaseDeDatosLocal, BaseDeDatosNube | None]:
    """Construye los proveedores de base de datos a partir de Configuracion."""
    bd_local = ProveedorBaseDatosLocal(configuracion.url_bd_local)
    bd_nube: BaseDeDatosNube | None = None

    if configuracion.modo_bd == ModoBaseDatos.NUBE:
        if not configuracion.url_bd_nube:
            raise ValueError(
                "El modo 'nube' requiere que 'url_bd_nube' este definida en la configuracion."
            )
        bd_nube = ProveedorBaseDatosNube(configuracion.url_bd_nube)

    return bd_local, bd_nube
