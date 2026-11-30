import pytest

from inventree_st.services import users as usvc
from inventree_st.services.common import PermissionDenied, ValidationError
from inventree_st.status import Role


def test_password_hash_roundtrip():
    h = usvc.hash_password("secreto-123")
    assert h.startswith("pbkdf2_sha256$") and "secreto-123" not in h
    assert usvc.verify_password("secreto-123", h) and not usvc.verify_password("otra", h)


def test_authenticate_and_inactive(session, people):
    assert usvc.authenticate(session, "ADMIN", "clave-segura").username == "admin"
    assert usvc.authenticate(session, "admin", "mala") is None
    usvc.update_user(session, people["viewer"], active=False, user=people["admin"])
    assert usvc.authenticate(session, "lector", "clave-segura") is None


def test_only_admin_manages_users(session, people):
    with pytest.raises(PermissionDenied):
        usvc.create_user(session, "nuevo", "clave-segura", user=people["approver"])
    with pytest.raises(ValidationError):
        usvc.create_user(session, "corto", "123", user=people["admin"])


def test_last_admin_protected(session, people):
    with pytest.raises(ValidationError):
        usvc.update_user(session, people["admin"], role=Role.VIEWER, user=people["admin"])
