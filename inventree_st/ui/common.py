"""Utilidades de la capa de presentación (Streamlit)."""

from __future__ import annotations

import zlib
from decimal import Decimal
from typing import Callable

import pandas as pd
import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Company, Part, StockLocation, User
from ..services.common import ValidationError, can
from ..status import Role


# ---------------------------------------------------------------- sesión de BD y usuario
def db() -> Session:
    """Sesión SQLAlchemy de la ejecución actual (la crea y cierra app.py en cada rerun)."""
    return st.session_state["_db"]


def current_user() -> User | None:
    uid = st.session_state.get("user_id")
    if uid is None:
        return None
    u = db().get(User, uid)
    if u is None or not u.active:
        st.session_state.pop("user_id", None)
        return None
    return u


def allowed(perm: str) -> bool:
    return can(current_user(), perm)


def guard(perm: str, message: str = "Tu rol no permite esta acción.") -> bool:
    if allowed(perm):
        return True
    st.info(message)
    return False


# ---------------------------------------------------------------- acciones
def act(fn: Callable[[Session, User | None], object], success: str | Callable[[object], str] = "Guardado.") -> object:
    """Ejecuta una operación de servicio en una transacción y vuelve a pintar la página.

    Si la regla de negocio falla, revierte y muestra el error sin recargar.
    """
    s = db()
    try:
        result = fn(s, current_user())
        msg = success(result) if callable(success) else success
        s.commit()
    except ValidationError as e:
        s.rollback()
        st.error(str(e))
        return None
    except Exception as e:  # error inesperado: revertir y mostrar
        s.rollback()
        st.exception(e)
        return None
    st.session_state["_flash"] = msg
    st.rerun()


def show_flash() -> None:
    msg = st.session_state.pop("_flash", None)
    if msg:
        st.toast(msg, icon="✅")


# ---------------------------------------------------------------- formato
def q(value) -> str:
    """Cantidad sin ceros sobrantes: 12.50000 → 12.5."""
    if value is None:
        return ""
    d = Decimal(str(value))
    if d == d.to_integral():
        return f"{int(d):,}".replace(",", ".")
    return f"{d.normalize():f}".replace(".", ",")


def money(value, currency: str = "") -> str:
    if value is None:
        return ""
    s = f"{Decimal(str(value)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s} {currency}".strip()


def num(value) -> float | None:
    return None if value is None else float(value)


# ---------------------------------------------------------------- tablas
def table(rows: list[dict], key: str, select: bool = True, height: int | None = None) -> int | None:
    """Tabla con selección de una fila. Devuelve el valor de la columna 'id' de la fila elegida."""
    if not rows:
        st.caption("Sin registros.")
        return None
    df = pd.DataFrame(rows)
    kwargs = dict(hide_index=True, column_config={"id": None})
    if height:
        kwargs["height"] = height
    if not select:
        st.dataframe(df, **kwargs)
        return None
    # La clave incluye los ids visibles: si la lista cambia (filtro, alta, aprobación), la selección se
    # reinicia en vez de apuntar por posición a otro registro.
    signature = zlib.crc32(",".join(str(r.get("id")) for r in rows).encode())
    ev = st.dataframe(df, on_select="rerun", selection_mode="single-row", key=f"{key}_{signature}", **kwargs)
    sel = ev.selection.rows if ev and ev.selection else []
    if not sel or sel[0] >= len(df):
        return None
    return int(df.iloc[sel[0]]["id"])


# ---------------------------------------------------------------- selectores
def _pick(label: str, options: dict[int | None, str], key: str, default=None, **kw):
    ids = list(options)
    index = ids.index(default) if default in ids else 0
    return st.selectbox(label, ids, index=index, format_func=lambda i: options[i], key=key, **kw)


def pick_location(label: str, key: str, default=None, allow_none: bool = False, storable_only: bool = True, **kw):
    locs = db().scalars(select(StockLocation)).all()
    opts = {loc.id: loc.pathstring + (" (estructural)" if loc.structural else "")
            for loc in sorted(locs, key=lambda x: x.pathstring) if not (storable_only and loc.structural)}
    if allow_none:
        opts = {None: "—", **opts}
    if not opts:
        st.warning("No hay ubicaciones. Créalas en «Ubicaciones».")
        return None
    return _pick(label, opts, key, default, **kw)


def pick_part(label: str, key: str, default=None, allow_none: bool = False, where=None, **kw):
    parts = db().scalars(select(Part).where(Part.active.is_(True)).order_by(Part.name)).all()
    if where:
        parts = [p for p in parts if where(p)]
    opts = {p.id: p.full_name for p in parts}
    if allow_none:
        opts = {None: "—", **opts}
    if not opts:
        st.warning("No hay partes que cumplan la condición.")
        return None
    return _pick(label, opts, key, default, **kw)


def pick_company(label: str, key: str, role: str = "supplier", default=None, allow_none=False, **kw):
    attr = {"supplier": Company.is_supplier, "customer": Company.is_customer}[role]
    cs = db().scalars(select(Company).where(attr.is_(True), Company.active.is_(True)).order_by(Company.name)).all()
    opts = {c.id: c.name for c in cs}
    if allow_none:
        opts = {None: "—", **opts}
    if not opts:
        st.warning("No hay empresas con ese rol. Créalas en «Empresas».")
        return None
    return _pick(label, opts, key, default, **kw)


def role_label(role: str) -> str:
    return Role.LABELS.get(role, role)


def status_badge(label: str) -> str:
    return f"**{label}**"
