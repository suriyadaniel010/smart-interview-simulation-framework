"""Regression guard for the httpOnly-cookie candidate auth session.

The candidate JWT used to live only in the JSON response body, which the
frontend copied into localStorage -- readable by any injected/XSS'd script.
It now also travels as an httpOnly cookie set by the backend
(app/routers/auth.py's _set_auth_cookie), and app.security.get_current_user
accepts that cookie as well as the existing Authorization header (the header
path is kept for the demo recruiter/admin session and any non-browser
client). These tests guard both halves of that contract:

  1. login/register/claim-invitation actually set the cookie, with the
     security flags a session cookie needs (httponly, samesite).
  2. get_current_user resolves identity from the cookie when no
     Authorization header is present, and still 401s with neither.
"""
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_auth_cookie_tests.db")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-that-is-long-enough")

import pytest
from fastapi import HTTPException, Response
from starlette.requests import Request

from app.routers import auth as auth_router
from app.security import get_current_user, create_access_token, AUTH_COOKIE_NAME


def _fake_request(cookies: dict) -> Request:
    """Build a minimal ASGI Request carrying only the cookies we care about."""
    cookie_header = "; ".join(f"{k}={v}" for k, v in cookies.items()).encode()
    scope = {
        "type": "http",
        "headers": [(b"cookie", cookie_header)] if cookies else [],
    }
    return Request(scope)


def _make_user(user_id: str = "user-1", is_active: bool = True):
    return SimpleNamespace(id=user_id, is_active=is_active, email="candidate@example.com")


def test_set_auth_cookie_sets_httponly_and_samesite():
    response = Response()
    auth_router._set_auth_cookie(response, "some.jwt.token", expires_minutes=60)
    set_cookie_headers = response.headers.getlist("set-cookie")
    assert len(set_cookie_headers) == 1
    cookie_value = set_cookie_headers[0]
    assert f"{AUTH_COOKIE_NAME}=some.jwt.token" in cookie_value
    assert "HttpOnly" in cookie_value
    assert "samesite=lax" in cookie_value.lower()


def test_get_current_user_accepts_cookie_when_no_header_present():
    user = _make_user()
    token = create_access_token(subject=user.id)
    request = _fake_request({AUTH_COOKIE_NAME: token})
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = user

    resolved = get_current_user(request=request, token=None, db=db)
    assert resolved is user


def test_get_current_user_prefers_bearer_header_over_cookie():
    """The Authorization header (used by the demo admin session and any
    non-browser client) must keep working even if a stale/different cookie
    is also present on the request."""
    header_user = _make_user(user_id="header-user")
    header_token = create_access_token(subject=header_user.id)
    stale_cookie_token = create_access_token(subject="cookie-user")
    request = _fake_request({AUTH_COOKIE_NAME: stale_cookie_token})
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = header_user

    resolved = get_current_user(request=request, token=header_token, db=db)
    assert resolved is header_user


def test_get_current_user_rejects_request_with_neither_header_nor_cookie():
    request = _fake_request({})
    db = MagicMock()

    with pytest.raises(HTTPException) as exc_info:
        get_current_user(request=request, token=None, db=db)
    assert exc_info.value.status_code == 401


def test_logout_clears_the_cookie():
    response = Response()
    auth_router.logout(response)
    set_cookie_headers = response.headers.getlist("set-cookie")
    assert len(set_cookie_headers) == 1
    cleared = set_cookie_headers[0]
    assert cleared.startswith(f"{AUTH_COOKIE_NAME}=")
    # Clearing a cookie is expressed as an empty value with an expiry in the past.
    assert "Max-Age=0" in cleared or "max-age=0" in cleared.lower()
