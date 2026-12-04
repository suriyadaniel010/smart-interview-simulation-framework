from types import SimpleNamespace
from unittest.mock import MagicMock

from app.services import adaptive_engine


def _query_with_first(value):
    q = MagicMock()
    q.filter.return_value = q
    q.order_by.return_value = q
    q.first.return_value = value
    return q


def test_resume_interview_returns_current_unanswered_question(monkeypatch):
    # Avoid generating real TTS audio in this focused idempotency test.
    monkeypatch.setattr(adaptive_engine, "_tts_url_for", lambda text: "")
    interview = SimpleNamespace(
        id="interview-1",
        scheduled_end=None,
        interviewer_name="Maya",
    )
    round_obj = SimpleNamespace(id="round-1", round_name="ml_basics", round_index=0)
    qa = SimpleNamespace(question_id="q1", question_text="Explain supervised learning.", difficulty="easy")
    db = MagicMock()
    db.query.side_effect = [_query_with_first(round_obj), _query_with_first(qa)]

    data = adaptive_engine.resume_interview(db, interview)
    assert data["interview_id"] == "interview-1"
    assert data["question_id"] == "q1"
    assert data["question_text"] == "Explain supervised learning."
