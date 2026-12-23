"""Crea la tabla singleton datos_negocio para persistir datos comerciales en la base de datos.

Revision ID: 0003_datos_negocio
Revises: 0002_datos_receptor_comprobante
Create Date: 2026-12-23 11:00:00
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0003_datos_negocio"
down_revision: str | None = "0002_datos_receptor_comprobante"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Crea la tabla singleton datos_negocio (id=1)."""
    op.create_table(
        "datos_negocio",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("nombre_comercio", sa.String(length=120), nullable=False),
        sa.Column("razon_social", sa.String(length=160), nullable=False),
        sa.Column("cuit", sa.String(length=20), nullable=False),
        sa.Column("ingresos_brutos", sa.String(length=60), nullable=False),
        sa.Column("inicio_actividades", sa.String(length=20), nullable=False),
        sa.Column("domicilio", sa.String(length=255), nullable=False),
        sa.Column("condicion_iva", sa.String(length=60), nullable=False),
        sa.Column("leyenda_pie", sa.String(length=255), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_datos_negocio_singleton"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Elimina la tabla datos_negocio."""
    op.drop_table("datos_negocio")
