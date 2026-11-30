"""Órdenes de compra y recepción de mercancía (equivale a order.PurchaseOrder de InvenTree).

Ciclo de estados: Pendiente → Emitida → (En espera) → Completa, o Cancelada.
La recepción solo es posible con la orden Emitida y genera existencias en la ubicación indicada,
con trazabilidad «Recibido contra orden de compra».
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from ..models import Company, PurchaseOrder, PurchaseOrderLine, SupplierPart, User
from ..status import PurchaseOrderStatus as S
from ..status import StockHistoryCode, StockStatus
from .common import ValidationError, actor_name, next_reference, non_negative, positive, require
from .stock import create_stock


def create_purchase_order(session: Session, supplier: Company, *, description: str = "",
                          supplier_reference: str = "", destination_id: int | None = None,
                          target_date: date | None = None, reference: str | None = None,
                          user: User | None = None) -> PurchaseOrder:
    require(user, "edit")
    if not supplier.is_supplier or not supplier.active:
        raise ValidationError(f"«{supplier.name}» no es un proveedor activo.")
    po = PurchaseOrder(reference=reference or next_reference(session, PurchaseOrder, "OC"), supplier_id=supplier.id,
                       description=description, supplier_reference=supplier_reference,
                       destination_id=destination_id, target_date=target_date, created_by=actor_name(user),
                       status=int(S.PENDING))
    session.add(po)
    session.flush()
    return po


def _editable(po: PurchaseOrder) -> None:
    if po.status not in (S.PENDING, S.ON_HOLD):
        raise ValidationError("Solo se pueden modificar líneas de órdenes Pendientes o En espera.")


def add_line(session: Session, po: PurchaseOrder, supplier_part: SupplierPart, quantity, *, purchase_price=None,
             destination_id: int | None = None, notes: str = "", requisition_line_id: int | None = None,
             user: User | None = None, _skip_perm: bool = False) -> PurchaseOrderLine:
    if not _skip_perm:
        require(user, "edit")
    _editable(po)
    if supplier_part.supplier_id != po.supplier_id:
        raise ValidationError("La parte de proveedor no pertenece al proveedor de la orden.")
    if not supplier_part.active:
        raise ValidationError("La parte de proveedor está inactiva.")
    if purchase_price in (None, ""):
        purchase_price = supplier_part.base_cost
    line = PurchaseOrderLine(order_id=po.id, supplier_part_id=supplier_part.id, quantity=positive(quantity),
                             purchase_price=None if purchase_price is None else non_negative(purchase_price, "precio"),
                             destination_id=destination_id, notes=notes, requisition_line_id=requisition_line_id)
    session.add(line)
    po.lines.append(line)
    session.flush()
    return line


def remove_line(session: Session, line: PurchaseOrderLine, user: User | None = None) -> None:
    require(user, "edit")
    _editable(line.order)
    if Decimal(line.received or 0) > 0:
        raise ValidationError("La línea ya tiene recepciones.")
    line.order.lines.remove(line)
    session.delete(line)
    session.flush()


def place_order(session: Session, po: PurchaseOrder, user: User | None = None) -> PurchaseOrder:
    require(user, "edit")
    if po.status not in (S.PENDING, S.ON_HOLD):
        raise ValidationError("Solo se pueden emitir órdenes Pendientes o En espera.")
    if not po.lines:
        raise ValidationError("La orden no tiene líneas.")
    po.status = int(S.PLACED)
    po.issue_date = po.issue_date or date.today()
    session.flush()
    return po


def hold_order(session: Session, po: PurchaseOrder, user: User | None = None) -> PurchaseOrder:
    require(user, "edit")
    if po.status not in (S.PENDING, S.PLACED):
        raise ValidationError("Solo se pueden poner en espera órdenes Pendientes o Emitidas.")
    po.status = int(S.ON_HOLD)
    session.flush()
    return po


def cancel_order(session: Session, po: PurchaseOrder, user: User | None = None) -> PurchaseOrder:
    require(user, "edit")
    if po.status in (S.COMPLETE, S.CANCELLED):
        raise ValidationError("La orden ya está cerrada.")
    po.status = int(S.CANCELLED)
    session.flush()
    return po


def complete_order(session: Session, po: PurchaseOrder, force: bool = False, user: User | None = None):
    require(user, "edit")
    if po.status != S.PLACED:
        raise ValidationError("Solo se pueden completar órdenes Emitidas.")
    if not force and any(line.pending > 0 for line in po.lines):
        raise ValidationError("Hay líneas con cantidades pendientes. Confirme el cierre forzado si corresponde.")
    po.status = int(S.COMPLETE)
    po.complete_date = date.today()
    session.flush()
    return po


def receive_line(session: Session, line: PurchaseOrderLine, quantity, location_id: int | None = None, *,
                 batch: str = "", serials: list[str] | str | None = None, status: int = StockStatus.OK,
                 expiry_date: date | None = None, notes: str = "", allow_over_receive: bool = False,
                 user: User | None = None):
    """Recibe `quantity` empaques de la línea y crea las existencias correspondientes.

    Diferencia con InvenTree: por defecto se bloquea recibir más de lo pedido (InvenTree lo permite);
    usar ``allow_over_receive=True`` para aceptarlo.
    """
    require(user, "edit")
    po = line.order
    if po.status != S.PLACED:
        raise ValidationError("Solo se puede recibir contra órdenes Emitidas.")
    qty = positive(quantity)
    if not allow_over_receive and qty > line.pending:
        raise ValidationError(f"Se intenta recibir {qty} y la línea solo tiene {line.pending} pendientes.")
    sp = line.supplier_part
    part = sp.part
    location_id = location_id or line.destination_id or po.destination_id or part.default_location_id
    stock_qty = qty * Decimal(sp.pack_quantity)
    unit_price = (Decimal(line.purchase_price) / Decimal(sp.pack_quantity)) if line.purchase_price is not None \
        else None
    items = []
    if not part.virtual:
        items = create_stock(session, part, stock_qty, location_id, batch=batch, serials=serials, status=status,
                             expiry_date=expiry_date, purchase_price=unit_price, supplier_part_id=sp.id,
                             purchase_order_id=po.id, tracking_code=StockHistoryCode.RECEIVED_AGAINST_PURCHASE_ORDER,
                             tracking_notes=notes or f"Recepción {po.reference}", user=user, _skip_perm=True)
        for it in items:
            it.packaging = sp.packaging
    line.received = Decimal(line.received or 0) + qty
    session.flush()
    # InvenTree: PURCHASEORDER_AUTO_COMPLETE (activado por defecto)
    if all(ln.pending <= 0 for ln in po.lines):
        po.status = int(S.COMPLETE)
        po.complete_date = date.today()
        session.flush()
    return items


def order_total(po: PurchaseOrder) -> Decimal:
    return sum((Decimal(ln.quantity) * Decimal(ln.purchase_price) for ln in po.lines if ln.purchase_price is not None),
               Decimal(0))
