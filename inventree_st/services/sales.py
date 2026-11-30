"""Órdenes de venta con despacho desde existencias (versión simplificada de order.SalesOrder).

Simplificación frente a InvenTree: no hay asignación previa (allocation) ni envíos múltiples
(SalesOrderShipment). Despachar una línea toma directamente ítems de stock elegidos por el usuario
o, si no se eligen, en orden FEFO/FIFO (primero lo que vence antes, luego lo más antiguo).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from ..models import Company, Part, SalesOrder, SalesOrderLine, StockItem, User
from ..status import AVAILABLE_STOCK_CODES, StockHistoryCode
from ..status import SalesOrderStatus as S
from .common import ValidationError, actor_name, next_reference, non_negative, positive, require
from .stock import add_tracking, available_items_fifo, split_stock


def create_sales_order(session: Session, customer: Company, *, description: str = "", customer_reference: str = "",
                       target_date: date | None = None, user: User | None = None) -> SalesOrder:
    require(user, "edit")
    if not customer.is_customer or not customer.active:
        raise ValidationError(f"«{customer.name}» no es un cliente activo.")
    so = SalesOrder(reference=next_reference(session, SalesOrder, "OV"), customer_id=customer.id,
                    description=description, customer_reference=customer_reference, target_date=target_date,
                    created_by=actor_name(user), status=int(S.PENDING))
    session.add(so)
    session.flush()
    return so


def add_sales_line(session: Session, so: SalesOrder, part: Part, quantity, sale_price=None,
                   user: User | None = None) -> SalesOrderLine:
    require(user, "edit")
    if so.status not in (S.PENDING, S.ON_HOLD, S.IN_PROGRESS):
        raise ValidationError("La orden está cerrada.")
    if not part.salable:
        raise ValidationError(f"«{part.name}» no está marcada como vendible.")
    line = SalesOrderLine(order_id=so.id, part_id=part.id, quantity=positive(quantity),
                          sale_price=None if sale_price in (None, "") else non_negative(sale_price, "precio"))
    session.add(line)
    so.lines.append(line)
    session.flush()
    return line


def ship_line(session: Session, line: SalesOrderLine, quantity, *, items: list[tuple[StockItem, Decimal]] | None = None,
              location_id: int | None = None, notes: str = "", user: User | None = None) -> list[StockItem]:
    """Despacha `quantity` de la línea. Devuelve los ítems entregados al cliente."""
    require(user, "edit")
    so = line.order
    if so.status not in (S.PENDING, S.IN_PROGRESS):
        raise ValidationError("Solo se despacha en órdenes Pendientes o En proceso.")
    qty = positive(quantity)
    if qty > line.pending:
        raise ValidationError(f"La línea solo tiene {line.pending} pendientes.")
    if items is None:
        plan, left = [], qty
        for it in available_items_fifo(session, line.part_id, location_id):
            if left <= 0:
                break
            take = min(Decimal(it.quantity), left)
            if it.serial and take < 1:
                continue
            plan.append((it, take))
            left -= take
        if left > 0:
            raise ValidationError(f"Existencia insuficiente: faltan {left} {line.part.units} de «{line.part.name}».")
    else:
        plan = [(it, positive(q)) for it, q in items]
        if sum((q for _, q in plan), Decimal(0)) != qty:
            raise ValidationError("La suma de las cantidades elegidas no coincide con la cantidad a despachar.")
    # validar todo antes de modificar
    for it, q in plan:
        if it.part_id != line.part_id:
            raise ValidationError("Un ítem elegido no corresponde a la parte de la línea.")
        if not it.in_stock or it.status not in [int(c) for c in AVAILABLE_STOCK_CODES]:
            raise ValidationError(f"El ítem #{it.id} no está disponible.")
        if q > Decimal(it.quantity):
            raise ValidationError(f"El ítem #{it.id} solo tiene {it.quantity}.")
    shipped = []
    for it, q in plan:
        target = it if q == Decimal(it.quantity) else split_stock(session, it, q, notes, user, _skip_perm=True)
        target.customer_id, target.sales_order_id = so.customer_id, so.id
        origin = target.location_id
        target.location_id = None
        add_tracking(session, target, StockHistoryCode.SHIPPED_AGAINST_SALES_ORDER, user,
                     notes or f"Despacho {so.reference}", salesorder=so.id, customer=so.customer_id,
                     origin=origin, quantity=target.quantity)
        shipped.append(target)
    line.shipped = Decimal(line.shipped or 0) + qty
    so.status = int(S.IN_PROGRESS)
    if all(ln.pending <= 0 for ln in so.lines):
        so.status = int(S.SHIPPED)
        so.shipment_date = date.today()
    session.flush()
    return shipped


def complete_sales_order(session: Session, so: SalesOrder, user: User | None = None) -> SalesOrder:
    require(user, "edit")
    if so.status != S.SHIPPED:
        raise ValidationError("Solo se completan órdenes totalmente despachadas.")
    so.status = int(S.COMPLETE)
    session.flush()
    return so


def cancel_sales_order(session: Session, so: SalesOrder, user: User | None = None) -> SalesOrder:
    require(user, "edit")
    if so.status in (S.COMPLETE, S.CANCELLED, S.SHIPPED):
        raise ValidationError("La orden ya está cerrada o despachada.")
    if any(Decimal(ln.shipped or 0) > 0 for ln in so.lines):
        raise ValidationError("La orden tiene despachos parciales; no se puede cancelar (pendiente: devoluciones).")
    so.status = int(S.CANCELLED)
    session.flush()
    return so
