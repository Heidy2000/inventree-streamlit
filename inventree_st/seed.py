"""Datos de ejemplo para explorar la aplicación. Se cargan solo si la base no tiene partes."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Part, User
from .services import build as bsvc
from .services import companies as csvc
from .services import parts as psvc
from .services import purchasing as posvc
from .services import requisitions as rsvc
from .services import sales as ssvc
from .services import stock as stsvc
from .services import users as usvc
from .status import Role

DEMO_PASSWORD = "demo12345"
DEMO_USERS = [
    ("aprobador", "Laura Gómez", "Compras", Role.APPROVER),
    ("operador", "Carlos Ruiz", "Bodega", Role.OPERATOR),
    ("solicitante", "Andrés Pérez", "Mantenimiento", Role.REQUESTER),
    ("lector", "Auditoría", "Control interno", Role.VIEWER),
]


def has_data(session: Session) -> bool:
    return bool(session.scalar(select(func.count(Part.id))))


def load_demo_data(session: Session, with_demo_users: bool = False) -> None:
    if has_data(session):
        raise ValueError("La base ya tiene partes; los datos de ejemplo solo se cargan en una base vacía.")

    users = {}
    if with_demo_users:
        for username, name, dept, role in DEMO_USERS:
            existing = session.scalars(select(User).where(User.username == username)).first()
            users[username] = existing or usvc.create_user(session, username, DEMO_PASSWORD, role, name, dept)

    # ubicaciones
    L = {}
    L["principal"] = stsvc.create_location(session, "Bodega Principal", structural=True,
                                           description="Edificio principal")
    L["A"] = stsvc.create_location(session, "Estante A", L["principal"].id, "Tornillería y eléctricos")
    L["B"] = stsvc.create_location(session, "Estante B", L["principal"].id, "Materiales voluminosos")
    L["recepcion"] = stsvc.create_location(session, "Recepción", L["principal"].id, "Muelle de recepción")
    L["prod"] = stsvc.create_location(session, "Bodega de Producción", description="Materiales en planta")
    L["pt"] = stsvc.create_location(session, "Producto Terminado", description="Listo para despacho")
    L["cuarentena"] = stsvc.create_location(session, "Cuarentena", description="Material retenido por calidad")

    # categorías
    C = {}
    C["mp"] = psvc.create_category(session, "Materias primas", structural=True)
    C["torn"] = psvc.create_category(session, "Tornillería", C["mp"].id, default_location_id=L["A"].id)
    C["elec"] = psvc.create_category(session, "Eléctricos", C["mp"].id, default_location_id=L["A"].id)
    C["lam"] = psvc.create_category(session, "Láminas y perfiles", C["mp"].id, default_location_id=L["B"].id)
    C["pt"] = psvc.create_category(session, "Producto terminado", default_location_id=L["pt"].id)
    C["ins"] = psvc.create_category(session, "Insumos y consumibles")

    P = {}

    def part(key, **kw):
        P[key] = psvc.create_part(session, **kw)

    part("tornillo", name="Tornillo hexagonal M6x20", IPN="TOR-M6-20", category_id=C["torn"].id, units="und",
         minimum_stock=500, description="Acero galvanizado")
    part("tuerca", name="Tuerca M6", IPN="TUE-M6", category_id=C["torn"].id, units="und", minimum_stock=500)
    part("cable", name="Cable eléctrico 12 AWG", IPN="CAB-12", category_id=C["elec"].id, units="m",
         minimum_stock=200)
    part("motor", name="Motor eléctrico 1 HP", IPN="MOT-1HP", category_id=C["elec"].id, units="und",
         minimum_stock=5, trackable=True, description="Monofásico 110 V; se controla por número de serie")
    part("lamina", name="Lámina de acero 1,2 mm", IPN="LAM-12", category_id=C["lam"].id, units="und",
         minimum_stock=20)
    part("pintura", name="Pintura electrostática gris", IPN="PIN-GR", category_id=C["ins"].id, units="kg",
         minimum_stock=25, description="Vence a los 12 meses")
    part("guantes", name="Guantes de nitrilo", IPN="EPP-GUA", category_id=C["ins"].id, units="par",
         minimum_stock=50, component=False)
    part("ventilador", name="Ventilador industrial V-100", IPN="PT-V100", category_id=C["pt"].id, units="und",
         assembly=True, component=False, salable=True, purchaseable=False, trackable=True, minimum_stock=2)

    # BOM del ventilador
    for key, qty in [("motor", 1), ("lamina", 2), ("tornillo", 12), ("tuerca", 12), ("cable", 3), ("pintura", "0.5")]:
        psvc.add_bom_item(session, P["ventilador"], P[key], qty)

    # empresas
    E = {}
    E["ferre"] = csvc.create_company(session, name="Ferretería Industrial S.A.S.", tax_id="900123456-1",
                                     email="ventas@ferreind.example", phone="+57 601 555 0101", is_supplier=True)
    E["elec"] = csvc.create_company(session, name="Eléctricos del Norte Ltda.", tax_id="800987654-2",
                                    is_supplier=True, is_manufacturer=True)
    E["aceros"] = csvc.create_company(session, name="Aceros y Láminas S.A.", tax_id="860555444-3", is_supplier=True)
    E["cliente"] = csvc.create_company(session, name="Constructora Andina S.A.S.", tax_id="901222333-4",
                                       is_supplier=False, is_customer=True)

    SP = {}
    SP["tornillo"] = csvc.create_supplier_part(session, P["tornillo"], E["ferre"], "FI-T620", pack_quantity=100,
                                               base_cost=18000, packaging="Caja x100", primary=True)
    SP["tuerca"] = csvc.create_supplier_part(session, P["tuerca"], E["ferre"], "FI-TU6", pack_quantity=100,
                                             base_cost=9000, packaging="Caja x100")
    SP["guantes"] = csvc.create_supplier_part(session, P["guantes"], E["ferre"], "FI-GN", pack_quantity=50,
                                              base_cost=60000, packaging="Caja x50")
    SP["cable"] = csvc.create_supplier_part(session, P["cable"], E["elec"], "EN-C12", pack_quantity=100,
                                            base_cost=250000, packaging="Rollo 100 m")
    SP["motor"] = csvc.create_supplier_part(session, P["motor"], E["elec"], "EN-M1HP", pack_quantity=1,
                                            base_cost=480000, manufacturer="Siemens", MPN="1LE0141")
    SP["lamina"] = csvc.create_supplier_part(session, P["lamina"], E["aceros"], "AL-L12", pack_quantity=1,
                                             base_cost=95000)
    SP["pintura"] = csvc.create_supplier_part(session, P["pintura"], E["aceros"], "AL-PG", pack_quantity=20,
                                              base_cost=520000, packaging="Bulto 20 kg")

    # existencias iniciales
    stsvc.create_stock(session, P["tornillo"], 1200, L["A"].id, batch="L2026-10")
    stsvc.create_stock(session, P["tuerca"], 300, L["A"].id, batch="L2026-10")
    stsvc.create_stock(session, P["cable"], 450, L["A"].id)
    stsvc.create_stock(session, P["lamina"], 40, L["B"].id)
    stsvc.create_stock(session, P["pintura"], 40, L["B"].id, batch="PG-0926",
                       expiry_date=date.today() + timedelta(days=300))
    stsvc.create_stock(session, P["motor"], 4, L["A"].id, serials="1001-1004")
    stsvc.create_stock(session, P["guantes"], 30, L["prod"].id)

    # OC emitida y recibida parcialmente
    po = posvc.create_purchase_order(session, E["elec"], description="Reposición motores y cable",
                                     destination_id=L["recepcion"].id, target_date=date.today() + timedelta(days=7))
    l_motor = posvc.add_line(session, po, SP["motor"], 6)
    posvc.add_line(session, po, SP["cable"], 2)
    posvc.place_order(session, po)
    posvc.receive_line(session, l_motor, 2, serials="1005-1006", notes="Primera entrega")

    po2 = posvc.create_purchase_order(session, E["ferre"], description="Tornillería mensual")
    posvc.add_line(session, po2, SP["tuerca"], 5)

    # requisición pendiente de aprobación
    requester = users.get("solicitante")
    req = rsvc.create_requisition(session, "Mantenimiento", justification="Reposición de EPP para el turno noche",
                                  needed_by=date.today() + timedelta(days=5), user=requester)
    rsvc.add_requisition_line(session, req, P["guantes"], 100, user=requester)
    rsvc.add_requisition_line(session, req, P["tornillo"], 250, user=requester)
    rsvc.submit_requisition(session, req, user=requester)

    # construcción de 2 ventiladores
    b = bsvc.create_build(session, P["ventilador"], 3, title="Lote inicial", source_location_id=L["principal"].id,
                          destination_id=L["pt"].id, batch="V100-001")
    bsvc.start_build(session, b)
    bsvc.complete_build_output(session, b, 2, serials="V-0001, V-0002")

    # venta y despacho de un ventilador
    so = ssvc.create_sales_order(session, E["cliente"], description="Ventiladores obra Calle 80",
                                 customer_reference="CA-7781")
    sl = ssvc.add_sales_line(session, so, P["ventilador"], 2, sale_price=2350000)
    ssvc.ship_line(session, sl, 1)
    session.flush()
