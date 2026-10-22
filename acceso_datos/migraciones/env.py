"""Entorno de ejecucion de migraciones para Alembic."""

from alembic import context
from sqlalchemy import engine_from_config, pool

from acceso_datos.modelos import Base
from configuracion import cargar_configuracion

config = context.config
target_metadata = Base.metadata


def _obtener_url_bd() -> str:
    """Obtiene la URL de base de datos desde la configuracion de Alembic o desde Configuracion."""
    url_config = config.get_main_option("sqlalchemy.url")
    if url_config:
        return url_config
    ajustes = cargar_configuracion()
    return ajustes.url_bd_local


def run_migrations_offline() -> None:
    """Ejecuta migraciones en modo offline."""
    url = _obtener_url_bd()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Ejecuta migraciones en modo online usando un motor SQLAlchemy."""
    seccion = config.get_section(config.config_ini_section, {})
    seccion["sqlalchemy.url"] = _obtener_url_bd()

    connectable = engine_from_config(
        seccion,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
