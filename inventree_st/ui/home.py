"""Inicio: lo que requiere atención hoy."""

import streamlit as st
from sqlalchemy import func, select

from ..models import Part, PurchaseOrder, SalesOrder, StockItem
from ..services import parts as psvc
from ..services import requisitions as rsvc
from ..services import stock as stsvc
from ..status import OPEN_PO_CODES, PurchaseOrderStatus, SalesOrderStatus, StockHistoryCode
from .common import db, q, table


def render():
    s = db()
    st.title("Inicio")
    st.caption("Resumen operativo: qué falta, qué está pendiente de aprobar y qué se ha movido.")

    low = psvc.low_stock_parts(s)
    pending_req = rsvc.pending_for_approval(s)
    open_po = s.scalar(select(func.count(PurchaseOrder.id)).where(
        PurchaseOrder.status.in_([int(c) for c in OPEN_PO_CODES]))) or 0
    open_so = s.scalar(select(func.count(SalesOrder.id)).where(
        SalesOrder.status.in_([int(SalesOrderStatus.PENDING), int(SalesOrderStatus.IN_PROGRESS)]))) or 0

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Partes bajo el mínimo", len(low))
    c2.metric("Requisiciones por aprobar", len(pending_req))
    c3.metric("Órdenes de compra abiertas", open_po)
    c4.metric("Órdenes de venta abiertas", open_so)

    st.subheader("Partes bajo el mínimo")
    st.caption("«Faltante neto» descuenta lo que ya está pedido en órdenes de compra abiertas. "
               "Si es mayor que cero, conviene crear una requisición.")
    table([{"id": p.id, "Parte": p.full_name, "Unidad": p.units, "Mínimo": q(p.minimum_stock),
            "Disponible": q(have), "En pedido": q(on_order),
            "Faltante neto": q(max(p.minimum_stock - have - on_order, 0))} for p, have, on_order in low],
          key="home_low", select=False)

    left, right = st.columns(2)
    with left:
        st.subheader("Pendientes de aprobación")
        table([{"id": r.id, "Referencia": r.reference, "Área": r.department, "Solicitó": r.requested_by,
                "Enviada": r.submitted_at.strftime("%Y-%m-%d %H:%M") if r.submitted_at else ""}
               for r in pending_req], key="home_req", select=False)
    with right:
        st.subheader("Órdenes de compra por recibir")
        pos = s.scalars(select(PurchaseOrder).where(PurchaseOrder.status == int(PurchaseOrderStatus.PLACED))
                        .order_by(PurchaseOrder.target_date)).all()
        table([{"id": p.id, "Referencia": p.reference, "Proveedor": p.supplier.name,
                "Fecha objetivo": p.target_date or "", "Líneas pendientes": sum(1 for ln in p.lines if ln.pending > 0)}
               for p in pos], key="home_po", select=False)

    st.subheader("Últimos movimientos")
    rows = []
    for t in stsvc.recent_tracking(s, 25):
        item = s.get(StockItem, t.item_id)
        part = s.get(Part, t.part_id)
        rows.append({"id": t.id, "Fecha": t.date.strftime("%Y-%m-%d %H:%M"), "Movimiento": StockHistoryCode.label_of(t.code),
                     "Parte": part.full_name if part else "", "Ítem": f"#{t.item_id}",
                     "Serie/Lote": (item.serial or item.batch) if item else "", "Usuario": t.user, "Notas": t.notes})
    table(rows, key="home_track", select=False)
