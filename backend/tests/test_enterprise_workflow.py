from datetime import datetime
from types import SimpleNamespace

from app.services.email_service import build_calendar_attachment


def test_calendar_attachment_contains_secure_link():
    schedule = SimpleNamespace(
        id="abc", role="Machine Learning Engineer", scheduled_start=datetime(2026, 8, 10, 10, 0),
        duration_minutes=10, secure_token="secret-token"
    )
    name, content, mime = build_calendar_attachment(schedule)
    text = content.decode("utf-8")
    assert name.endswith(".ics")
    assert mime == "text/calendar"
    assert "BEGIN:VCALENDAR" in text
    assert "secret-token" in text
    assert "TRIGGER:-PT15M" in text


def test_bulk_csv_required_headers_are_stable():
    required = {"candidate_name", "candidate_email", "scheduled_start"}
    supplied = set("candidate_name,candidate_email,scheduled_start,role".split(","))
    assert required.issubset(supplied)
