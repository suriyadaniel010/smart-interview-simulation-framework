"""Regression guard for the recruiter-facing conversational-engagement summary.

adaptive_engine.submit_answer additively stores a client-computed
nervousness_score (0-1) inside QuestionAnswer.evaluation_details whenever the
frontend supplies one (see conversationalCues.estimateNervousness). This is
never a scoring input -- these tests guard the separate rollup in
reports._conversational_engagement, which recruiters see as a short summary
on the report: it must average correctly, identify the steadiest/least
steady moment, and -- importantly -- return None (never a misleading
all-zero summary) for an interview that captured no samples at all, e.g. an
older browser without microphone access for this feature.
"""
import os
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_conversational_engagement_tests.db")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-that-is-long-enough")

from app.routers import reports as reports_router


def _qa(question_text, nervousness=None):
    details = {"nervousness_score": nervousness} if nervousness is not None else {}
    return SimpleNamespace(question_text=question_text, evaluation_details=details)


def _interview(rounds_of_qa):
    rounds = [SimpleNamespace(qa_pairs=qa_pairs) for qa_pairs in rounds_of_qa]
    return SimpleNamespace(rounds=rounds)


def test_returns_none_when_no_interview_captured_any_sample():
    interview = _interview([[_qa("Q1"), _qa("Q2")]])
    assert reports_router._conversational_engagement(interview) is None


def test_averages_across_rounds_and_identifies_extremes():
    interview = _interview([
        [_qa("Calm one", 0.1), _qa("Shaky one", 0.9)],
        [_qa("Middling one", 0.5)],
    ])
    result = reports_router._conversational_engagement(interview)
    assert result["sample_size"] == 3
    assert result["average_nervousness"] == round((0.1 + 0.9 + 0.5) / 3, 2)
    assert result["steadiest_moment"]["question"] == "Calm one"
    assert result["least_steady_moment"]["question"] == "Shaky one"
    assert "never affects scoring" in result["disclaimer"]


def test_summary_text_reflects_average_band():
    calm = reports_router._conversational_engagement(_interview([[_qa("Q1", 0.1), _qa("Q2", 0.15)]]))
    assert "calm" in calm["summary"].lower()

    nervous = reports_router._conversational_engagement(_interview([[_qa("Q1", 0.85), _qa("Q2", 0.9)]]))
    assert "nervous" in nervous["summary"].lower()


def test_report_schema_accepts_and_defaults_the_new_field():
    from app import schemas

    minimal = schemas.InterviewReportOut(
        id="i1", role="MLE", status="completed", technical_score=None, communication_score=None,
        confidence_score=None, overall_score=None, strengths=None, weaknesses=None, recommendations=None,
        decision=None, rounds=[],
    )
    assert minimal.conversational_engagement is None
