"""Regression guard for two things fixed/added in the same pass:

1. A real, pre-existing crash: adaptive_engine.submit_answer's
   should-not-be-scored branch returned score=None, but
   schemas.SubmitAnswerResponse.score is a required float, not Optional --
   so this branch 500'd for a candidate every time it fired without Gemini
   configured (or whenever the heuristic classifier flagged "repeat" or
   "clarification"). Both branches must now return score=0.0.

2. The new bounded interview-logistics FAQ: interview_director.
   meta_question_intent() classification, and adaptive_engine's deterministic
   (never LLM-guessed) answers built from real interview/round state.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.schemas import SubmitAnswerResponse
from app.services import adaptive_engine, interview_director


def _query_with_first(value):
    q = MagicMock()
    q.filter.return_value = q
    q.order_by.return_value = q
    q.first.return_value = value
    return q


def _interview(scheduled_end=None):
    return SimpleNamespace(id="interview-1", scheduled_end=scheduled_end, interviewer_name="Maya")


def _round(round_name="ml_basics", round_index=0):
    return SimpleNamespace(id="round-1", round_name=round_name, round_index=round_index)


def _qa(question_text="Explain supervised learning."):
    return SimpleNamespace(question_id="q1", question_text=question_text, difficulty="easy")


# ---- meta_question_intent classification -------------------------------

def test_rounds_remaining_question_is_recognized():
    assert interview_director.meta_question_intent("How many rounds are left in this interview?") == "rounds_remaining"


def test_time_remaining_question_is_recognized():
    assert interview_director.meta_question_intent("How much time do I have left?") == "time_remaining"


def test_scoring_method_question_is_recognized():
    assert interview_director.meta_question_intent("How am I being scored?") == "scoring_method"


def test_ordinary_technical_answer_is_not_treated_as_a_meta_question():
    assert interview_director.meta_question_intent("Supervised learning uses labelled training data.") is None


def test_empty_transcript_is_not_a_meta_question():
    assert interview_director.meta_question_intent("") is None


# ---- adaptive_engine.submit_answer: meta-question path ------------------

def test_submit_answer_answers_rounds_remaining_from_real_state(monkeypatch):
    monkeypatch.setattr(adaptive_engine, "_tts_url_for", lambda text: "")
    interview = _interview()
    round_obj = _round(round_name="data_and_evaluation", round_index=1)
    qa = _qa()
    db = MagicMock()
    db.query.side_effect = [_query_with_first(round_obj), _query_with_first(qa)]

    result = adaptive_engine.submit_answer(db, interview, "q1", "How many rounds are left?")

    assert result["next_action"] == "repeat_question"
    assert result["score"] == 0.0
    spoken = result["next_question"]["question_text"]
    assert "round 2 of 4" in spoken
    assert qa.question_text in spoken  # always returns to the actual question


def test_submit_answer_answers_time_remaining_from_scheduled_end(monkeypatch):
    monkeypatch.setattr(adaptive_engine, "_tts_url_for", lambda text: "")
    interview = _interview(scheduled_end=datetime.utcnow() + timedelta(minutes=7))
    round_obj = _round()
    qa = _qa()
    db = MagicMock()
    db.query.side_effect = [_query_with_first(round_obj), _query_with_first(qa)]

    result = adaptive_engine.submit_answer(db, interview, "q1", "How much time do I have left?")

    spoken = result["next_question"]["question_text"]
    assert "minute" in spoken
    assert result["score"] == 0.0


def test_submit_answer_never_lets_a_meta_question_consume_a_scored_turn(monkeypatch):
    monkeypatch.setattr(adaptive_engine, "_tts_url_for", lambda text: "")
    interview = _interview()
    round_obj = _round()
    qa = _qa()
    db = MagicMock()
    db.query.side_effect = [_query_with_first(round_obj), _query_with_first(qa)]

    adaptive_engine.submit_answer(db, interview, "q1", "How many questions are left in this round?")

    # A meta-question must never write a transcript/score onto the actual
    # QuestionAnswer row -- it's a logistics question, not an attempt at
    # the technical question.
    assert qa.question_text == "Explain supervised learning."
    assert not hasattr(qa, "score") or qa.score is None


# ---- the score=None crash fix --------------------------------------------

def test_submit_answer_response_schema_accepts_the_not_scored_branch_shape():
    # This is the exact shape the "should_evaluate=False" branch returns.
    # Before the fix, score=None here raised a pydantic ValidationError,
    # which FastAPI would have turned into a 500 for the candidate.
    response = SubmitAnswerResponse(
        score=0.0,
        feedback="Of course. I will clarify that before we continue.",
        next_action="repeat_question",
        next_question={"question_id": "q1", "question_text": "...", "display_question": "...", "difficulty": "easy", "round_name": "ml_basics", "round_index": 0, "tts_audio_url": ""},
    )
    assert response.score == 0.0


def test_submit_answer_response_schema_rejects_none_score_demonstrating_the_original_bug():
    # Documents *why* the fix was necessary: score is a required float, not
    # Optional, so returning None from adaptive_engine (the old behavior)
    # would fail exactly like this at the FastAPI response-serialization layer.
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        SubmitAnswerResponse(score=None, feedback="x", next_action="repeat_question")
