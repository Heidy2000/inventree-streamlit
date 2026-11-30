"""Requisiciones y aprobaciones (funcionalidad propia, no existe en InvenTree)."""

import streamlit as st
from sqlalchemy import select

from ..models import Part, Requisition, RequisitionLine
from ..services import companies as csvc
from ..services import parts as psvc
from ..services import requisitions as rsvc
from ..status import RequisitionStatus as R
from ..status import Role
from .common import act, allowed, current_user, db, money, pick_location, pick_part, q, table


def _req_rows(reqs):
    return [{"id": r.id, "Referencia": r.reference, "Área": r.department, "Solicitó": r.requested_by,
             "Estado": R.label_of(r.status), "Líneas": len(r.lines), "Necesaria para": r.needed_by or "",
             "Decidió": r.decided_by or "", "Fecha decisión": r.decided_at.strftime("%Y-%m-%d %H:%M")
             if r.decided_at else ""} for r in reqs]


def _lines_table(req: Requisition, key: str):
    totals = psvc.stock_totals(db())
    table([{"id": ln.id, "Parte": ln.part.full_name, "Cantidad": q(ln.quantity), "Unidad": ln.part.units,
            "Disponible hoy": q(totals.get(ln.part_id, 0)),
            "Proveedor sugerido": ln.supplier_part.supplier.name if ln.supplier_part else "",
            "Notas": ln.notes} for ln in req.lines], key=key, select=False)


def _header(req: Requisition):
    st.markdown(f"**{req.reference}** · Área: {req.department} · Solicitó: {req.requested_by} · "
                f"Estado: **{R.label_of(req.status)}**")
    if req.justification:
        st.markdown(f"Justificación: {req.justification}")
    if req.decided_by:
        verb = "Aprobó" if req.status in (R.APPROVED, R.ORDERED) else "Rechazó"
        st.markdown(f"{verb}: **{req.decided_by}** el {req.decided_at:%Y-%m-%d %H:%M}"
                    + (f" · Nota: {req.decision_notes}" if req.decision_notes else ""))


def render_requisitions():
    s = db()
    me = current_user()
    st.title("Requisiciones")
    st.caption("Un área solicita partes o insumos. La solicitud pasa a aprobación y, aprobada, se convierte en "
               "órdenes de compra (una por proveedor) que conservan el vínculo con la requisición.")
    if allowed("request"):
        with st.expander("➕ Nueva requisición"):
            with st.form("req_new", clear_on_submit=True):
                c1, c2 = st.columns(2)
                dept = c1.text_input("Área solicitante *", value=me.department if me else "")
                needed = c2.date_input("Necesaria para", value=None)
                just = st.text_area("Justificación", height=80)
                if st.form_submit_button("Crear borrador", type="primary"):
                    act(lambda s, u: rsvc.create_requisition(s, dept, justification=just, needed_by=needed, user=u),
                        lambda r: f"{r.reference} creada. Selecciónala para agregar líneas.")

    q_ = select(Requisition).order_by(Requisition.id.desc())
    mine_only = me is not None and me.role == Role.REQUESTER
    if mine_only:
        q_ = q_.where(Requisition.requested_by == me.username)
        st.caption("Ves solo tus requisiciones.")
    statuses = R.choices()
    sel = st.multiselect("Estados", list(statuses), format_func=statuses.get,
                         default=[int(R.DRAFT), int(R.SUBMITTED), int(R.APPROVED)])
    reqs = [r for r in s.scalars(q_) if not sel or r.status in sel]
    rid = table(_req_rows(reqs), key="req_table")
    if not rid:
        return
    req = s.get(Requisition, rid)
    st.divider()
    _header(req)
    _lines_table(req, f"reql_{rid}")
    owner = me is None or me.role == Role.ADMIN or req.requested_by == me.username

    if req.status == R.DRAFT and owner and allowed("request"):
        with st.form(f"reql_new_{rid}", clear_on_submit=True):
            st.markdown("**Agregar línea**")
            c1, c2 = st.columns([3, 1])
            with c1:
                pid = pick_part("Parte", f"reql_part_{rid}", where=lambda p: p.purchaseable)
            qty = c2.number_input("Cantidad (unidad de la parte)", min_value=0.0, value=1.0)
            notes = st.text_input("Notas (uso, especificación...)")
            if st.form_submit_button("Agregar", type="primary") and pid:
                act(lambda s, u: rsvc.add_requisition_line(s, s.get(Requisition, rid), s.get(Part, pid), qty,
                                                           notes=notes, user=u), "Línea agregada.")
        c = st.columns(3)
        if req.lines:
            lopts = {ln.id: f"{ln.part.name} · {q(ln.quantity)}" for ln in req.lines}
            rm = c[0].selectbox("Quitar línea", list(lopts), format_func=lopts.get, key=f"reql_rm_{rid}",
                                label_visibility="collapsed")
            if c[1].button("Quitar línea", key=f"reql_rm_btn_{rid}"):
                act(lambda s, u: rsvc.remove_requisition_line(s, s.get(RequisitionLine, rm), user=u), "Línea quitada.")
        if c[2].button("Enviar a aprobación", type="primary", key=f"req_submit_{rid}"):
            act(lambda s, u: rsvc.submit_requisition(s, s.get(Requisition, rid), user=u),
                "Requisición enviada a aprobación.")

    if req.status in (R.DRAFT, R.SUBMITTED, R.APPROVED) and owner and allowed("request"):
        if st.button("Cancelar requisición", key=f"req_cancel_{rid}"):
            act(lambda s, u: rsvc.cancel_requisition(s, s.get(Requisition, rid), user=u), "Requisición cancelada.")

    if req.status == R.APPROVED and allowed("edit"):
        st.markdown("### Convertir en órdenes de compra")
        st.caption("Elige el proveedor de cada línea. La cantidad se convierte a empaques del proveedor "
                   "redondeando hacia arriba. Se crea una orden Pendiente por proveedor.")
        with st.form(f"req_convert_{rid}"):
            choices = {}
            for ln in req.lines:
                sps = [sp for sp in ln.part.supplier_parts if sp.active]
                if not sps:
                    st.error(f"«{ln.part.name}» no tiene parte de proveedor. Regístrala en «Empresas».")
                    continue
                default = ln.supplier_part or csvc.default_supplier_part(ln.part)
                opts = {sp.id: f"{sp.supplier.name} · {sp.SKU} · x{q(sp.pack_quantity)} · "
                               f"{money(sp.base_cost, sp.supplier.currency)} → "
                               f"{q(rsvc.packs_needed(ln.quantity, sp.pack_quantity))} empaques" for sp in sps}
                ids = list(opts)
                choices[ln.id] = st.selectbox(f"{ln.part.full_name} · {q(ln.quantity)} {ln.part.units}", ids,
                                              format_func=opts.get, index=ids.index(default.id) if default else 0,
                                              key=f"conv_{rid}_{ln.id}")
            dest = pick_location("Ubicación de recepción", f"conv_dest_{rid}", allow_none=True)
            if st.form_submit_button("Crear órdenes de compra", type="primary"):
                act(lambda s, u: rsvc.convert_to_purchase_orders(s, s.get(Requisition, rid), supplier_choices=choices,
                                                                 destination_id=dest, user=u),
                    lambda pos: "Órdenes creadas: " + ", ".join(p.reference for p in pos))

    if req.status == R.ORDERED:
        pos = rsvc.purchase_orders_of(req)
        st.markdown("Órdenes de compra generadas: " + ", ".join(f"**{p.reference}** ({p.supplier.name})"
                                                               for p in pos))


def render_approvals():
    s = db()
    me = current_user()
    st.title("Aprobaciones")
    st.caption("Bandeja de requisiciones pendientes. Se registra quién decide y cuándo. "
               "Nadie puede aprobar su propia requisición.")
    if not allowed("approve"):
        st.info("Este módulo es para usuarios con rol Aprobador o Administrador.")
        return
    pending = rsvc.pending_for_approval(s)
    rid = table(_req_rows(pending), key="appr_table")
    if rid:
        req = s.get(Requisition, rid)
        st.divider()
        _header(req)
        _lines_table(req, f"apprl_{rid}")
        own = me is not None and req.requested_by == me.username
        if own:
            st.warning("Esta requisición es tuya: debe aprobarla otra persona.")
        with st.form(f"appr_form_{rid}", clear_on_submit=True):
            notes = st.text_area("Comentario (obligatorio para rechazar)", height=80)
            c1, c2 = st.columns(2)
            ok = c1.form_submit_button("Aprobar", type="primary", disabled=own)
            ko = c2.form_submit_button("Rechazar", disabled=own)
            if ok:
                act(lambda s, u: rsvc.approve_requisition(s, s.get(Requisition, rid), notes, user=u),
                    f"{req.reference} aprobada.")
            if ko:
                act(lambda s, u: rsvc.reject_requisition(s, s.get(Requisition, rid), notes, user=u),
                    f"{req.reference} rechazada.")
    st.subheader("Decisiones recientes")
    decided = s.scalars(select(Requisition).where(Requisition.decided_at.is_not(None))
                        .order_by(Requisition.decided_at.desc()).limit(30)).all()
    table(_req_rows(decided), key="appr_hist", select=False)


