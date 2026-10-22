"""Esquema inicial completo derivado de los casos de uso y cola de sincronizacion.

Revision ID: 0001_esquema_inicial
Revises: None
Create Date: 2026-10-16 01:15:00
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_esquema_inicial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Crea todas las tablas del sistema de gestion de indumentaria."""
    op.create_table(
        "usuarios",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("identificador", sa.String(length=50), nullable=False),
        sa.Column("nombre", sa.String(length=120), nullable=False),
        sa.Column("clave_hash", sa.String(length=255), nullable=False),
        sa.Column("rol", sa.String(length=20), nullable=False),
        sa.Column("activo", sa.Boolean(), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "rol IN ('administrador', 'vendedor')", name="ck_usuarios_rol_valido"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("identificador"),
    )

    op.create_table(
        "productos",
        sa.Column("codigo", sa.String(length=64), nullable=False),
        sa.Column("nombre", sa.String(length=200), nullable=False),
        sa.Column("categoria", sa.String(length=100), nullable=False),
        sa.Column("talle", sa.String(length=30), nullable=False),
        sa.Column("precio_compra", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("precio_venta", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("activo", sa.Boolean(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "precio_compra >= 0", name="ck_productos_precio_compra_no_negativo"
        ),
        sa.CheckConstraint(
            "precio_venta >= 0", name="ck_productos_precio_venta_no_negativo"
        ),
        sa.PrimaryKeyConstraint("codigo"),
    )

    op.create_table(
        "stock",
        sa.Column("codigo_producto", sa.String(length=64), nullable=False),
        sa.Column("cantidad", sa.Integer(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("cantidad >= 0", name="ck_stock_cantidad_no_negativa"),
        sa.ForeignKeyConstraint(
            ["codigo_producto"], ["productos.codigo"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("codigo_producto"),
    )

    op.create_table(
        "recepciones",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("proveedor", sa.String(length=120), nullable=False),
        sa.Column("numero_boleta", sa.String(length=60), nullable=False),
        sa.Column("fecha_boleta", sa.Date(), nullable=False),
        sa.Column("usuario_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "items_recepcion",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recepcion_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("codigo_producto", sa.String(length=64), nullable=False),
        sa.Column("cantidad", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "cantidad > 0", name="ck_items_recepcion_cantidad_positiva"
        ),
        sa.ForeignKeyConstraint(
            ["codigo_producto"], ["productos.codigo"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["recepcion_id"], ["recepciones.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "ajustes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("codigo_producto", sa.String(length=64), nullable=False),
        sa.Column("cantidad_anterior", sa.Integer(), nullable=False),
        sa.Column("cantidad_nueva", sa.Integer(), nullable=False),
        sa.Column("motivo", sa.String(length=255), nullable=False),
        sa.Column("es_carga_inicial", sa.Boolean(), nullable=False),
        sa.Column("usuario_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "cantidad_nueva >= 0", name="ck_ajustes_cantidad_nueva_no_negativa"
        ),
        sa.ForeignKeyConstraint(
            ["codigo_producto"], ["productos.codigo"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "jornadas_caja",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("fecha_apertura", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fecha_cierre", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "monto_inicial_efectivo",
            sa.Numeric(precision=12, scale=2),
            nullable=False,
        ),
        sa.Column("usuario_apertura_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("usuario_cierre_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("abierta", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "monto_inicial_efectivo >= 0",
            name="ck_jornadas_caja_monto_inicial_no_negativo",
        ),
        sa.ForeignKeyConstraint(
            ["usuario_apertura_id"], ["usuarios.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["usuario_cierre_id"], ["usuarios.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "arqueos_caja",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("jornada_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("medio_pago", sa.String(length=40), nullable=False),
        sa.Column("monto_esperado", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("monto_contado", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("diferencia", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.ForeignKeyConstraint(
            ["jornada_id"], ["jornadas_caja.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "promociones",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("nombre", sa.String(length=120), nullable=False),
        sa.Column("medio_pago", sa.String(length=40), nullable=False),
        sa.Column("cuotas", sa.Integer(), nullable=False),
        sa.Column(
            "porcentaje_recargo", sa.Numeric(precision=6, scale=2), nullable=False
        ),
        sa.Column("fecha_limite", sa.Date(), nullable=True),
        sa.Column("activa", sa.Boolean(), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "cuotas IN (2, 3, 4, 6)", name="ck_promociones_cuotas_validas"
        ),
        sa.CheckConstraint(
            "porcentaje_recargo >= 0",
            name="ck_promociones_porcentaje_recargo_no_negativo",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "ventas",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("jornada_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("usuario_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("fecha_hora", sa.DateTime(timezone=True), nullable=False),
        sa.Column("subtotal", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("recargo_total", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("total", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("es_cambio", sa.Boolean(), nullable=False),
        sa.Column("venta_origen_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("codigo_prenda_devuelta", sa.String(length=64), nullable=True),
        sa.Column(
            "saldo_a_favor_aplicado",
            sa.Numeric(precision=12, scale=2),
            nullable=False,
        ),
        sa.Column("anulada_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("anulada_por_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("jornada_anulacion_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "estado IN ('completada', 'anulada')", name="ck_ventas_estado_valido"
        ),
        sa.ForeignKeyConstraint(
            ["anulada_por_id"], ["usuarios.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["codigo_prenda_devuelta"], ["productos.codigo"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["jornada_anulacion_id"], ["jornadas_caja.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["jornada_id"], ["jornadas_caja.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["venta_origen_id"], ["ventas.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "items_venta",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("venta_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("codigo_producto", sa.String(length=64), nullable=False),
        sa.Column("cantidad", sa.Integer(), nullable=False),
        sa.Column("precio_unitario", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("devuelto", sa.Boolean(), nullable=False),
        sa.CheckConstraint("cantidad > 0", name="ck_items_venta_cantidad_positiva"),
        sa.ForeignKeyConstraint(
            ["codigo_producto"], ["productos.codigo"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["venta_id"], ["ventas.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "pagos",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("venta_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("medio_pago", sa.String(length=40), nullable=False),
        sa.Column("cuotas", sa.Integer(), nullable=False),
        sa.Column("promocion_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("recargo", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("importe", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.CheckConstraint("importe > 0", name="ck_pagos_importe_positivo"),
        sa.ForeignKeyConstraint(
            ["promocion_id"], ["promociones.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["venta_id"], ["ventas.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "comprobantes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("venta_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tipo_comprobante", sa.String(length=30), nullable=False),
        sa.Column("punto_venta", sa.Integer(), nullable=True),
        sa.Column("numero_comprobante", sa.Integer(), nullable=False),
        sa.Column("cae", sa.String(length=30), nullable=True),
        sa.Column("vencimiento_cae", sa.Date(), nullable=True),
        sa.Column("importe_total", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "comprobante_asociado_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("emitido_en", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "tipo_comprobante IN ('factura_b', 'nota_credito_b', 'ticket_no_fiscal')",
            name="ck_comprobantes_tipo_valido",
        ),
        sa.CheckConstraint(
            "(tipo_comprobante = 'ticket_no_fiscal') OR (cae IS NOT NULL AND cae <> '')",
            name="ck_comprobantes_fiscales_requieren_cae",
        ),
        sa.ForeignKeyConstraint(
            ["comprobante_asociado_id"], ["comprobantes.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["venta_id"], ["ventas.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "cola_sincronizacion",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "orden",
            sa.BigInteger(),
            sa.Identity(always=True),
            nullable=False,
        ),
        sa.Column("tabla", sa.String(length=60), nullable=False),
        sa.Column("clave_primaria", sa.String(length=100), nullable=False),
        sa.Column("datos_json", sa.Text(), nullable=False),
        sa.Column("sincronizado", sa.Boolean(), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sincronizado_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ultimo_error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("orden"),
    )


def downgrade() -> None:
    """Elimina todas las tablas en orden inverso de dependencias."""
    op.drop_table("cola_sincronizacion")
    op.drop_table("comprobantes")
    op.drop_table("pagos")
    op.drop_table("items_venta")
    op.drop_table("ventas")
    op.drop_table("promociones")
    op.drop_table("arqueos_caja")
    op.drop_table("jornadas_caja")
    op.drop_table("ajustes")
    op.drop_table("items_recepcion")
    op.drop_table("recepciones")
    op.drop_table("stock")
    op.drop_table("productos")
    op.drop_table("usuarios")
