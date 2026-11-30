"""Modelos de datos (SQLAlchemy 2.0).

Inspirados en los modelos de InvenTree (apps part, stock, company, order, build, users) pero
reducidos a los campos necesarios para los flujos implementados. Los nombres en inglés se
conservan para que la correspondencia con el original sea evidente.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .status import (
    BuildStatus, PurchaseOrderStatus, RequisitionStatus, Role, SalesOrderStatus, StockStatus,
)

QTY = Numeric(18, 5)
MONEY = Numeric(18, 4)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


# ---------------------------------------------------------------- usuarios
class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    full_name: Mapped[str] = mapped_column(String(128), default="")
    department: Mapped[str] = mapped_column(String(128), default="")
    role: Mapped[str] = mapped_column(String(20), default=Role.VIEWER)
    password_hash: Mapped[str] = mapped_column(String(256))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    @property
    def display(self) -> str:
        return self.full_name or self.username


# ---------------------------------------------------------------- partes
class PartCategory(TimestampMixin, Base):
    __tablename__ = "part_category"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(250), default="")
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("part_category.id"))
    structural: Mapped[bool] = mapped_column(Boolean, default=False)
    default_location_id: Mapped[int | None] = mapped_column(ForeignKey("stock_location.id"))
    default_keywords: Mapped[str] = mapped_column(String(250), default="")

    parent: Mapped[PartCategory | None] = relationship(remote_side="PartCategory.id", back_populates="children")
    children: Mapped[list[PartCategory]] = relationship(back_populates="parent")
    parts: Mapped[list[Part]] = relationship(back_populates="category")
    __table_args__ = (UniqueConstraint("parent_id", "name", name="uq_category_name_per_parent"),)

    @property
    def pathstring(self) -> str:
        names, node, seen = [], self, set()
        while node is not None and node.id not in seen:
            seen.add(node.id)
            names.append(node.name)
            node = node.parent
        return " / ".join(reversed(names))


class Part(TimestampMixin, Base):
    __tablename__ = "part"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    IPN: Mapped[str | None] = mapped_column(String(100), unique=True)  # referencia interna
    revision: Mapped[str] = mapped_column(String(100), default="")
    description: Mapped[str] = mapped_column(String(250), default="")
    keywords: Mapped[str] = mapped_column(String(250), default="")
    category_id: Mapped[int | None] = mapped_column(ForeignKey("part_category.id"))
    units: Mapped[str] = mapped_column(String(20), default="und")
    minimum_stock: Mapped[Decimal] = mapped_column(QTY, default=0)
    default_location_id: Mapped[int | None] = mapped_column(ForeignKey("stock_location.id"))
    link: Mapped[str] = mapped_column(String(250), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    assembly: Mapped[bool] = mapped_column(Boolean, default=False)
    component: Mapped[bool] = mapped_column(Boolean, default=True)
    trackable: Mapped[bool] = mapped_column(Boolean, default=False)
    purchaseable: Mapped[bool] = mapped_column(Boolean, default=True)
    salable: Mapped[bool] = mapped_column(Boolean, default=False)
    virtual: Mapped[bool] = mapped_column(Boolean, default=False)

    category: Mapped[PartCategory | None] = relationship(back_populates="parts")
    default_location: Mapped[StockLocation | None] = relationship()
    stock_items: Mapped[list[StockItem]] = relationship(back_populates="part")
    supplier_parts: Mapped[list[SupplierPart]] = relationship(back_populates="part")
    bom_items: Mapped[list[BomItem]] = relationship(
        foreign_keys="BomItem.assembly_id", back_populates="assembly", cascade="all, delete-orphan")
    __table_args__ = (UniqueConstraint("name", "revision", name="uq_part_name_revision"),)

    @property
    def full_name(self) -> str:
        parts = [self.IPN] if self.IPN else []
        parts.append(self.name)
        if self.revision:
            parts.append(f"rev. {self.revision}")
        return " | ".join(parts)


class BomItem(TimestampMixin, Base):
    __tablename__ = "bom_item"
    id: Mapped[int] = mapped_column(primary_key=True)
    assembly_id: Mapped[int] = mapped_column(ForeignKey("part.id"))
    sub_part_id: Mapped[int] = mapped_column(ForeignKey("part.id"))
    quantity: Mapped[Decimal] = mapped_column(QTY)
    reference: Mapped[str] = mapped_column(String(250), default="")
    optional: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(String(250), default="")

    assembly: Mapped[Part] = relationship(foreign_keys=[assembly_id], back_populates="bom_items")
    sub_part: Mapped[Part] = relationship(foreign_keys=[sub_part_id])
    __table_args__ = (UniqueConstraint("assembly_id", "sub_part_id", name="uq_bom_line"),)


# ---------------------------------------------------------------- ubicaciones y stock
class StockLocation(TimestampMixin, Base):
    __tablename__ = "stock_location"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(250), default="")
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("stock_location.id"))
    structural: Mapped[bool] = mapped_column(Boolean, default=False)
    external: Mapped[bool] = mapped_column(Boolean, default=False)

    parent: Mapped[StockLocation | None] = relationship(remote_side="StockLocation.id", back_populates="children")
    children: Mapped[list[StockLocation]] = relationship(back_populates="parent")
    __table_args__ = (UniqueConstraint("parent_id", "name", name="uq_location_name_per_parent"),)

    @property
    def pathstring(self) -> str:
        names, node, seen = [], self, set()
        while node is not None and node.id not in seen:
            seen.add(node.id)
            names.append(node.name)
            node = node.parent
        return " / ".join(reversed(names))


class StockItem(TimestampMixin, Base):
    __tablename__ = "stock_item"
    id: Mapped[int] = mapped_column(primary_key=True)
    part_id: Mapped[int] = mapped_column(ForeignKey("part.id"), index=True)
    location_id: Mapped[int | None] = mapped_column(ForeignKey("stock_location.id"), index=True)
    quantity: Mapped[Decimal] = mapped_column(QTY, default=0)
    serial: Mapped[str | None] = mapped_column(String(100))
    batch: Mapped[str] = mapped_column(String(100), default="", index=True)
    status: Mapped[int] = mapped_column(Integer, default=StockStatus.OK)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    purchase_price: Mapped[Decimal | None] = mapped_column(MONEY)
    packaging: Mapped[str] = mapped_column(String(50), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("stock_item.id"))
    supplier_part_id: Mapped[int | None] = mapped_column(ForeignKey("supplier_part.id"))
    purchase_order_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_order.id"))
    sales_order_id: Mapped[int | None] = mapped_column(ForeignKey("sales_order.id"))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("company.id"))
    build_id: Mapped[int | None] = mapped_column(ForeignKey("build_order.id"))
    consumed_by_id: Mapped[int | None] = mapped_column(ForeignKey("build_order.id"))

    part: Mapped[Part] = relationship(back_populates="stock_items")
    location: Mapped[StockLocation | None] = relationship()
    parent: Mapped[StockItem | None] = relationship(remote_side="StockItem.id", back_populates="children")
    children: Mapped[list[StockItem]] = relationship(back_populates="parent")
    supplier_part: Mapped[SupplierPart | None] = relationship()
    purchase_order: Mapped[PurchaseOrder | None] = relationship()
    sales_order: Mapped[SalesOrder | None] = relationship()
    customer: Mapped[Company | None] = relationship()
    tracking: Mapped[list[StockItemTracking]] = relationship(
        back_populates="item", order_by="StockItemTracking.id", cascade="all, delete-orphan")
    __table_args__ = (UniqueConstraint("part_id", "serial", name="uq_serial_per_part"),)

    @property
    def in_stock(self) -> bool:
        return (self.quantity or 0) > 0 and self.customer_id is None and self.consumed_by_id is None


class StockItemTracking(Base):
    """Historial de trazabilidad (equivale a stock.StockItemTracking)."""

    __tablename__ = "stock_item_tracking"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("stock_item.id"), index=True)
    part_id: Mapped[int] = mapped_column(ForeignKey("part.id"), index=True)
    code: Mapped[int] = mapped_column(Integer)
    date: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    user: Mapped[str] = mapped_column(String(64), default="sistema")
    notes: Mapped[str] = mapped_column(Text, default="")
    deltas: Mapped[dict] = mapped_column(JSON, default=dict)

    item: Mapped[StockItem] = relationship(back_populates="tracking")


# ---------------------------------------------------------------- empresas
class Company(TimestampMixin, Base):
    __tablename__ = "company"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(500), default="")
    tax_id: Mapped[str] = mapped_column(String(50), default="")  # NIT
    website: Mapped[str] = mapped_column(String(250), default="")
    phone: Mapped[str] = mapped_column(String(50), default="")
    email: Mapped[str] = mapped_column(String(250), default="")
    contact: Mapped[str] = mapped_column(String(100), default="")
    address: Mapped[str] = mapped_column(String(250), default="")
    currency: Mapped[str] = mapped_column(String(3), default="COP")
    is_supplier: Mapped[bool] = mapped_column(Boolean, default=True)
    is_customer: Mapped[bool] = mapped_column(Boolean, default=False)
    is_manufacturer: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    supplied_parts: Mapped[list[SupplierPart]] = relationship(back_populates="supplier")


class SupplierPart(TimestampMixin, Base):
    __tablename__ = "supplier_part"
    id: Mapped[int] = mapped_column(primary_key=True)
    part_id: Mapped[int] = mapped_column(ForeignKey("part.id"))
    supplier_id: Mapped[int] = mapped_column(ForeignKey("company.id"))
    SKU: Mapped[str] = mapped_column(String(100))
    manufacturer: Mapped[str] = mapped_column(String(100), default="")
    MPN: Mapped[str] = mapped_column(String(100), default="")
    description: Mapped[str] = mapped_column(String(250), default="")
    packaging: Mapped[str] = mapped_column(String(50), default="")
    pack_quantity: Mapped[Decimal] = mapped_column(QTY, default=1)  # unidades base por empaque
    base_cost: Mapped[Decimal | None] = mapped_column(MONEY)  # precio por empaque
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    primary: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    link: Mapped[str] = mapped_column(String(250), default="")

    part: Mapped[Part] = relationship(back_populates="supplier_parts")
    supplier: Mapped[Company] = relationship(back_populates="supplied_parts")
    __table_args__ = (UniqueConstraint("supplier_id", "SKU", name="uq_supplier_sku"),)

    @property
    def label(self) -> str:
        return f"{self.supplier.name} · {self.SKU} ({self.part.full_name})"


# ---------------------------------------------------------------- compras
class PurchaseOrder(TimestampMixin, Base):
    __tablename__ = "purchase_order"
    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(64), unique=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("company.id"))
    supplier_reference: Mapped[str] = mapped_column(String(64), default="")
    description: Mapped[str] = mapped_column(String(250), default="")
    status: Mapped[int] = mapped_column(Integer, default=PurchaseOrderStatus.PENDING)
    destination_id: Mapped[int | None] = mapped_column(ForeignKey("stock_location.id"))
    issue_date: Mapped[date | None] = mapped_column(Date)
    target_date: Mapped[date | None] = mapped_column(Date)
    complete_date: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    notes: Mapped[str] = mapped_column(Text, default="")

    supplier: Mapped[Company] = relationship()
    destination: Mapped[StockLocation | None] = relationship()
    lines: Mapped[list[PurchaseOrderLine]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="PurchaseOrderLine.id")


class PurchaseOrderLine(TimestampMixin, Base):
    __tablename__ = "purchase_order_line"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("purchase_order.id"))
    supplier_part_id: Mapped[int] = mapped_column(ForeignKey("supplier_part.id"))
    quantity: Mapped[Decimal] = mapped_column(QTY)  # en empaques del proveedor
    received: Mapped[Decimal] = mapped_column(QTY, default=0)
    purchase_price: Mapped[Decimal | None] = mapped_column(MONEY)  # por empaque
    destination_id: Mapped[int | None] = mapped_column(ForeignKey("stock_location.id"))
    requisition_line_id: Mapped[int | None] = mapped_column(ForeignKey("requisition_line.id"))
    notes: Mapped[str] = mapped_column(String(250), default="")

    order: Mapped[PurchaseOrder] = relationship(back_populates="lines")
    supplier_part: Mapped[SupplierPart] = relationship()
    destination: Mapped[StockLocation | None] = relationship()
    requisition_line: Mapped[RequisitionLine | None] = relationship(back_populates="po_lines")

    @property
    def pending(self) -> Decimal:
        return max(Decimal(self.quantity) - Decimal(self.received or 0), Decimal(0))


# ---------------------------------------------------------------- requisiciones (propio)
class Requisition(TimestampMixin, Base):
    __tablename__ = "requisition"
    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(64), unique=True)
    department: Mapped[str] = mapped_column(String(128))
    requested_by: Mapped[str] = mapped_column(String(64))
    justification: Mapped[str] = mapped_column(Text, default="")
    needed_by: Mapped[date | None] = mapped_column(Date)
    status: Mapped[int] = mapped_column(Integer, default=RequisitionStatus.DRAFT)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime)
    decided_by: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decision_notes: Mapped[str] = mapped_column(Text, default="")

    lines: Mapped[list[RequisitionLine]] = relationship(
        back_populates="requisition", cascade="all, delete-orphan", order_by="RequisitionLine.id")


class RequisitionLine(TimestampMixin, Base):
    __tablename__ = "requisition_line"
    id: Mapped[int] = mapped_column(primary_key=True)
    requisition_id: Mapped[int] = mapped_column(ForeignKey("requisition.id"))
    part_id: Mapped[int] = mapped_column(ForeignKey("part.id"))
    quantity: Mapped[Decimal] = mapped_column(QTY)  # en unidades de la parte
    supplier_part_id: Mapped[int | None] = mapped_column(ForeignKey("supplier_part.id"))
    notes: Mapped[str] = mapped_column(String(250), default="")

    requisition: Mapped[Requisition] = relationship(back_populates="lines")
    part: Mapped[Part] = relationship()
    supplier_part: Mapped[SupplierPart | None] = relationship()
    po_lines: Mapped[list[PurchaseOrderLine]] = relationship(back_populates="requisition_line")


# ---------------------------------------------------------------- ventas
class SalesOrder(TimestampMixin, Base):
    __tablename__ = "sales_order"
    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(64), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("company.id"))
    customer_reference: Mapped[str] = mapped_column(String(64), default="")
    description: Mapped[str] = mapped_column(String(250), default="")
    status: Mapped[int] = mapped_column(Integer, default=SalesOrderStatus.PENDING)
    target_date: Mapped[date | None] = mapped_column(Date)
    shipment_date: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[str] = mapped_column(String(64), default="")

    customer: Mapped[Company] = relationship()
    lines: Mapped[list[SalesOrderLine]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="SalesOrderLine.id")


class SalesOrderLine(TimestampMixin, Base):
    __tablename__ = "sales_order_line"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("sales_order.id"))
    part_id: Mapped[int] = mapped_column(ForeignKey("part.id"))
    quantity: Mapped[Decimal] = mapped_column(QTY)
    shipped: Mapped[Decimal] = mapped_column(QTY, default=0)
    sale_price: Mapped[Decimal | None] = mapped_column(MONEY)

    order: Mapped[SalesOrder] = relationship(back_populates="lines")
    part: Mapped[Part] = relationship()

    @property
    def pending(self) -> Decimal:
        return max(Decimal(self.quantity) - Decimal(self.shipped or 0), Decimal(0))


# ---------------------------------------------------------------- construcción
class BuildOrder(TimestampMixin, Base):
    __tablename__ = "build_order"
    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(64), unique=True)
    part_id: Mapped[int] = mapped_column(ForeignKey("part.id"))
    title: Mapped[str] = mapped_column(String(250), default="")
    quantity: Mapped[Decimal] = mapped_column(QTY)
    completed: Mapped[Decimal] = mapped_column(QTY, default=0)
    status: Mapped[int] = mapped_column(Integer, default=BuildStatus.PENDING)
    source_location_id: Mapped[int | None] = mapped_column(ForeignKey("stock_location.id"))
    destination_id: Mapped[int | None] = mapped_column(ForeignKey("stock_location.id"))
    batch: Mapped[str] = mapped_column(String(100), default="")
    target_date: Mapped[date | None] = mapped_column(Date)
    completion_date: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[str] = mapped_column(String(64), default="")

    part: Mapped[Part] = relationship()
    source_location: Mapped[StockLocation | None] = relationship(foreign_keys=[source_location_id])
    destination: Mapped[StockLocation | None] = relationship(foreign_keys=[destination_id])
