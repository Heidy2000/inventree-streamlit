"""Usuarios y autenticación básica (contraseñas con PBKDF2-SHA256 de la librería estándar)."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import User
from ..status import Role
from .common import ValidationError, require, require_text

_ITER = 390_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _ITER)
    return f"pbkdf2_sha256${_ITER}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt, digest = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(it))
    return hmac.compare_digest(dk.hex(), digest)


def _check_password(password: str) -> None:
    if len(password or "") < 8:
        raise ValidationError("La contraseña debe tener al menos 8 caracteres.")


def create_user(session: Session, username: str, password: str, role: str = Role.VIEWER, full_name: str = "",
                department: str = "", user: User | None = None) -> User:
    require(user, "admin")
    username = require_text(username, "Usuario").lower()
    if session.scalars(select(User).where(func.lower(User.username) == username)).first():
        raise ValidationError(f"El usuario «{username}» ya existe.")
    if role not in Role.ALL:
        raise ValidationError("Rol inválido.")
    _check_password(password)
    u = User(username=username, password_hash=hash_password(password), role=role, full_name=full_name,
             department=department)
    session.add(u)
    session.flush()
    return u


def update_user(session: Session, target: User, *, role: str | None = None, active: bool | None = None,
                full_name: str | None = None, department: str | None = None, password: str | None = None,
                user: User | None = None) -> User:
    require(user, "admin")
    if role is not None:
        if role not in Role.ALL:
            raise ValidationError("Rol inválido.")
        if target.role == Role.ADMIN and role != Role.ADMIN and _admin_count(session) <= 1:
            raise ValidationError("Debe quedar al menos un administrador activo.")
        target.role = role
    if active is not None:
        if not active and target.role == Role.ADMIN and _admin_count(session) <= 1:
            raise ValidationError("Debe quedar al menos un administrador activo.")
        target.active = active
    if full_name is not None:
        target.full_name = full_name
    if department is not None:
        target.department = department
    if password:
        _check_password(password)
        target.password_hash = hash_password(password)
    session.flush()
    return target


def change_own_password(session: Session, user: User, current: str, new: str) -> None:
    if not verify_password(current, user.password_hash):
        raise ValidationError("La contraseña actual no es correcta.")
    _check_password(new)
    user.password_hash = hash_password(new)
    session.flush()


def _admin_count(session: Session) -> int:
    return session.scalar(select(func.count(User.id)).where(User.role == Role.ADMIN, User.active.is_(True))) or 0


def authenticate(session: Session, username: str, password: str) -> User | None:
    u = session.scalars(select(User).where(func.lower(User.username) == (username or "").strip().lower())).first()
    if u is None or not u.active or not verify_password(password or "", u.password_hash):
        return None
    return u


def user_count(session: Session) -> int:
    return session.scalar(select(func.count(User.id))) or 0
