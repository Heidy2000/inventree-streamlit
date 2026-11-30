"""Punto de entrada de la aplicación Streamlit.

Ejecutar con:  streamlit run app.py
"""

import streamlit as st
from sqlalchemy.engine import make_url

from inventree_st.db import init_db, make_engine, make_session_factory, resolve_database_url
from inventree_st.ui import admin, home, parts, purchasing, requisitions, sales_build, stock
from inventree_st.ui.common import allowed, current_user, role_label, show_flash

st.set_page_config(page_title="InvenTree · Streamlit", page_icon="📦", layout="wide")


@st.cache_resource(show_spinner="Conectando a la base de datos…")
def get_factory():
    """Se ejecuta una sola vez por proceso (no en cada rerun)."""
    url, source = resolve_database_url()
    engine = make_engine(url)
    init_db(engine)
    safe = make_url(url).render_as_string(hide_password=True)
    return make_session_factory(engine), source, safe


def main():
    factory, source, safe_url = get_factory()
    st.session_state["_db_source"], st.session_state["_db_url_safe"] = source, safe_url
    session = factory()
    st.session_state["_db"] = session
    try:
        if not admin.bootstrap_admin():
            st.navigation([st.Page(admin.render_setup, title="Configuración inicial", icon="🛠️")]).run()
            return
        user = current_user()
        if user is None:
            st.navigation([st.Page(admin.render_login, title="Ingresar", icon="🔐")]).run()
            return

        P = st.Page
        pages = {
            "General": [P(home.render, title="Inicio", icon="🏠", url_path="inicio", default=True)],
            "Inventario": [
                P(parts.render_parts, title="Partes", icon="🔩", url_path="partes"),
                P(parts.render_categories, title="Categorías", icon="🗂️", url_path="categorias"),
                P(stock.render_locations, title="Ubicaciones", icon="🏬", url_path="ubicaciones"),
                P(stock.render_stock, title="Existencias", icon="📦", url_path="existencias"),
                P(stock.render_trace, title="Trazabilidad", icon="🔎", url_path="trazabilidad"),
            ],
            "Abastecimiento": [
                P(requisitions.render_requisitions, title="Requisiciones", icon="📝", url_path="requisiciones"),
                P(requisitions.render_approvals, title="Aprobaciones", icon="✅", url_path="aprobaciones"),
                P(purchasing.render_purchase_orders, title="Órdenes de compra", icon="🧾", url_path="compras"),
                P(purchasing.render_companies, title="Empresas", icon="🏢", url_path="empresas"),
            ],
            "Ventas y producción": [
                P(sales_build.render_sales, title="Órdenes de venta", icon="🚚", url_path="ventas"),
                P(sales_build.render_builds, title="Fabricación", icon="🏭", url_path="fabricacion"),
            ],
            "Cuenta": [P(admin.render_account, title="Mi cuenta", icon="👤", url_path="cuenta")],
        }
        if not allowed("approve"):
            pages["Abastecimiento"] = [p for p in pages["Abastecimiento"] if p.url_path != "aprobaciones"]
        if allowed("admin"):
            pages["Cuenta"].append(P(admin.render_admin, title="Administración", icon="⚙️", url_path="admin"))

        with st.sidebar:
            st.markdown(f"**{user.display}**  \n{role_label(user.role)}")
            if source.startswith("SQLite"):
                st.caption("⚠️ Base SQLite local: los datos no persisten en Streamlit Cloud.")
        show_flash()
        st.navigation(pages, expanded=True).run()
    finally:
        session.close()
        st.session_state.pop("_db", None)


main()
