"""Inicio de sesión, cuenta propia y administración."""

import streamlit as st
from sqlalchemy import select

from ..models import User
from ..seed import DEMO_PASSWORD, DEMO_USERS, has_data, load_demo_data
from ..services import users as usvc
from ..services.common import ValidationError
from ..status import Role
from .common import act, current_user, db, role_label, table


def _secret_admin() -> tuple[str, str] | None:
    try:
        auth = st.secrets.get("auth")
        if auth and auth.get("admin_username") and auth.get("admin_password"):
            return str(auth["admin_username"]), str(auth["admin_password"])
    except Exception:
        return None
    return None


def bootstrap_admin() -> bool:
    """Si no hay usuarios y hay credenciales en st.secrets, crea el administrador. Devuelve True si hay usuarios."""
    s = db()
    if usvc.user_count(s):
        return True
    creds = _secret_admin()
    if creds:
        usvc.create_user(s, creds[0], creds[1], Role.ADMIN, "Administrador")
        s.commit()
        return True
    return False


def render_setup():
    st.title("Configuración inicial")
    st.warning("No hay usuarios. Crea el primer administrador. Si la aplicación es pública, es preferible definir "
               "`[auth] admin_username` y `admin_password` en los *secrets* para que nadie más lo cree antes.")
    with st.form("setup"):
        username = st.text_input("Usuario administrador")
        full = st.text_input("Nombre")
        pw = st.text_input("Contraseña (mínimo 8 caracteres)", type="password")
        pw2 = st.text_input("Repite la contraseña", type="password")
        if st.form_submit_button("Crear administrador", type="primary"):
            if pw != pw2:
                st.error("Las contraseñas no coinciden.")
            else:
                s = db()
                try:
                    if usvc.user_count(s):
                        raise ValidationError("Ya existe un usuario; recarga la página.")
                    u = usvc.create_user(s, username, pw, Role.ADMIN, full)
                    s.commit()
                    st.session_state["user_id"] = u.id
                    st.rerun()
                except ValidationError as e:
                    s.rollback()
                    st.error(str(e))


def render_login():
    st.title("InvenTree · Streamlit")
    st.caption("Inicia sesión para continuar.")
    with st.form("login"):
        username = st.text_input("Usuario")
        pw = st.text_input("Contraseña", type="password")
        if st.form_submit_button("Ingresar", type="primary"):
            u = usvc.authenticate(db(), username, pw)
            if u is None:
                st.error("Usuario o contraseña incorrectos, o usuario inactivo.")
            else:
                st.session_state["user_id"] = u.id
                st.rerun()


def render_account():
    me = current_user()
    st.title("Mi cuenta")
    st.markdown(f"**{me.display}** · usuario `{me.username}` · rol {role_label(me.role)} · área {me.department or '—'}")
    with st.form("pw_change", clear_on_submit=True):
        cur = st.text_input("Contraseña actual", type="password")
        new = st.text_input("Nueva contraseña", type="password")
        if st.form_submit_button("Cambiar contraseña"):
            act(lambda s, u: usvc.change_own_password(s, u, cur, new), "Contraseña actualizada.")
    if st.button("Cerrar sesión"):
        st.session_state.pop("user_id", None)
        st.rerun()


def render_admin():
    s = db()
    st.title("Administración")
    tabs = st.tabs(["Usuarios", "Datos"])
    with tabs[0]:
        users = s.scalars(select(User).order_by(User.username)).all()
        uid = table([{"id": u.id, "Usuario": u.username, "Nombre": u.full_name, "Área": u.department,
                      "Rol": role_label(u.role), "Activo": "Sí" if u.active else "No"} for u in users], key="users_table")
        roles = {r: role_label(r) for r in Role.ALL}
        if uid:
            target = s.get(User, uid)
            with st.form(f"user_edit_{uid}"):
                st.markdown(f"**Editar `{target.username}`**")
                c1, c2 = st.columns(2)
                full = c1.text_input("Nombre", target.full_name)
                dept = c2.text_input("Área", target.department)
                c1, c2, c3 = st.columns(3)
                role = c1.selectbox("Rol", list(roles), format_func=roles.get, index=Role.ALL.index(target.role))
                active = c2.checkbox("Activo", target.active)
                pw = c3.text_input("Nueva contraseña (opcional)", type="password")
                if st.form_submit_button("Guardar", type="primary"):
                    act(lambda s, u: usvc.update_user(s, s.get(User, uid), role=role, active=active, full_name=full,
                                                      department=dept, password=pw or None, user=u),
                        "Usuario actualizado.")
        with st.expander("➕ Nuevo usuario"):
            with st.form("user_new", clear_on_submit=True):
                c1, c2, c3 = st.columns(3)
                username = c1.text_input("Usuario *")
                full = c2.text_input("Nombre")
                dept = c3.text_input("Área")
                c1, c2 = st.columns(2)
                role = c1.selectbox("Rol", list(roles), format_func=roles.get)
                pw = c2.text_input("Contraseña *", type="password")
                if st.form_submit_button("Crear", type="primary"):
                    act(lambda s, u: usvc.create_user(s, username, pw, role, full, dept, user=u), "Usuario creado.")
        st.markdown("**Permisos por rol**")
        st.table({"Rol": [role_label(r) for r in Role.ALL],
                  "Consultar": ["✔"] * 5,
                  "Crear requisiciones": ["✔", "✔", "✔", "✔", ""],
                  "Operar inventario, compras, ventas y fabricación": ["✔", "✔", "✔", "", ""],
                  "Aprobar requisiciones": ["✔", "✔", "", "", ""],
                  "Administrar usuarios": ["✔", "", "", "", ""]})

    with tabs[1]:
        url = st.session_state.get("_db_url_safe", "")
        source = st.session_state.get("_db_source", "")
        st.markdown(f"**Base de datos:** {source} · `{url}`")
        if source.startswith("SQLite"):
            st.warning("Se está usando SQLite local. En Streamlit Community Cloud el disco es efímero: los datos se "
                       "pierden al reiniciar o redesplegar la app. Configura `[database] url` en los secrets "
                       "con una base Postgres (Neon o Supabase) para conservarlos.")
        if has_data(s):
            st.info("La base ya tiene datos; los datos de ejemplo solo se cargan en una base vacía.")
        else:
            demo_users = st.checkbox(f"Crear también usuarios de demostración ({', '.join(u[0] for u in DEMO_USERS)}) "
                                     f"con contraseña «{DEMO_PASSWORD}»",
                                     help="No lo actives en una instalación real.")
            if st.button("Cargar datos de ejemplo", type="primary"):
                act(lambda s, u: load_demo_data(s, with_demo_users=demo_users), "Datos de ejemplo cargados.")
