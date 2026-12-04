import os

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_admin_rbac.db")

from app.authz import is_admin_email
from app.config import settings


def test_configured_admin_is_marked_admin():
    original = settings.ADMIN_EMAILS
    try:
        settings.ADMIN_EMAILS = "Admin@Example.com,other@example.com"
        assert is_admin_email("admin@example.com") is True
        assert is_admin_email(" ADMIN@EXAMPLE.COM ") is True
    finally:
        settings.ADMIN_EMAILS = original


def test_normal_candidate_is_not_admin():
    original = settings.ADMIN_EMAILS
    try:
        settings.ADMIN_EMAILS = "admin@example.com"
        assert is_admin_email("candidate@example.com") is False
    finally:
        settings.ADMIN_EMAILS = original
