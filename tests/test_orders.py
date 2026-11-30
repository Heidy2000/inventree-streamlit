from decimal import Decimal

import pytest

from inventree_st.services import build as bsvc
from inventree_st.services import companies as csvc
from inventree_st.services import parts as psvc
from inventree_st.services import purchasing as posvc
from inventree_st.services import requisitions as rsvc
from inventree_st.services import sales as ssvc
from inventree_st.services import stock as stsvc
from inventree_st.services.common import PermissionDenied, ValidationError
from inventree_st.status import BuildStatus, PurchaseOrderStatus, RequisitionStatus, SalesOrderStatus
from inventree_st.status import StockHistoryCode as H


# ---------------------------------------------------------------- compras
def test_purchase_order_flow_with_pack_conversion(session, base):
    po = posvc.create_purchase_order(session, base["sup"], destination_id=base["a"].id)
    assert po.reference == "OC-0001"
    line = posvc.add_line(session, po, base["sp"], 3)  # 3 cajas x100
    assert line.purchase_price == 5000  # toma el costo base
    with pytest.raises(ValidationError):  # no se recibe sin emitir
        posvc.receive_line(session, line, 1)
    posvc.place_order(session, po)
    assert psvc.on_order_totals(session)[base["screw"].id] == 300
    items = posvc.receive_line(session, line, 1, batch="F-77")
    assert items[0].quantity == 100 and items[0].purchase_price == 50  # 5000 / 100
    assert items[0].purchase_order_id == po.id and items[0].tracking[0].code == H.RECEIVED_AGAINST_PURCHASE_ORDER
    assert po.status == PurchaseOrderStatus.PLACED
    with pytest.raises(ValidationError):  # sobre-recepción bloqueada
        posvc.receive_line(session, line, 3)
    posvc.receive_line(session, line, 2)
    assert po.status == PurchaseOrderStatus.COMPLETE  # auto-completa
    assert psvc.stock_totals(session)[base["screw"].id] == 300


def test_supplier_part_must_match_order_supplier(session, base):
    other = csvc.create_company(session, name="Otro", is_supplier=True)
    po = posvc.create_purchase_order(session, other)
    with pytest.raises(ValidationError):
        posvc.add_line(session, po, base["sp"], 1)


def test_receive_serialized(session, base):
    po = posvc.create_purchase_order(session, base["sup"])
    line = posvc.add_line(session, po, base["sp_motor"], 2)
    posvc.place_order(session, po)
    with pytest.raises(ValidationError):
        posvc.receive_line(session, line, 2, base["a"].id, serials="1")
    items = posvc.receive_line(session, line, 2, base["a"].id, serials="A1 A2")
    assert [i.serial for i in items] == ["A1", "A2"]


def test_cannot_edit_placed_order(session, base):
    po = posvc.create_purchase_order(session, base["sup"])
    line = posvc.add_line(session, po, base["sp"], 1)
    posvc.place_order(session, po)
    with pytest.raises(ValidationError):
        posvc.add_line(session, po, base["sp"], 1)
    with pytest.raises(ValidationError):
        posvc.remove_line(session, line)


def test_complete_with_pending_requires_force(session, base):
    po = posvc.create_purchase_order(session, base["sup"])
    posvc.add_line(session, po, base["sp"], 2)
    posvc.place_order(session, po)
    with pytest.raises(ValidationError):
        posvc.complete_order(session, po)
    posvc.complete_order(session, po, force=True)
    assert po.status == PurchaseOrderStatus.COMPLETE


# ---------------------------------------------------------------- requisiciones
def _submitted(session, base, people):
    r = rsvc.create_requisition(session, "Mantenimiento", user=people["requester"])
    rsvc.add_requisition_line(session, r, base["screw"], 250, user=people["requester"])
    rsvc.add_requisition_line(session, r, base["motor"], 2, user=people["requester"])
    rsvc.submit_requisition(session, r, user=people["requester"])
    return r


def test_requisition_full_flow(session, base, people):
    r = _submitted(session, base, people)
    assert r.reference == "REQ-0001" and r.status == RequisitionStatus.SUBMITTED
    assert rsvc.pending_for_approval(session) == [r]
    with pytest.raises(PermissionDenied):
        rsvc.approve_requisition(session, r, user=people["operator"])
    rsvc.approve_requisition(session, r, "OK presupuesto", user=people["approver"])
    assert r.decided_by == "aprobador" and r.decided_at is not None
    orders = rsvc.convert_to_purchase_orders(session, r, destination_id=base["a"].id, user=people["operator"])
    assert r.status == RequisitionStatus.ORDERED and len(orders) == 1  # mismo proveedor
    lines = {ln.supplier_part_id: ln for ln in orders[0].lines}
    assert lines[base["sp"].id].quantity == 3  # 250 und → 3 cajas x100 (hacia arriba)
    assert lines[base["sp_motor"].id].quantity == 2
    assert all(ln.requisition_line.requisition_id == r.id for ln in orders[0].lines)
    assert rsvc.purchase_orders_of(r) == orders


def test_requisition_segregation_of_duties(session, base, people):
    r = rsvc.create_requisition(session, "Compras", user=people["approver"])
    rsvc.add_requisition_line(session, r, base["screw"], 1, user=people["approver"])
    rsvc.submit_requisition(session, r, user=people["approver"])
    with pytest.raises(ValidationError):
        rsvc.approve_requisition(session, r, user=people["approver"])
    rsvc.approve_requisition(session, r, user=people["approver2"])


def test_reject_requires_reason_and_blocks_conversion(session, base, people):
    r = _submitted(session, base, people)
    with pytest.raises(ValidationError):
        rsvc.reject_requisition(session, r, "", user=people["approver"])
    rsvc.reject_requisition(session, r, "Sin presupuesto", user=people["approver"])
    assert r.status == RequisitionStatus.REJECTED
    with pytest.raises(ValidationError):
        rsvc.convert_to_purchase_orders(session, r, user=people["admin"])


def test_requisition_only_owner_edits_and_viewer_cannot_request(session, base, people):
    with pytest.raises(PermissionDenied):
        rsvc.create_requisition(session, "X", user=people["viewer"])
    r = rsvc.create_requisition(session, "X", user=people["requester"])
    with pytest.raises(ValidationError):
        rsvc.add_requisition_line(session, r, base["screw"], 1, user=people["operator"])
    with pytest.raises(ValidationError):
        rsvc.submit_requisition(session, r, user=people["requester"])  # sin líneas


def test_requisition_conversion_needs_supplier_part(session, base, people):
    lonely = psvc.create_part(session, name="Sin proveedor")
    r = rsvc.create_requisition(session, "X", user=people["requester"])
    rsvc.add_requisition_line(session, r, lonely, 1, user=people["requester"])
    rsvc.submit_requisition(session, r, user=people["requester"])
    rsvc.approve_requisition(session, r, user=people["approver"])
    with pytest.raises(ValidationError, match="Sin parte de proveedor"):
        rsvc.convert_to_purchase_orders(session, r, user=people["operator"])
    assert r.status == RequisitionStatus.APPROVED


def test_requisition_splits_by_supplier(session, base, people):
    sup2 = csvc.create_company(session, name="Proveedor 2", is_supplier=True)
    sp2 = csvc.create_supplier_part(session, base["motor"], sup2, "P2-M")
    r = _submitted(session, base, people)
    rsvc.approve_requisition(session, r, user=people["approver"])
    motor_line = [ln for ln in r.lines if ln.part_id == base["motor"].id][0]
    orders = rsvc.convert_to_purchase_orders(session, r, supplier_choices={motor_line.id: sp2.id},
                                             user=people["operator"])
    assert sorted(o.supplier.name for o in orders) == ["Proveedor 1", "Proveedor 2"]


# ---------------------------------------------------------------- ventas
def test_sales_ship_fifo_and_split(session, base):
    base["screw"].salable = True
    cust = csvc.create_company(session, name="Cliente", is_supplier=False, is_customer=True)
    [old] = stsvc.create_stock(session, base["screw"], 30, base["a"].id)
    [new] = stsvc.create_stock(session, base["screw"], 50, base["b"].id)
    so = ssvc.create_sales_order(session, cust)
    line = ssvc.add_sales_line(session, so, base["screw"], 60)
    with pytest.raises(ValidationError):
        ssvc.ship_line(session, line, 100)
    shipped = ssvc.ship_line(session, line, 40)
    assert so.status == SalesOrderStatus.IN_PROGRESS
    assert old.quantity == 30 and old.customer_id == cust.id  # el más antiguo completo
    assert new.quantity == 40 and shipped[1].quantity == 10 and shipped[1].parent_id == new.id
    assert psvc.stock_totals(session)[base["screw"].id] == 40
    ssvc.ship_line(session, line, 20)
    assert so.status == SalesOrderStatus.SHIPPED
    assert H.SHIPPED_AGAINST_SALES_ORDER in [t.code for t in old.tracking]
    with pytest.raises(ValidationError):
        stsvc.move_stock(session, old, base["b"].id)  # ya está con el cliente


def test_sales_insufficient_stock_changes_nothing(session, base):
    base["screw"].salable = True
    cust = csvc.create_company(session, name="Cliente", is_supplier=False, is_customer=True)
    [it] = stsvc.create_stock(session, base["screw"], 5, base["a"].id)
    so = ssvc.create_sales_order(session, cust)
    line = ssvc.add_sales_line(session, so, base["screw"], 10)
    with pytest.raises(ValidationError):
        ssvc.ship_line(session, line, 10)
    assert it.quantity == 5 and it.customer_id is None and line.shipped == 0


# ---------------------------------------------------------------- BOM y construcción
def test_bom_circular_reference(session, base):
    a = psvc.create_part(session, name="Ensamble A", assembly=True)
    b = psvc.create_part(session, name="Ensamble B", assembly=True)
    psvc.add_bom_item(session, a, b, 1)
    with pytest.raises(ValidationError):
        psvc.add_bom_item(session, b, a, 1)
    with pytest.raises(ValidationError):
        psvc.add_bom_item(session, a, a, 1)


def test_build_consumes_components_and_creates_output(session, base):
    fan = psvc.create_part(session, name="Ventilador", assembly=True, trackable=True)
    psvc.add_bom_item(session, fan, base["screw"], 4)
    psvc.add_bom_item(session, fan, base["motor"], 1)
    [screws] = stsvc.create_stock(session, base["screw"], 10, base["a"].id)
    motors = stsvc.create_stock(session, base["motor"], 2, base["a"].id, serials="1-2")
    b = bsvc.create_build(session, fan, 3, source_location_id=base["wh"].id, destination_id=base["b"].id)
    bsvc.start_build(session, b)
    with pytest.raises(ValidationError, match="insuficientes"):
        bsvc.complete_build_output(session, b, 3)  # faltan tornillos y un motor
    assert screws.quantity == 10 and all(m.consumed_by_id is None for m in motors)
    outs = bsvc.complete_build_output(session, b, 2, serials="V1 V2")
    assert [o.serial for o in outs] == ["V1", "V2"] and all(o.build_id == b.id for o in outs)
    assert screws.quantity == 2 and all(m.consumed_by_id == b.id for m in motors)
    assert psvc.stock_totals(session).get(base["motor"].id, Decimal(0)) == 0
    assert b.completed == 2 and b.status == BuildStatus.PRODUCTION


def test_demo_seed_loads(session):
    from inventree_st.seed import load_demo_data

    load_demo_data(session, with_demo_users=True)
    with pytest.raises(ValueError):
        load_demo_data(session)
