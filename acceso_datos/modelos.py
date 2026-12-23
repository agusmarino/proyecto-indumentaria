"""Modelos ORM de SQLAlchemy para el esquema de la tienda de indumentaria."""

from datetime import date, datetime
from decimal import Decimal
import uuid
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from configuracion import ZONA_HORARIA


def ahora_buenos_aires() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Buenos Aires."""
    return datetime.now(tz=ZONA_HORARIA)


class Base(DeclarativeBase):
    """Clase base declarativa para todos los modelos de persistencia."""


class Usuario(Base):
    """Usuario del sistema con rol Administrador o Vendedor (CU 6.13)."""

    __tablename__ = "usuarios"
    __table_args__ = (
        CheckConstraint(
            "rol IN ('administrador', 'vendedor')",
            name="ck_usuarios_rol_valido",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    identificador: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    nombre: Mapped[str] = mapped_column(String(120), nullable=False)
    clave_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    rol: Mapped[str] = mapped_column(String(20), nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )


class Producto(Base):
    """Producto del catalogo identificado de forma unica por codigo (producto y talle) (CU 6.5, 6.6, 6.7)."""

    __tablename__ = "productos"
    __table_args__ = (
        CheckConstraint("precio_compra >= 0", name="ck_productos_precio_compra_no_negativo"),
        CheckConstraint("precio_venta >= 0", name="ck_productos_precio_venta_no_negativo"),
    )

    codigo: Mapped[str] = mapped_column(String(64), primary_key=True)
    nombre: Mapped[str] = mapped_column(String(200), nullable=False)
    categoria: Mapped[str] = mapped_column(String(100), nullable=False)
    talle: Mapped[str] = mapped_column(String(30), nullable=False)
    precio_compra: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    precio_venta: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )

    stock: Mapped["Stock | None"] = relationship(
        "Stock", back_populates="producto", uselist=False
    )


class Stock(Base):
    """Disponibilidad actual de unidades por codigo de producto (relacion 1 a 1 con productos)."""

    __tablename__ = "stock"
    __table_args__ = (
        CheckConstraint("cantidad >= 0", name="ck_stock_cantidad_no_negativa"),
    )

    codigo_producto: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("productos.codigo", ondelete="RESTRICT"),
        primary_key=True,
    )
    cantidad: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )

    producto: Mapped["Producto"] = relationship("Producto", back_populates="stock")


class Recepcion(Base):
    """Cabecera de recepcion de mercaderia por boleta de proveedor (CU 6.8)."""

    __tablename__ = "recepciones"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    proveedor: Mapped[str] = mapped_column(String(120), nullable=False)
    numero_boleta: Mapped[str] = mapped_column(String(60), nullable=False)
    fecha_boleta: Mapped[date] = mapped_column(Date, nullable=False)
    usuario_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )

    items: Mapped[list["ItemRecepcion"]] = relationship(
        "ItemRecepcion", back_populates="recepcion", cascade="all, delete-orphan"
    )


class ItemRecepcion(Base):
    """Renglon de una recepcion de mercaderia (CU 6.8)."""

    __tablename__ = "items_recepcion"
    __table_args__ = (
        CheckConstraint("cantidad > 0", name="ck_items_recepcion_cantidad_positiva"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    recepcion_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("recepciones.id", ondelete="CASCADE"),
        nullable=False,
    )
    codigo_producto: Mapped[str] = mapped_column(
        String(64), ForeignKey("productos.codigo", ondelete="RESTRICT"), nullable=False
    )
    cantidad: Mapped[int] = mapped_column(Integer, nullable=False)

    recepcion: Mapped["Recepcion"] = relationship("Recepcion", back_populates="items")


class Ajuste(Base):
    """Ajuste manual de stock, incluyendo la variante de carga inicial (CU 6.9)."""

    __tablename__ = "ajustes"
    __table_args__ = (
        CheckConstraint("cantidad_nueva >= 0", name="ck_ajustes_cantidad_nueva_no_negativa"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    codigo_producto: Mapped[str] = mapped_column(
        String(64), ForeignKey("productos.codigo", ondelete="RESTRICT"), nullable=False
    )
    cantidad_anterior: Mapped[int] = mapped_column(Integer, nullable=False)
    cantidad_nueva: Mapped[int] = mapped_column(Integer, nullable=False)
    motivo: Mapped[str] = mapped_column(String(255), nullable=False)
    es_carga_inicial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    usuario_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )


class JornadaCaja(Base):
    """Jornada de caja entre apertura y cierre (CU 6.3 y 6.4)."""

    __tablename__ = "jornadas_caja"
    __table_args__ = (
        CheckConstraint(
            "monto_inicial_efectivo >= 0",
            name="ck_jornadas_caja_monto_inicial_no_negativo",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    fecha_apertura: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )
    fecha_cierre: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    monto_inicial_efectivo: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    usuario_apertura_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False
    )
    usuario_cierre_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True
    )
    abierta: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    arqueos: Mapped[list["ArqueoCaja"]] = relationship(
        "ArqueoCaja", back_populates="jornada", cascade="all, delete-orphan"
    )


class ArqueoCaja(Base):
    """Detalle de arqueo por medio de pago al cerrar la jornada de caja (CU 6.4)."""

    __tablename__ = "arqueos_caja"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    jornada_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jornadas_caja.id", ondelete="CASCADE"),
        nullable=False,
    )
    medio_pago: Mapped[str] = mapped_column(String(40), nullable=False)
    monto_esperado: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    monto_contado: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    diferencia: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    jornada: Mapped["JornadaCaja"] = relationship("JornadaCaja", back_populates="arqueos")


class Promocion(Base):
    """Promocion de pago en cuotas con porcentaje de recargo (CU 6.11)."""

    __tablename__ = "promociones"
    __table_args__ = (
        CheckConstraint("cuotas IN (2, 3, 4, 6)", name="ck_promociones_cuotas_validas"),
        CheckConstraint(
            "porcentaje_recargo >= 0",
            name="ck_promociones_porcentaje_recargo_no_negativo",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    nombre: Mapped[str] = mapped_column(String(120), nullable=False)
    medio_pago: Mapped[str] = mapped_column(String(40), nullable=False)
    cuotas: Mapped[int] = mapped_column(Integer, nullable=False)
    porcentaje_recargo: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    fecha_limite: Mapped[date | None] = mapped_column(Date, nullable=True)
    activa: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )


class Venta(Base):
    """Venta, cambio o venta anulada asociada a una jornada de caja (CU 6.1, 6.2, 6.10)."""

    __tablename__ = "ventas"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('completada', 'anulada')",
            name="ck_ventas_estado_valido",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    jornada_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jornadas_caja.id", ondelete="RESTRICT"),
        nullable=False,
    )
    usuario_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False
    )
    fecha_hora: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    recargo_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    estado: Mapped[str] = mapped_column(String(20), nullable=False, default="completada")
    es_cambio: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    venta_origen_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ventas.id", ondelete="RESTRICT"), nullable=True
    )
    codigo_prenda_devuelta: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("productos.codigo", ondelete="RESTRICT"), nullable=True
    )
    saldo_a_favor_aplicado: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    anulada_en: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    anulada_por_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True
    )
    jornada_anulacion_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jornadas_caja.id", ondelete="RESTRICT"),
        nullable=True,
    )

    items: Mapped[list["ItemVenta"]] = relationship(
        "ItemVenta", back_populates="venta", cascade="all, delete-orphan"
    )
    pagos: Mapped[list["Pago"]] = relationship(
        "Pago", back_populates="venta", cascade="all, delete-orphan"
    )
    comprobantes: Mapped[list["Comprobante"]] = relationship(
        "Comprobante", back_populates="venta", cascade="all, delete-orphan"
    )


class ItemVenta(Base):
    """Prenda incluida dentro de una venta (CU 6.1, 6.2)."""

    __tablename__ = "items_venta"
    __table_args__ = (
        CheckConstraint("cantidad > 0", name="ck_items_venta_cantidad_positiva"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    venta_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ventas.id", ondelete="CASCADE"), nullable=False
    )
    codigo_producto: Mapped[str] = mapped_column(
        String(64), ForeignKey("productos.codigo", ondelete="RESTRICT"), nullable=False
    )
    cantidad: Mapped[int] = mapped_column(Integer, nullable=False)
    precio_unitario: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    devuelto: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    venta: Mapped["Venta"] = relationship("Venta", back_populates="items")


class Pago(Base):
    """Medio de pago e importe aplicado a una venta (Subfuncion 6.14)."""

    __tablename__ = "pagos"
    __table_args__ = (
        CheckConstraint("importe > 0", name="ck_pagos_importe_positivo"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    venta_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ventas.id", ondelete="CASCADE"), nullable=False
    )
    medio_pago: Mapped[str] = mapped_column(String(40), nullable=False)
    cuotas: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    promocion_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("promociones.id", ondelete="RESTRICT"),
        nullable=True,
    )
    recargo: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    importe: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    venta: Mapped["Venta"] = relationship("Venta", back_populates="pagos")


class Comprobante(Base):
    """Comprobante fiscal (Factura B, Nota de Credito B) o ticket no fiscal (Subfuncion 6.14)."""

    __tablename__ = "comprobantes"
    __table_args__ = (
        CheckConstraint(
            "tipo_comprobante IN ('factura_b', 'nota_credito_b', 'ticket_no_fiscal')",
            name="ck_comprobantes_tipo_valido",
        ),
        CheckConstraint(
            "(tipo_comprobante = 'ticket_no_fiscal') OR (cae IS NOT NULL AND cae <> '')",
            name="ck_comprobantes_fiscales_requieren_cae",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    venta_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ventas.id", ondelete="CASCADE"), nullable=False
    )
    tipo_comprobante: Mapped[str] = mapped_column(String(30), nullable=False)
    punto_venta: Mapped[int | None] = mapped_column(Integer, nullable=True)
    numero_comprobante: Mapped[int] = mapped_column(Integer, nullable=False)
    cae: Mapped[str | None] = mapped_column(String(30), nullable=True)
    vencimiento_cae: Mapped[date | None] = mapped_column(Date, nullable=True)
    importe_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    doc_tipo_receptor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    doc_nro_receptor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    comprobante_asociado_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("comprobantes.id", ondelete="RESTRICT"),
        nullable=True,
    )
    emitido_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )

    venta: Mapped["Venta"] = relationship("Venta", back_populates="comprobantes")


class DatosNegocio(Base):
    """Datos comerciales y fiscales del negocio persistidos en base de datos (fila unica id=1)."""

    __tablename__ = "datos_negocio"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_datos_negocio_singleton"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    nombre_comercio: Mapped[str] = mapped_column(String(120), nullable=False)
    razon_social: Mapped[str] = mapped_column(String(160), nullable=False)
    cuit: Mapped[str] = mapped_column(String(20), nullable=False)
    ingresos_brutos: Mapped[str] = mapped_column(
        String(60), nullable=False, default=""
    )
    inicio_actividades: Mapped[str] = mapped_column(
        String(20), nullable=False, default=""
    )
    domicilio: Mapped[str] = mapped_column(String(255), nullable=False)
    condicion_iva: Mapped[str] = mapped_column(String(60), nullable=False)
    leyenda_pie: Mapped[str] = mapped_column(String(255), nullable=False)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )


class ColaSincronizacion(Base):
    """Registro de operaciones locales pendientes de sincronizar hacia Supabase en modo nube."""

    __tablename__ = "cola_sincronizacion"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    orden: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), unique=True, nullable=False
    )
    tabla: Mapped[str] = mapped_column(String(60), nullable=False)
    clave_primaria: Mapped[str] = mapped_column(String(100), nullable=False)
    datos_json: Mapped[str] = mapped_column(Text, nullable=False)
    sincronizado: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=ahora_buenos_aires
    )
    sincronizado_en: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ultimo_error: Mapped[str | None] = mapped_column(Text, nullable=True)
