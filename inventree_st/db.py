"""Conexión a la base de datos.

Orden de búsqueda de la URL:
1. ``st.secrets["database"]["url"]`` (Streamlit Community Cloud o .streamlit/secrets.toml)
2. variable de entorno ``DATABASE_URL``
3. SQLite local ``data/inventree.db`` (solo para desarrollo: en Streamlit Cloud el disco es efímero)
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .models import Base

DEFAULT_SQLITE = Path(__file__).resolve().parent.parent / "data" / "inventree.db"


def _secret_url() -> str | None:
    try:
        import streamlit as st

        db = st.secrets.get("database")
        if db and db.get("url"):
            return str(db["url"])
    except Exception:  # sin secrets.toml o fuera de Streamlit
        return None
    return None


def resolve_database_url() -> tuple[str, str]:
    """Devuelve (url, origen)."""
    url = _secret_url()
    source = "st.secrets"
    if not url:
        url = os.environ.get("DATABASE_URL")
        source = "variable DATABASE_URL"
    if not url:
        DEFAULT_SQLITE.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{DEFAULT_SQLITE}", "SQLite local (respaldo)"
    return normalize_url(url), source


def normalize_url(url: str) -> str:
    """Fija el driver psycopg (v3) para Postgres.

    Neon y Supabase entregan "postgresql://..." o "postgres://..."; SQLAlchemy no acepta el segundo y,
    según su versión, elige un driver distinto para el primero. Fijarlo evita sorpresas al desplegar.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):  # SQLite no valida llaves foráneas por defecto
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        return engine
    # pool_pre_ping evita errores cuando Neon/Supabase cierran conexiones inactivas
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5, pool_recycle=300)


def init_db(engine: Engine) -> None:
    """Crea las tablas que no existan. (Pendiente: migraciones con Alembic.)"""
    Base.metadata.create_all(engine)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Una transacción: confirma si todo sale bien y revierte ante cualquier error."""
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
