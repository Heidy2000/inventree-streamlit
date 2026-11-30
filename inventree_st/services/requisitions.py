"""Requisiciones de compra con aprobación. Funcionalidad PROPIA: InvenTree no la tiene.

Flujo: Borrador → Pendiente de aprobación → Aprobada / Rechazada → Convertida en OC.
Reglas:
- Solo el solicitante (o un administrador) edita y envía su borrador.
- Aprobar o rechazar exige el permiso «approve» (roles aprobador o administrador).
- Segregación de funciones: nadie aprueba su propia requisición, ni siquiera un administrador.
- Al aprobar se registra quién y cuándo; al rechazar el motivo es obligatorio.
- La conversión agrupa las líneas por proveedor y crea una OC Pendiente por proveedor.
  Cada línea de OC queda enlazada con su línea de requisición (trazabilidad hasta el origen).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from decimal import ROUND_CEILING, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Part, PurchaseOrder, Requisition, RequisitionLine, SupplierPart, User
from ..status import RequisitionStatus as R
from ..status import Role
from .common import ValidationError, actor_name, next_reference, positive, require, require_text
from .companies import default_supplier_part
from .purchasing import add_line, create_purchase_order


def create_requisition(session: Session, department: str, *, justification: str = "",
                       needed_by: date | None = None, user: User | None = None) -> Requisition:
    require(user, "request")
    req = Requisition(reference=next_reference(session, Requisition, "REQ"),
                      department=require_text(department, "Área solicitante"), justification=justification,
                      needed_by=needed_by, requested_by=actor_name(user), status=int(R.DRAFT))
    session.add(req)
    session.flush()
    return req


def _owner_or_admin(req: Requisition, user: User | None) -> None:
    if user is None or user.role == Role.ADMIN:
        return
    if req.requested_by != user.username:
        raise ValidationError("Solo quien creó la requisición puede modificarla.")


def add_requisition_line(session: Session, req: Requisition, part: Part, quantity, *,
                         supplier_part: SupplierPart | None = None, notes: str = "",
                         user: User | None = None) -> RequisitionLine:
    require(user, "request")
    _owner_or_admin(req, user)
    if req.status != R.DRAFT:
        raise ValidationError("Solo se pueden agregar líneas a requisiciones en borrador.")
    if not part.purchaseable or not part.active:
        raise ValidationError(f"«{part.name}» no es una parte comprable activa.")
    if supplier_part is not None and supplier_part.part_id != part.id:
        raise ValidationError("La parte de proveedor no corresponde a la parte.")
    line = RequisitionLine(requisition_id=req.id, part_id=part.id, quantity=positive(quantity),
                           supplier_part_id=supplier_part.id if supplier_part else None, notes=notes)
    session.add(line)
    req.lines.append(line)
    session.flush()
    return line


def remove_requisition_line(session: Session, line: RequisitionLine, user: User | None = None) -> None:
    require(user, "request")
    req = line.requisition
    _owner_or_admin(req, user)
    if req.status != R.DRAFT:
        raise ValidationError("Solo se pueden quitar líneas de requisiciones en borrador.")
    req.lines.remove(line)
    session.delete(line)
    session.flush()


def submit_requisition(session: Session, req: Requisition, user: User | None = None) -> Requisition:
    require(user, "request")
    _owner_or_admin(req, user)
    if req.status != R.DRAFT:
        raise ValidationError("Solo se envían requisiciones en borrador.")
    if not req.lines:
        raise ValidationError("La requisición no tiene líneas.")
    req.status = int(R.SUBMITTED)
    req.submitted_at = datetime.now()
    session.flush()
    return req


def cancel_requisition(session: Session, req: Requisition, user: User | None = None) -> Requisition:
    require(user, "request")
    _owner_or_admin(req, user)
    if req.status not in (R.DRAFT, R.SUBMITTED, R.APPROVED):
        raise ValidationError("La requisición ya está cerrada.")
    req.status = int(R.CANCELLED)
    session.flush()
    return req


def _decide(req: Requisition, user: User | None) -> None:
    require(user, "approve")
    if user is None:
        raise ValidationError("La aprobación requiere un usuario identificado.")
    if req.status != R.SUBMITTED:
        raise ValidationError("Solo se deciden requisiciones pendientes de aprobación.")
    if req.requested_by == user.username:
        raise ValidationError("No puedes aprobar o rechazar tu propia requisición.")


def approve_requisition(session: Session, req: Requisition, notes: str = "", user: User | None = None):
    _decide(req, user)
    req.status = int(R.APPROVED)
    req.decided_by, req.decided_at, req.decision_notes = user.username, datetime.now(), notes or ""
    session.flush()
    return req


def reject_requisition(session: Session, req: Requisition, reason: str, user: User | None = None):
    _decide(req, user)
    req.decision_notes = require_text(reason, "Motivo del rechazo")
    req.status = int(R.REJECTED)
    req.decided_by, req.decided_at = user.username, datetime.now()
    session.flush()
    return req


def packs_needed(quantity: Decimal, pack_quantity: Decimal) -> Decimal:
    """Empaques necesarios para cubrir la cantidad pedida (se redondea hacia arriba)."""
    return (Decimal(quantity) / Decimal(pack_quantity)).to_integral_value(rounding=ROUND_CEILING)


def convert_to_purchase_orders(session: Session, req: Requisition, *, supplier_choices: dict[int, int] | None = None,
                               destination_id: int | None = None, user: User | None = None) -> list[PurchaseOrder]:
    """Crea una OC Pendiente por proveedor. `supplier_choices` = {id_linea_req: id_parte_proveedor}."""
    require(user, "edit")
    if req.status != R.APPROVED:
        raise ValidationError("Solo se convierten requisiciones aprobadas.")
    supplier_choices = supplier_choices or {}
    plan: dict[int, list[tuple[RequisitionLine, SupplierPart]]] = defaultdict(list)
    missing = []
    for line in req.lines:
        sp = None
        if line.id in supplier_choices:
            sp = session.get(SupplierPart, supplier_choices[line.id])
        sp = sp or line.supplier_part or default_supplier_part(line.part)
        if sp is None or sp.part_id != line.part_id:
            missing.append(line.part.name)
            continue
        plan[sp.supplier_id].append((line, sp))
    if missing:
        raise ValidationError("Sin parte de proveedor para: " + ", ".join(missing) +
                              ". Regístrela en Empresas antes de convertir.")
    orders = []
    for _, rows in plan.items():
        po = create_purchase_order(session, rows[0][1].supplier, description=f"Desde {req.reference} ({req.department})",
                                   destination_id=destination_id, user=user)
        for line, sp in rows:
            line.supplier_part_id = sp.id
            add_line(session, po, sp, packs_needed(line.quantity, sp.pack_quantity), requisition_line_id=line.id,
                     notes=f"{req.reference}: {line.notes}".strip(": "), user=user, _skip_perm=True)
        orders.append(po)
    req.status = int(R.ORDERED)
    session.flush()
    return orders


def pending_for_approval(session: Session) -> list[Requisition]:
    return list(session.scalars(select(Requisition).where(Requisition.status == int(R.SUBMITTED))
                                .order_by(Requisition.submitted_at)))


def purchase_orders_of(req: Requisition) -> list[PurchaseOrder]:
    seen, out = set(), []
    for line in req.lines:
        for pol in line.po_lines:
            if pol.order_id not in seen:
                seen.add(pol.order_id)
                out.append(pol.order)
    return out


