import os

import pytest

from inventree_st.db import init_db, make_engine, make_session_factory, normalize_url
from inventree_st.models import Base
from inventree_st.services import companies as csvc
from inventree_st.services import parts as psvc
from inventree_st.services import stock as stsvc
from inventree_st.services import users as usvc
from inventree_st.status import Role


@pytest.fixture
def session():
    """SQLite en memoria por defecto. Con TEST_DATABASE_URL se prueba contra Postgres (se borran las tablas)."""
    url = normalize_url(os.environ.get("TEST_DATABASE_URL", "sqlite://"))
    engine = make_engine(url)
    Base.metadata.drop_all(engine)
    init_db(engine)
    s = make_session_factory(engine)()
    yield s
    s.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def base(session):
    """Escenario mínimo: dos ubicaciones, una categoría, dos partes y un proveedor."""
    wh = stsvc.create_location(session, "Bodega", structural=True)
    a = stsvc.create_location(session, "A", wh.id)
    b = stsvc.create_location(session, "B", wh.id)
    cat = psvc.create_category(session, "Tornillería")
    screw = psvc.create_part(session, name="Tornillo", IPN="T-1", category_id=cat.id, minimum_stock=10)
    motor = psvc.create_part(session, name="Motor", IPN="M-1", trackable=True)
    sup = csvc.create_company(session, name="Proveedor 1", is_supplier=True)
    sp = csvc.create_supplier_part(session, screw, sup, "SKU-T", pack_quantity=100, base_cost=5000)
    sp_motor = csvc.create_supplier_part(session, motor, sup, "SKU-M", pack_quantity=1, base_cost=100)
    session.flush()
    return dict(wh=wh, a=a, b=b, cat=cat, screw=screw, motor=motor, sup=sup, sp=sp, sp_motor=sp_motor)


@pytest.fixture
def people(session):
    mk = lambda name, role: usvc.create_user(session, name, "clave-segura", role)  # noqa: E731
    return dict(admin=mk("admin", Role.ADMIN), approver=mk("aprobador", Role.APPROVER),
                approver2=mk("aprobador2", Role.APPROVER), operator=mk("operador", Role.OPERATOR),
                requester=mk("solicitante", Role.REQUESTER), viewer=mk("lector", Role.VIEWER))
