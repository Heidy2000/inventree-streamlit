"""Órdenes de construcción/fabricación (versión simplificada de build.Build).

Completar una cantidad consume los componentes de la BOM (FEFO/FIFO desde la ubicación de origen,
si se indica) y crea las existencias del producto terminado. Toda la operación se valida antes de
modificar nada, y la transacción se revierte completa si algo falla.
Simplificación: no hay asignación previa de stock (BuildItem) ni sustitutos.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from ..models import BuildOrder, Part, User
from ..status import BuildStatus as S
from ..status import StockHistoryCode
from .common import ValidationError, actor_name, next_reference, positive, require
from .stock import add_tracking, available_items_fifo, create_stock, split_stock


def create_build(session: Session, part: Part, quantity, *, title: str = "", source_location_id: int | None = None,
                 destination_id: int | None = None, batch: str = "", target_date: date | None = None,
                 user: User | None = None) -> BuildOrder:
    require(user, "edit")
    if not part.assembly:
        raise ValidationError("Solo se construyen partes marcadas como ensamble.")
    if not part.bom_items:
        raise ValidationError("El ensamble no tiene lista de materiales (BOM).")
    b = BuildOrder(reference=next_reference(session, BuildOrder, "OP"), part_id=part.id, quantity=positive(quantity),
                   title=title, source_location_id=source_location_id,
                   destination_id=destination_id or part.default_location_id, batch=batch, target_date=target_date,
                   created_by=actor_name(user), status=int(S.PENDING))
    session.add(b)
    session.flush()
    return b


def requirements(session: Session, build: BuildOrder, quantity) -> list[dict]:
    """Necesidad de cada componente para construir `quantity` unidades y su disponibilidad."""
    qty = positive(quantity)
    rows = []
    for bi in build.part.bom_items:
        need = Decimal(bi.quantity) * qty
        avail = sum((Decimal(i.quantity) for i in available_items_fifo(session, bi.sub_part_id,
                                                                       build.source_location_id)), Decimal(0))
        rows.append({"bom": bi, "part": bi.sub_part, "required": need, "available": avail,
                     "optional": bi.optional, "ok": bi.optional or avail >= need})
    return rows


def start_build(session: Session, build: BuildOrder, user: User | None = None) -> BuildOrder:
    require(user, "edit")
    if build.status not in (S.PENDING, S.ON_HOLD):
        raise ValidationError("La orden no está pendiente ni en espera.")
    build.status = int(S.PRODUCTION)
    session.flush()
    return build


def complete_build_output(session: Session, build: BuildOrder, quantity, *, serials: list[str] | str | None = None,
                          notes: str = "", user: User | None = None):
    require(user, "edit")
    if build.status != S.PRODUCTION:
        raise ValidationError("La orden debe estar En producción.")
    qty = positive(quantity)
    remaining = Decimal(build.quantity) - Decimal(build.completed or 0)
    if qty > remaining:
        raise ValidationError(f"Solo faltan {remaining} unidades por construir.")
    if not build.destination_id:
        raise ValidationError("La orden no tiene ubicación de destino.")
    reqs = requirements(session, build, qty)
    short = [f"{r['part'].name} (faltan {r['required'] - r['available']})" for r in reqs if not r["ok"]]
    if short:
        raise ValidationError("Componentes insuficientes: " + "; ".join(short))
    for r in reqs:
        left = r["required"]
        if r["optional"] and r["available"] < left:
            continue  # opcional sin stock: se omite
        for it in available_items_fifo(session, r["part"].id, build.source_location_id):
            if left <= 0:
                break
            take = min(Decimal(it.quantity), left)
            target = it if take == Decimal(it.quantity) else split_stock(session, it, take, notes, user,
                                                                         _skip_perm=True)
            target.consumed_by_id = build.id
            add_tracking(session, target, StockHistoryCode.BUILD_CONSUMED, user, notes or f"Consumo {build.reference}",
                         buildorder=build.id, quantity=target.quantity)
            left -= take
    outputs = create_stock(session, build.part, qty, build.destination_id, batch=build.batch, serials=serials,
                           build_id=build.id, tracking_code=StockHistoryCode.BUILD_OUTPUT_COMPLETED,
                           tracking_notes=notes or f"Producción {build.reference}", user=user, _skip_perm=True)
    build.completed = Decimal(build.completed or 0) + qty
    if build.completed >= Decimal(build.quantity):
        build.status = int(S.COMPLETE)
        build.completion_date = date.today()
    session.flush()
    return outputs


def cancel_build(session: Session, build: BuildOrder, user: User | None = None) -> BuildOrder:
    require(user, "edit")
    if build.status in (S.COMPLETE, S.CANCELLED):
        raise ValidationError("La orden ya está cerrada.")
    build.status = int(S.CANCELLED)
    session.flush()
    return build
