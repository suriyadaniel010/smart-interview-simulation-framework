"""Regression guard for incremental (while-still-speaking) answer scoring.

Before this, the only scoring signal ran once, after the candidate finished
speaking, via the authoritative /submit-answer endpoint (Gemini or the
heuristic fallback). That's the "5 second wait after I finish talking"
complaint: nothing evaluates the answer until it's already over.
ai_service.preview_heuristic and the /api/interview/preview-answer endpoint
add a cheap, instant, unauthoritative signal computed on the growing partial
transcript itself -- these tests guard that it is in fact cheap (heuristic
only, never Gemini), never persists anything, and degrades sensibly on an
empty/very short partial transcript.
"""
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_preview_answer_tests.db")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-that-is-long-enough")

from app.routers import interview as interview_router
from app.services import ai_service


def test_preview_heuristic_on_empty_transcript_is_not_evaluated():
    result = ai_service.preview_heuristic("What is overfitting?", "")
    assert result["correctness"] == "not_evaluated"
    assert result["score"] is None


def test_preview_heuristic_never_calls_gemini(monkeypatch):
    # Force _client to a value that would raise if _gemini_text were ever
    # reached -- preview_heuristic must route straight to the local
    # heuristic (_heuristic), never through evaluate_turn/_gemini_text.
    monkeypatch.setattr(ai_service, "_client", MagicMock(side_effect=AssertionError("must not call Gemini")))
    result = ai_service.preview_heuristic(
        "What is overfitting, and how can it be reduced?",
        "Overfitting is when a model memorizes the training data",
    )
    assert result["correctness"] in {"correct", "partial", "incorrect"}
    assert isinstance(result["words"], int) and result["words"] > 0


def test_preview_heuristic_on_growing_off_topic_answer_reports_zero_overlap():
    result = ai_service.preview_heuristic(
        "What is overfitting, and how can it be reduced?",
        "So last weekend I went to my college fest with my friends and",
    )
    assert result["topical_overlap"] == 0.0


def _query_first(value):
    q = MagicMock()
    q.filter.return_value = q
    q.order_by.return_value = q
    q.first.return_value = value
    return q


def test_preview_answer_endpoint_persists_nothing(monkeypatch):
    """The endpoint must be read-only: it looks up the question text and
    returns a score, and must never call db.commit()."""
    interview = SimpleNamespace(id="interview-1", user_id="user-1")
    round_obj = SimpleNamespace(id="round-1", round_index=0)
    qa = SimpleNamespace(question_id="q1", question_text="What is overfitting, and how can it be reduced?")
    db = MagicMock()
    db.query.side_effect = [
        _query_first(interview),  # _get_owned_interview
        _query_first(round_obj),
        _query_first(qa),
    ]
    user = SimpleNamespace(id="user-1")
    payload = SimpleNamespace(interview_id="interview-1", question_id="q1", partial_transcript="Overfitting happens when a model memorizes training data")

    result = interview_router.preview_answer.__wrapped__(request=MagicMock(), payload=payload, db=db, current_user=user)

    assert result.correctness in {"correct", "partial", "incorrect"}
    db.commit.assert_not_called()


def test_preview_answer_endpoint_returns_empty_result_with_no_active_round():
    interview = SimpleNamespace(id="interview-1", user_id="user-1")
    db = MagicMock()
    db.query.side_effect = [_query_first(interview), _query_first(None)]
    user = SimpleNamespace(id="user-1")
    payload = SimpleNamespace(interview_id="interview-1", question_id="q1", partial_transcript="some text")

    result = interview_router.preview_answer.__wrapped__(request=MagicMock(), payload=payload, db=db, current_user=user)

    assert result.score is None
    assert result.correctness is None
