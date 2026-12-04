"""Regression guard for the auth/interview-start rate limits.

slowapi's Limiter was already configured in app.main (app.state.limiter, the
RateLimitExceeded handler) but had zero @limiter.limit(...) decorators
applied anywhere -- login, register, claim-invitation and interview-start
could be hammered without limit. This test exercises the real FastAPI app
end-to-end (not just the decorator in isolation) to make sure a client that
blows past the configured rate on /api/auth/login actually gets a 429,
instead of the limiter being wired up but silently inert.
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_rate_limit_tests.db")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-that-is-long-enough")
os.environ.setdefault("EMAIL_REMINDERS_ENABLED", "false")

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app


class _FakeQuery:
    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return None  # no matching user -> every login attempt is a clean 401


class _FakeDB:
    def query(self, *args, **kwargs):
        return _FakeQuery()

    def add(self, *args, **kwargs):
        pass

    def commit(self):
        pass

    def refresh(self, *args, **kwargs):
        pass


def _fake_get_db():
    yield _FakeDB()


app.dependency_overrides[get_db] = _fake_get_db


def test_login_gets_rate_limited_before_unlimited_credential_guessing():
    with TestClient(app) as client:
        # login is capped at 10/minute per client; well past that a guesser
        # must eventually be cut off with 429, not waved through forever.
        statuses = [
            client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong"}).status_code
            for _ in range(15)
        ]
    assert 429 in statuses, f"never rate-limited across 15 rapid attempts: {statuses}"
    first_429 = statuses.index(429)
    # everything before the cutoff is an ordinary auth failure, not a crash
    assert all(s == 401 for s in statuses[:first_429])
