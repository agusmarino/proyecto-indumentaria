"""Agrega tipo y numero de documento del receptor en comprobantes (RG 4892/2020 y RG 1415).

Revision ID: 0002_datos_receptor_comprobante
Revises: 0001_esquema_inicial
Create Date: 2026-12-22 19:00:00
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0002_datos_receptor_comprobante"
down_revision: str | None = "0001_esquema_inicial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Agrega columnas opcionales de documento del receptor a la tabla comprobantes."""
    op.add_column(
        "comprobantes",
        sa.Column("doc_tipo_receptor", sa.Integer(), nullable=True),
    )
    op.add_column(
        "comprobantes",
        sa.Column("doc_nro_receptor", sa.BigInteger(), nullable=True),
    )


def downgrade() -> None:
    """Elimina las columnas de documento del receptor de la tabla comprobantes."""
    op.drop_column("comprobantes", "doc_nro_receptor")
    op.drop_column("comprobantes", "doc_tipo_receptor")
