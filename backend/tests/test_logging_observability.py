"""Regression guard for structured logging / request-ID correlation.

Before this, every log line looked identical across concurrent requests (no
way to tell which lines belong to the same HTTP call), and several fallback
paths -- Gemini being unavailable, TTS synthesis failing, a missed integrity
event -- failed completely silently, with nothing in the server logs to show
it happened. These tests guard both:

  1. every request gets a short id that's both logged (via the
     RequestIdLogFilter contextvar) and echoed back as X-Request-ID.
  2. the Gemini fallback path (ai_service._gemini_text) actually logs a
     warning instead of silently swallowing the failure.
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_logging_tests.db")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-that-is-long-enough")
os.environ.setdefault("EMAIL_REMINDERS_ENABLED", "false")

import logging
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.logging_context import current_request_id, new_request_id
from app.main import app
from app.services import ai_service


def test_health_response_carries_a_request_id_header():
    with TestClient(app) as client:
        response = client.get("/health")
    request_id = response.headers.get("x-request-id")
    assert request_id
    assert len(request_id) >= 8


def test_two_requests_get_different_request_ids():
    with TestClient(app) as client:
        first = client.get("/health").headers["x-request-id"]
        second = client.get("/health").headers["x-request-id"]
    assert first != second


def test_new_request_id_is_visible_via_current_request_id():
    request_id = new_request_id()
    assert current_request_id() == request_id


def test_gemini_unavailable_logs_a_warning_instead_of_failing_silently(monkeypatch, caplog):
    # A configured-but-failing client (every model call raises), not an
    # unconfigured one -- _gemini_text has a separate, earlier guard clause
    # for "not configured at all" that this test isn't exercising.
    failing_client = MagicMock()
    failing_client.models.generate_content.side_effect = RuntimeError("quota exceeded")
    monkeypatch.setattr(ai_service, "_client", failing_client)
    monkeypatch.setattr(ai_service, "types", MagicMock())
    with caplog.at_level(logging.WARNING, logger="mock_interview_system.ai_service"):
        with pytest.raises(RuntimeError):
            ai_service._gemini_text("system", "user prompt")
    assert any("Gemini models were unavailable" in record.message for record in caplog.records)
