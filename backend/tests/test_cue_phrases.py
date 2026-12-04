"""Regression guard for the live backchannel cue-phrase bank.

The candidate-facing feature is: while someone is still speaking, the
interview can play a short spoken cue ("good, keep going", "let's stay on
topic", "don't get nervous") into a natural pause -- see
frontend/lib/conversationalCues.ts for the pause/decision logic. Those cues
must never be synthesized on the hot path of a live pause (there is no time
budget for that), so the frontend fetches every phrase's audio once, up
front, from GET /api/interview/cue-phrases. These tests guard that the
endpoint always returns exactly the three known cue kinds, that every phrase
comes back with well-formed text, and that a missing/failing TTS backend
degrades to an empty url rather than raising.
"""
import os
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_cue_phrases_tests.db")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-that-is-long-enough")

from app.routers import interview as interview_router
from app.services import interview_director


def test_backchannel_phrases_cover_exactly_the_three_cue_kinds():
    assert set(interview_director.BACKCHANNEL_PHRASES.keys()) == {"good", "refocus", "encourage"}
    for kind, phrases in interview_director.BACKCHANNEL_PHRASES.items():
        assert len(phrases) >= 2, f"{kind} should have more than one variant so cues don't feel robotic"
        for phrase in phrases:
            assert isinstance(phrase, str) and phrase.strip()


def test_cue_phrases_endpoint_returns_every_phrase_with_a_url_field():
    user = SimpleNamespace(id="user-1")
    result = interview_router.cue_phrases(current_user=user)

    for kind in ("good", "refocus", "encourage"):
        entries = getattr(result, kind)
        expected_texts = set(interview_director.BACKCHANNEL_PHRASES[kind])
        assert {e.text for e in entries} == expected_texts
        for entry in entries:
            # Never raises even if the local TTS binary is unavailable in this
            # environment -- it just degrades to "" (frontend falls back to
            # browser speechSynthesis, same convention as _tts_url_for).
            assert isinstance(entry.tts_audio_url, str)
