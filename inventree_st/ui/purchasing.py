"""Empresas, partes de proveedor y órdenes de compra."""

from decimal import Decimal

import streamlit as st
from sqlalchemy import select

from ..models import Company, Part, PurchaseOrder, PurchaseOrderLine, SupplierPart
from ..services import companies as csvc
from ..services import purchasing as posvc
from ..services import stock as stsvc
from ..status import PurchaseOrderStatus as POS
from ..status import StockStatus
from .common import act, allowed, db, money, pick_company, pick_location, pick_part, q, table

COMPANY_KEYS = ["name", "tax_id", "description", "contact", "email", "phone", "website", "address", "currency"]
COMPANY_LABELS = {"name": "Nombre *", "tax_id": "NIT / identificación", "description": "Descripción",
                  "contact": "Contacto", "email": "Correo", "phone": "Teléfono", "website": "Sitio web",
                  "address": "Dirección", "currency": "Moneda (ISO)"}


def _company_form(key: str, c: Company | None = None):
    with st.form(key, clear_on_submit=c is None):
        cols = st.columns(3)
        data = {}
        for i, k in enumerate(COMPANY_KEYS):
            default = getattr(c, k) if c else ("COP" if k == "currency" else "")
            data[k] = cols[i % 3].text_input(COMPANY_LABELS[k], value=default or "")
        c1, c2, c3, c4 = st.columns(4)
        data["is_supplier"] = c1.checkbox("Proveedor", c.is_supplier if c else True)
        data["is_customer"] = c2.checkbox("Cliente", c.is_customer if c else False)
        data["is_manufacturer"] = c3.checkbox("Fabricante", c.is_manufacturer if c else False)
        data["active"] = c4.checkbox("Activa", c.active if c else True)
        if st.form_submit_button("Guardar" if c else "Crear empresa", type="primary"):
            return data
    return None


def render_companies():
    s = db()
    st.title("Empresas")
    st.caption("Proveedores, clientes y fabricantes. Aquí se registran las partes de proveedor (SKU, empaque y costo).")
    if allowed("edit"):
        with st.expander("➕ Nueva empresa"):
            data = _company_form("company_new")
            if data:
                act(lambda s, u: csvc.create_company(s, user=u, **data), f"Empresa «{data['name']}» creada.")
    flt = st.segmented_control("Mostrar", ["Todas", "Proveedores", "Clientes", "Fabricantes"], default="Todas")
    cs = s.scalars(select(Company).order_by(Company.name)).all()
    cs = [c for c in cs if flt in (None, "Todas") or (flt == "Proveedores" and c.is_supplier)
          or (flt == "Clientes" and c.is_customer) or (flt == "Fabricantes" and c.is_manufacturer)]
    roles = lambda c: ", ".join(r for r, f in [("Proveedor", c.is_supplier), ("Cliente", c.is_customer),  # noqa: E731
                                                ("Fabricante", c.is_manufacturer)] if f)
    cid = table([{"id": c.id, "Nombre": c.name, "NIT": c.tax_id, "Roles": roles(c), "Contacto": c.contact,
                  "Correo": c.email, "Teléfono": c.phone, "Moneda": c.currency, "Activa": "Sí" if c.active else "No"}
                 for c in cs], key="company_table")
    if not cid:
        return
    c = s.get(Company, cid)
    st.divider()
    st.subheader(c.name)
    tabs = st.tabs(["Partes de proveedor", "Órdenes de compra", "Editar"])
    with tabs[0]:
        table([{"id": sp.id, "SKU": sp.SKU, "Parte": sp.part.full_name, "Fabricante": sp.manufacturer, "MPN": sp.MPN,
                "Empaque": sp.packaging, "Und. por empaque": q(sp.pack_quantity),
                "Costo por empaque": money(sp.base_cost, c.currency), "Principal": "Sí" if sp.primary else "",
                "Activa": "Sí" if sp.active else "No"} for sp in c.supplied_parts], key=f"sp_{cid}", select=False)
        if c.is_supplier and allowed("edit"):
            with st.form(f"sp_new_{cid}", clear_on_submit=True):
                st.markdown("**Nueva parte de proveedor**")
                c1, c2 = st.columns([3, 2])
                with c1:
                    pid = pick_part("Parte", f"sp_part_{cid}", where=lambda p: p.purchaseable)
                sku = c2.text_input("SKU del proveedor *")
                c1, c2, c3, c4 = st.columns(4)
                pack = c1.number_input("Unidades por empaque", min_value=0.0, value=1.0,
                                       help="Ej.: caja de 100 tornillos → 100")
                packaging = c2.text_input("Empaque", placeholder="Caja x100")
                cost = c3.number_input(f"Costo por empaque ({c.currency})", min_value=0.0, value=None)
                lead = c4.number_input("Tiempo de entrega (días)", min_value=0, value=None, step=1)
                c1, c2, c3 = st.columns(3)
                manu = c1.text_input("Fabricante")
                mpn = c2.text_input("Código del fabricante (MPN)")
                primary = c3.checkbox("Proveedor principal de la parte")
                if st.form_submit_button("Agregar", type="primary") and pid:
                    act(lambda s, u: csvc.create_supplier_part(
                        s, s.get(Part, pid), s.get(Company, cid), sku, pack_quantity=pack, base_cost=cost,
                        manufacturer=manu, MPN=mpn, packaging=packaging, lead_time_days=lead, primary=primary, user=u),
                        "Parte de proveedor creada.")
    with tabs[1]:
        pos = s.scalars(select(PurchaseOrder).where(PurchaseOrder.supplier_id == cid)
                        .order_by(PurchaseOrder.id.desc())).all()
        table([{"id": p.id, "Referencia": p.reference, "Estado": POS.label_of(p.status), "Descripción": p.description,
                "Total": money(posvc.order_total(p), c.currency)} for p in pos], key=f"cpo_{cid}", select=False)
    with tabs[2]:
        if allowed("edit"):
            data = _company_form(f"company_edit_{cid}", c)
            if data:
                act(lambda s, u: csvc.update_company(s, s.get(Company, cid), user=u, **data), "Empresa actualizada.")


# ---------------------------------------------------------------- órdenes de compra
def render_purchase_orders():
    s = db()
    st.title("Órdenes de compra")
    st.caption("Ciclo: Pendiente → Emitida → Completa. Recibir mercancía crea existencias con su trazabilidad.")
    if allowed("edit"):
        with st.expander("➕ Nueva orden de compra"):
            with st.form("po_new", clear_on_submit=True):
                c1, c2 = st.columns(2)
                with c1:
                    sup = pick_company("Proveedor", "po_new_sup")
                with c2:
                    dest = pick_location("Ubicación de recepción", "po_new_dest", allow_none=True)
                c1, c2, c3 = st.columns(3)
                desc = c1.text_input("Descripción")
                sref = c2.text_input("Referencia del proveedor (cotización)")
                target = c3.date_input("Fecha objetivo", value=None)
                if st.form_submit_button("Crear", type="primary") and sup:
                    act(lambda s, u: posvc.create_purchase_order(s, s.get(Company, sup), description=desc,
                                                                 supplier_reference=sref, destination_id=dest,
                                                                 target_date=target, user=u),
                        lambda po: f"Orden {po.reference} creada. Selecciónala para agregar líneas.")
    statuses = POS.choices()
    sel = st.multiselect("Estados", list(statuses), format_func=statuses.get,
                         default=[int(POS.PENDING), int(POS.PLACED), int(POS.ON_HOLD)])
    pos = s.scalars(select(PurchaseOrder).where(PurchaseOrder.status.in_(sel or list(statuses)))
                    .order_by(PurchaseOrder.id.desc())).all()
    pid = table([{"id": p.id, "Referencia": p.reference, "Proveedor": p.supplier.name, "Estado": POS.label_of(p.status),
                  "Descripción": p.description, "Emitida": p.issue_date or "", "Objetivo": p.target_date or "",
                  "Avance": _progress(p), "Total": money(posvc.order_total(p), p.supplier.currency)} for p in pos],
                key="po_table")
    if pid:
        _po_detail(s.get(PurchaseOrder, pid))


def _progress(po: PurchaseOrder) -> str:
    total = sum((Decimal(ln.quantity) for ln in po.lines), Decimal(0))
    rec = sum((min(Decimal(ln.received or 0), Decimal(ln.quantity)) for ln in po.lines), Decimal(0))
    return f"{int(rec / total * 100)} %" if total else "—"


def _po_detail(po: PurchaseOrder):
    s = db()
    poid = po.id
    st.divider()
    st.subheader(f"{po.reference} · {po.supplier.name}")
    st.markdown(f"Estado: **{POS.label_of(po.status)}** · Creada por {po.created_by or '—'} · "
                f"Recepción en: {po.destination.pathstring if po.destination else 'ubicación por defecto de la parte'}")
    reqs = sorted({ln.requisition_line.requisition.reference for ln in po.lines if ln.requisition_line})
    if reqs:
        st.markdown("Origen: requisición " + ", ".join(f"**{r}**" for r in reqs))
    cur = po.supplier.currency
    table([{"id": ln.id, "SKU": ln.supplier_part.SKU, "Parte": ln.supplier_part.part.full_name,
            "Empaque": ln.supplier_part.packaging or f"x{q(ln.supplier_part.pack_quantity)}",
            "Pedido": q(ln.quantity), "Recibido": q(ln.received), "Pendiente": q(ln.pending),
            "Precio": money(ln.purchase_price, cur),
            "Subtotal": money(Decimal(ln.quantity) * Decimal(ln.purchase_price) if ln.purchase_price is not None
                              else None, cur), "Notas": ln.notes} for ln in po.lines], key=f"pol_{poid}", select=False)
    st.markdown(f"**Total: {money(posvc.order_total(po), cur)}**")
    if not allowed("edit"):
        return

    cols = st.columns(5)
    if po.status in (POS.PENDING, POS.ON_HOLD) and cols[0].button("Emitir orden", type="primary", key=f"place_{poid}"):
        act(lambda s, u: posvc.place_order(s, s.get(PurchaseOrder, poid), user=u), "Orden emitida.")
    if po.status in (POS.PENDING, POS.PLACED) and cols[1].button("Poner en espera", key=f"hold_{poid}"):
        act(lambda s, u: posvc.hold_order(s, s.get(PurchaseOrder, poid), user=u), "Orden en espera.")
    if po.status == POS.PLACED:
        force = cols[3].checkbox("Cerrar con pendientes", key=f"force_{poid}")
        if cols[2].button("Completar", key=f"complete_{poid}"):
            act(lambda s, u: posvc.complete_order(s, s.get(PurchaseOrder, poid), force=force, user=u),
                "Orden completada.")
    if po.status not in (POS.COMPLETE, POS.CANCELLED) and cols[4].button("Cancelar orden", key=f"cancel_{poid}"):
        act(lambda s, u: posvc.cancel_order(s, s.get(PurchaseOrder, poid), user=u), "Orden cancelada.")

    if po.status in (POS.PENDING, POS.ON_HOLD):
        sps = [sp for sp in s.scalars(select(SupplierPart).where(SupplierPart.supplier_id == po.supplier_id,
                                                                 SupplierPart.active.is_(True)))]
        if not sps:
            st.warning("El proveedor no tiene partes de proveedor registradas. Agrégalas en «Empresas».")
        else:
            with st.form(f"pol_new_{poid}", clear_on_submit=True):
                st.markdown("**Agregar línea**")
                opts = {sp.id: f"{sp.SKU} · {sp.part.full_name} ({sp.packaging or 'x' + q(sp.pack_quantity)})"
                        for sp in sps}
                c1, c2, c3 = st.columns([3, 1, 1])
                spid = c1.selectbox("Parte de proveedor", list(opts), format_func=opts.get)
                qty = c2.number_input("Cantidad (empaques)", min_value=0.0, value=1.0)
                price = c3.number_input("Precio por empaque", min_value=0.0, value=None,
                                        help="Vacío = costo registrado del proveedor")
                notes = st.text_input("Notas")
                if st.form_submit_button("Agregar línea", type="primary"):
                    act(lambda s, u: posvc.add_line(s, s.get(PurchaseOrder, poid), s.get(SupplierPart, spid), qty,
                                                    purchase_price=price, notes=notes, user=u), "Línea agregada.")
            if po.lines:
                lopts = {ln.id: f"{ln.supplier_part.SKU} · {q(ln.quantity)}" for ln in po.lines}
                c1, c2 = st.columns([3, 1])
                rm = c1.selectbox("Quitar línea", list(lopts), format_func=lopts.get, key=f"pol_rm_{poid}")
                if c2.button("Quitar", key=f"pol_rm_btn_{poid}"):
                    act(lambda s, u: posvc.remove_line(s, s.get(PurchaseOrderLine, rm), user=u), "Línea quitada.")

    if po.status == POS.PLACED:
        pending = [ln for ln in po.lines if ln.pending > 0]
        if pending:
            st.markdown("### Recibir mercancía")
            lopts = {ln.id: f"{ln.supplier_part.SKU} · {ln.supplier_part.part.name} — pendiente {q(ln.pending)}"
                     for ln in pending}
            lid = st.selectbox("Línea", list(lopts), format_func=lopts.get, key=f"rcv_line_{poid}")
            line = s.get(PurchaseOrderLine, lid)
            part = line.supplier_part.part
            with st.form(f"rcv_{poid}_{lid}", clear_on_submit=True):
                c1, c2, c3 = st.columns(3)
                qty = c1.number_input(f"Empaques recibidos (x{q(line.supplier_part.pack_quantity)} {part.units})",
                                      min_value=0.0, value=float(line.pending))
                with c2:
                    default_loc = line.destination_id or po.destination_id or part.default_location_id
                    loc = pick_location("Ubicación", f"rcv_loc_{poid}_{lid}", default_loc)
                statuses = StockStatus.choices()
                status = c3.selectbox("Estado", list(statuses), format_func=statuses.get, key=f"rcv_st_{poid}_{lid}")
                c1, c2 = st.columns(2)
                batch = c1.text_input("Lote")
                expiry = c2.date_input("Vencimiento", value=None)
                serials = ""
                if part.trackable:
                    serials = st.text_input("Seriales (uno por unidad recibida)",
                                            help=f"Siguiente libre: {stsvc.next_serial(s, part)}")
                over = st.checkbox("Permitir recibir más de lo pedido")
                notes = st.text_input("Notas de recepción")
                if st.form_submit_button("Registrar recepción", type="primary"):
                    act(lambda s, u: posvc.receive_line(s, s.get(PurchaseOrderLine, lid), qty, loc, batch=batch,
                                                        serials=serials, status=status, expiry_date=expiry, notes=notes,
                                                        allow_over_receive=over, user=u),
                        lambda items: f"Recepción registrada: {len(items)} ítem(s) de stock creados.")
