"""Partes, categorías y BOM."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import BomItem, Part, PartCategory, PurchaseOrder, PurchaseOrderLine, StockItem, SupplierPart, User
from ..status import AVAILABLE_STOCK_CODES, OPEN_PO_CODES, UNITS
from .common import ValidationError, non_negative, positive, require, require_text


# ---------------------------------------------------------------- árboles genéricos
def descendant_ids(session: Session, model, root_id: int) -> list[int]:
    """IDs del nodo y todos sus descendientes (equivale a get_descendants(include_self=True) de MPTT)."""
    rows = session.execute(select(model.id, model.parent_id)).all()
    children: dict[int | None, list[int]] = {}
    for i, p in rows:
        children.setdefault(p, []).append(i)
    out, stack = [], [root_id]
    while stack:
        n = stack.pop()
        out.append(n)
        stack.extend(children.get(n, []))
    return out


def check_tree_parent(session: Session, model, node_id: int | None, parent_id: int | None, label: str) -> None:
    if parent_id is None:
        return
    if session.get(model, parent_id) is None:
        raise ValidationError(f"{label} padre no existe.")
    if node_id is not None and parent_id in descendant_ids(session, model, node_id):
        raise ValidationError(f"{label}: no se puede asignar como padre a sí misma o a una descendiente.")


def check_unique_sibling(session: Session, model, name: str, parent_id: int | None, node_id: int | None, label: str):
    q = select(model).where(func.lower(model.name) == name.lower(), model.parent_id.is_(parent_id) if parent_id is None
                            else model.parent_id == parent_id)
    other = session.scalars(q).first()
    if other is not None and other.id != node_id:
        raise ValidationError(f"Ya existe {label} «{name}» en ese nivel.")


# ---------------------------------------------------------------- categorías
def create_category(session: Session, name: str, parent_id: int | None = None, description: str = "",
                    structural: bool = False, default_location_id: int | None = None,
                    user: User | None = None) -> PartCategory:
    require(user, "edit")
    name = require_text(name, "Nombre")
    check_tree_parent(session, PartCategory, None, parent_id, "La categoría")
    check_unique_sibling(session, PartCategory, name, parent_id, None, "una categoría")
    cat = PartCategory(name=name, parent_id=parent_id, description=description or "", structural=structural,
                       default_location_id=default_location_id)
    session.add(cat)
    session.flush()
    return cat


def update_category(session: Session, cat: PartCategory, user: User | None = None, **fields) -> PartCategory:
    require(user, "edit")
    name = require_text(fields.get("name", cat.name), "Nombre")
    parent_id = fields.get("parent_id", cat.parent_id)
    check_tree_parent(session, PartCategory, cat.id, parent_id, "La categoría")
    check_unique_sibling(session, PartCategory, name, parent_id, cat.id, "una categoría")
    structural = fields.get("structural", cat.structural)
    if structural and not cat.structural and session.scalar(
            select(func.count(Part.id)).where(Part.category_id == cat.id)):
        raise ValidationError("No se puede marcar como estructural: la categoría tiene partes asignadas.")
    for k in ("description", "default_location_id"):
        if k in fields:
            setattr(cat, k, fields[k])
    cat.name, cat.parent_id, cat.structural = name, parent_id, structural
    session.flush()
    return cat


def delete_category(session: Session, cat: PartCategory, user: User | None = None) -> None:
    """Como en InvenTree, las partes y subcategorías pasan a la categoría padre."""
    require(user, "edit")
    for p in session.scalars(select(Part).where(Part.category_id == cat.id)):
        p.category_id = cat.parent_id
    for c in session.scalars(select(PartCategory).where(PartCategory.parent_id == cat.id)):
        c.parent_id = cat.parent_id
    session.flush()
    session.delete(cat)
    session.flush()


# ---------------------------------------------------------------- partes
PART_FIELDS = ("name", "IPN", "revision", "description", "keywords", "category_id", "units", "minimum_stock",
               "default_location_id", "link", "notes", "active", "assembly", "component", "trackable",
               "purchaseable", "salable", "virtual")


def _validate_part(session: Session, data: dict, part_id: int | None) -> dict:
    data["name"] = require_text(data.get("name"), "Nombre")
    ipn = (data.get("IPN") or "").strip() or None
    data["IPN"] = ipn
    data["revision"] = (data.get("revision") or "").strip()
    if ipn:
        other = session.scalars(select(Part).where(func.lower(Part.IPN) == ipn.lower())).first()
        if other is not None and other.id != part_id:
            raise ValidationError(f"La referencia interna (IPN) «{ipn}» ya está en uso por «{other.name}».")
    other = session.scalars(select(Part).where(func.lower(Part.name) == data["name"].lower(),
                                               Part.revision == data["revision"])).first()
    if other is not None and other.id != part_id:
        raise ValidationError("Ya existe una parte con ese nombre y revisión.")
    if data.get("category_id"):
        cat = session.get(PartCategory, data["category_id"])
        if cat is None:
            raise ValidationError("La categoría no existe.")
        if cat.structural:
            raise ValidationError("No se pueden asignar partes a una categoría estructural.")
    units = (data.get("units") or "und").strip()
    if units not in UNITS:
        raise ValidationError(f"Unidad no reconocida: {units}. Opciones: {', '.join(UNITS)}")
    data["units"] = units
    data["minimum_stock"] = non_negative(data.get("minimum_stock") or 0, "existencia mínima")
    return data


def create_part(session: Session, user: User | None = None, **data) -> Part:
    require(user, "edit")
    data = {k: v for k, v in data.items() if k in PART_FIELDS}
    data = _validate_part(session, data, None)
    if not data.get("default_location_id") and data.get("category_id"):
        data["default_location_id"] = session.get(PartCategory, data["category_id"]).default_location_id
    part = Part(**data)
    session.add(part)
    session.flush()
    return part


def update_part(session: Session, part: Part, user: User | None = None, **changes) -> Part:
    require(user, "edit")
    data = {k: getattr(part, k) for k in PART_FIELDS}
    data.update({k: v for k, v in changes.items() if k in PART_FIELDS})
    data = _validate_part(session, data, part.id)
    if part.trackable and not data["trackable"] and session.scalar(
            select(func.count(StockItem.id)).where(StockItem.part_id == part.id, StockItem.serial.is_not(None))):
        raise ValidationError("La parte tiene existencias serializadas; no puede dejar de ser rastreable.")
    if part.assembly and not data["assembly"] and part.bom_items:
        raise ValidationError("La parte tiene lista de materiales; elimínela antes de quitar la marca de ensamble.")
    for k, v in data.items():
        setattr(part, k, v)
    session.flush()
    return part


def search_parts(session: Session, text: str = "", category_id: int | None = None, include_subcategories=True,
                 active_only: bool = False) -> list[Part]:
    q = select(Part)
    if text:
        like = f"%{text.strip()}%"
        q = q.where(or_(Part.name.ilike(like), Part.IPN.ilike(like), Part.description.ilike(like),
                        Part.keywords.ilike(like)))
    if category_id:
        ids = descendant_ids(session, PartCategory, category_id) if include_subcategories else [category_id]
        q = q.where(Part.category_id.in_(ids))
    if active_only:
        q = q.where(Part.active.is_(True))
    return list(session.scalars(q.order_by(Part.name)))


def stock_totals(session: Session) -> dict[int, Decimal]:
    """Existencia disponible por parte (estados disponibles, en bodega, no consumida ni despachada)."""
    rows = session.execute(
        select(StockItem.part_id, func.coalesce(func.sum(StockItem.quantity), 0))
        .where(StockItem.status.in_([int(c) for c in AVAILABLE_STOCK_CODES]), StockItem.customer_id.is_(None),
               StockItem.consumed_by_id.is_(None), StockItem.location_id.is_not(None))
        .group_by(StockItem.part_id)).all()
    return {pid: Decimal(str(q)) for pid, q in rows}


def on_order_totals(session: Session) -> dict[int, Decimal]:
    """Cantidad pendiente por recibir en OC abiertas, convertida a unidades base."""
    rows = session.execute(
        select(SupplierPart.part_id, PurchaseOrderLine.quantity, PurchaseOrderLine.received,
               SupplierPart.pack_quantity)
        .join(PurchaseOrderLine.supplier_part).join(PurchaseOrderLine.order)
        .where(PurchaseOrder.status.in_([int(c) for c in OPEN_PO_CODES]))).all()
    out: dict[int, Decimal] = {}
    for pid, qty, rec, pack in rows:
        pend = max(Decimal(str(qty)) - Decimal(str(rec or 0)), Decimal(0)) * Decimal(str(pack or 1))
        out[pid] = out.get(pid, Decimal(0)) + pend
    return out


def low_stock_parts(session: Session) -> list[tuple[Part, Decimal, Decimal]]:
    totals, on_order = stock_totals(session), on_order_totals(session)
    out = []
    for p in session.scalars(select(Part).where(Part.active.is_(True), Part.minimum_stock > 0)):
        have = totals.get(p.id, Decimal(0))
        if have < Decimal(str(p.minimum_stock)):
            out.append((p, have, on_order.get(p.id, Decimal(0))))
    return out


# ---------------------------------------------------------------- BOM
def _bom_contains(session: Session, assembly_id: int, target_id: int, seen: set[int] | None = None) -> bool:
    """¿target aparece (directa o indirectamente) en la BOM de assembly?"""
    seen = seen or set()
    if assembly_id in seen:
        return False
    seen.add(assembly_id)
    for sub_id in session.scalars(select(BomItem.sub_part_id).where(BomItem.assembly_id == assembly_id)):
        if sub_id == target_id or _bom_contains(session, sub_id, target_id, seen):
            return True
    return False


def add_bom_item(session: Session, assembly: Part, sub_part: Part, quantity, reference: str = "",
                 optional: bool = False, note: str = "", user: User | None = None) -> BomItem:
    require(user, "edit")
    if not assembly.assembly:
        raise ValidationError("La parte no está marcada como ensamble.")
    if not sub_part.component:
        raise ValidationError(f"«{sub_part.name}» no está marcada como componente.")
    if sub_part.id == assembly.id or _bom_contains(session, sub_part.id, assembly.id):
        raise ValidationError("Referencia circular: el componente contiene al ensamble en su propia BOM.")
    if session.scalars(select(BomItem).where(BomItem.assembly_id == assembly.id,
                                             BomItem.sub_part_id == sub_part.id)).first():
        raise ValidationError("Ese componente ya está en la BOM; edite la cantidad existente.")
    item = BomItem(assembly_id=assembly.id, sub_part_id=sub_part.id, quantity=positive(quantity),
                   reference=reference, optional=optional, note=note)
    session.add(item)
    session.flush()
    return item


def remove_bom_item(session: Session, item: BomItem, user: User | None = None) -> None:
    require(user, "edit")
    session.delete(item)
    session.flush()
