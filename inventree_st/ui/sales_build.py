"""Órdenes de venta y órdenes de construcción."""

from decimal import Decimal

import streamlit as st
from sqlalchemy import select

from ..models import BuildOrder, Company, Part, SalesOrder, SalesOrderLine
from ..services import build as bsvc
from ..services import sales as ssvc
from ..services import stock as stsvc
from ..status import BuildStatus as BS
from ..status import SalesOrderStatus as SOS
from .common import act, allowed, db, money, pick_company, pick_location, pick_part, q, table


# ---------------------------------------------------------------- ventas
def render_sales():
    s = db()
    st.title("Órdenes de venta")
    st.caption("Versión simplificada: se despacha directamente desde existencias (FEFO/FIFO). "
               "No incluye asignación previa, envíos múltiples ni devoluciones.")
    if allowed("edit"):
        with st.expander("➕ Nueva orden de venta"):
            with st.form("so_new", clear_on_submit=True):
                c1, c2, c3 = st.columns(3)
                with c1:
                    cust = pick_company("Cliente", "so_cust", role="customer")
                cref = c2.text_input("Referencia del cliente")
                target = c3.date_input("Fecha compromiso", value=None)
                desc = st.text_input("Descripción")
                if st.form_submit_button("Crear", type="primary") and cust:
                    act(lambda s, u: ssvc.create_sales_order(s, s.get(Company, cust), description=desc,
                                                             customer_reference=cref, target_date=target, user=u),
                        lambda so: f"Orden {so.reference} creada.")
    sos = s.scalars(select(SalesOrder).order_by(SalesOrder.id.desc())).all()
    sid = table([{"id": o.id, "Referencia": o.reference, "Cliente": o.customer.name, "Estado": SOS.label_of(o.status),
                  "Ref. cliente": o.customer_reference, "Compromiso": o.target_date or "",
                  "Despacho": o.shipment_date or ""} for o in sos], key="so_table")
    if not sid:
        return
    so = s.get(SalesOrder, sid)
    st.divider()
    st.subheader(f"{so.reference} · {so.customer.name} · {SOS.label_of(so.status)}")
    table([{"id": ln.id, "Parte": ln.part.full_name, "Cantidad": q(ln.quantity), "Despachado": q(ln.shipped),
            "Pendiente": q(ln.pending), "Precio": money(ln.sale_price, so.customer.currency),
            "Disponible": q(sum((i.quantity for i in stsvc.available_items_fifo(s, ln.part_id)), Decimal(0)))}
           for ln in so.lines], key=f"sol_{sid}", select=False)
    if not allowed("edit"):
        return
    if so.status in (SOS.PENDING, SOS.IN_PROGRESS, SOS.ON_HOLD):
        with st.form(f"sol_new_{sid}", clear_on_submit=True):
            st.markdown("**Agregar línea**")
            c1, c2, c3 = st.columns([3, 1, 1])
            with c1:
                pid = pick_part("Parte", f"sol_part_{sid}", where=lambda p: p.salable)
            qty = c2.number_input("Cantidad", min_value=0.0, value=1.0)
            price = c3.number_input("Precio unitario", min_value=0.0, value=None)
            if st.form_submit_button("Agregar", type="primary") and pid:
                act(lambda s, u: ssvc.add_sales_line(s, s.get(SalesOrder, sid), s.get(Part, pid), qty, price, user=u),
                    "Línea agregada.")
    pending = [ln for ln in so.lines if ln.pending > 0]
    if pending and so.status in (SOS.PENDING, SOS.IN_PROGRESS):
        st.markdown("### Despachar")
        lopts = {ln.id: f"{ln.part.full_name} — pendiente {q(ln.pending)}" for ln in pending}
        lid = st.selectbox("Línea", list(lopts), format_func=lopts.get, key=f"ship_line_{sid}")
        line = s.get(SalesOrderLine, lid)
        with st.form(f"ship_{sid}_{lid}", clear_on_submit=True):
            c1, c2 = st.columns(2)
            qty = c1.number_input("Cantidad a despachar", min_value=0.0, value=float(line.pending))
            with c2:
                loc = pick_location("Despachar desde (vacío = cualquier bodega)", f"ship_loc_{sid}_{lid}",
                                    allow_none=True, storable_only=False)
            notes = st.text_input("Notas (guía, transportador...)")
            if st.form_submit_button("Despachar", type="primary"):
                act(lambda s, u: ssvc.ship_line(s, s.get(SalesOrderLine, lid), qty, location_id=loc, notes=notes,
                                                user=u), lambda items: f"Despachados {len(items)} ítem(s).")
    c1, c2 = st.columns(2)
    if so.status == SOS.SHIPPED and c1.button("Completar orden", type="primary", key=f"so_done_{sid}"):
        act(lambda s, u: ssvc.complete_sales_order(s, s.get(SalesOrder, sid), user=u), "Orden completada.")
    if so.status in (SOS.PENDING, SOS.ON_HOLD) and c2.button("Cancelar orden", key=f"so_cancel_{sid}"):
        act(lambda s, u: ssvc.cancel_sales_order(s, s.get(SalesOrder, sid), user=u), "Orden cancelada.")


# ---------------------------------------------------------------- construcción
def render_builds():
    s = db()
    st.title("Fabricación")
    st.caption("Órdenes de construcción: consumen componentes según la BOM del ensamble y generan producto "
               "terminado con trazabilidad. La BOM se define en «Partes».")
    if allowed("edit"):
        with st.expander("➕ Nueva orden de construcción"):
            with st.form("build_new", clear_on_submit=True):
                c1, c2 = st.columns([3, 1])
                with c1:
                    pid = pick_part("Ensamble", "build_part", where=lambda p: p.assembly)
                qty = c2.number_input("Cantidad", min_value=0.0, value=1.0)
                c1, c2 = st.columns(2)
                with c1:
                    src = pick_location("Tomar componentes de (vacío = todas)", "build_src", allow_none=True,
                                        storable_only=False)
                with c2:
                    dest = pick_location("Destino del producto", "build_dest", allow_none=True)
                c1, c2, c3 = st.columns(3)
                title = c1.text_input("Título")
                batch = c2.text_input("Lote de producción")
                target = c3.date_input("Fecha objetivo", value=None)
                if st.form_submit_button("Crear", type="primary") and pid:
                    act(lambda s, u: bsvc.create_build(s, s.get(Part, pid), qty, title=title, source_location_id=src,
                                                       destination_id=dest, batch=batch, target_date=target, user=u),
                        lambda b: f"Orden {b.reference} creada.")
    builds = s.scalars(select(BuildOrder).order_by(BuildOrder.id.desc())).all()
    bid = table([{"id": b.id, "Referencia": b.reference, "Ensamble": b.part.full_name, "Estado": BS.label_of(b.status),
                  "Cantidad": q(b.quantity), "Completado": q(b.completed), "Lote": b.batch,
                  "Objetivo": b.target_date or ""} for b in builds], key="build_table")
    if not bid:
        return
    b = s.get(BuildOrder, bid)
    st.divider()
    st.subheader(f"{b.reference} · {b.part.full_name} · {BS.label_of(b.status)}")
    remaining = Decimal(b.quantity) - Decimal(b.completed or 0)
    st.markdown(f"Completado {q(b.completed)} de {q(b.quantity)} · Componentes desde: "
                f"{b.source_location.pathstring if b.source_location else 'todas las bodegas'} · Destino: "
                f"{b.destination.pathstring if b.destination else '—'}")
    if remaining > 0:
        st.markdown(f"**Requerimiento para lo que falta ({q(remaining)} und):**")
        table([{"id": r["bom"].id, "Componente": r["part"].full_name, "Requerido": q(r["required"]),
                "Disponible": q(r["available"]), "Opcional": "Sí" if r["optional"] else "",
                "Suficiente": "✅" if r["ok"] else "❌"} for r in bsvc.requirements(s, b, remaining)],
              key=f"breq_{bid}", select=False)
    if not allowed("edit"):
        return
    c1, c2 = st.columns(2)
    if b.status in (BS.PENDING, BS.ON_HOLD) and c1.button("Iniciar producción", type="primary", key=f"b_start_{bid}"):
        act(lambda s, u: bsvc.start_build(s, s.get(BuildOrder, bid), user=u), "Producción iniciada.")
    if b.status not in (BS.COMPLETE, BS.CANCELLED) and c2.button("Cancelar orden", key=f"b_cancel_{bid}"):
        act(lambda s, u: bsvc.cancel_build(s, s.get(BuildOrder, bid), user=u), "Orden cancelada.")
    if b.status == BS.PRODUCTION and remaining > 0:
        with st.form(f"b_complete_{bid}", clear_on_submit=True):
            st.markdown("**Registrar producción terminada**")
            qty = st.number_input("Cantidad terminada", min_value=0.0, value=float(remaining))
            serials = ""
            if b.part.trackable:
                serials = st.text_input("Seriales del producto", help=f"Siguiente libre: {stsvc.next_serial(s, b.part)}")
            notes = st.text_input("Notas")
            if st.form_submit_button("Registrar y consumir componentes", type="primary"):
                act(lambda s, u: bsvc.complete_build_output(s, s.get(BuildOrder, bid), qty, serials=serials or None,
                                                            notes=notes, user=u),
                    lambda outs: f"Producción registrada: {len(outs)} ítem(s).")
