"""Tests for two related pieces of work:

1. A real reliability bug in the mic-check "voice test": verify_voice_sample
   used to hard-fail an attempt whenever phrase_score dropped below 0.82,
   with no blending into the overall combined score. A single browser-ASR
   slip (one misheard word in a longer sentence) was enough to fail an
   otherwise perfectly matching voice. This is now a much lower floor
   (0.35, catching only "this isn't an attempt at the phrase at all"), with
   everything above that free to succeed or fail on the blended score like
   every other signal.

2. "Identify a different voice mid-interview, notify recruiters, and
   terminate on a continuous pattern" -- verify_voice_continuity and
   verify_voice_continuity_audio already had a "sustained pattern, not one
   answer" termination bar (4 flagged answers). What was missing was (a) any
   actual recruiter notification when this happens, and (b) fusing the two
   independent mismatch counters (FFT-based and real speaker-embedding
   based) so a candidate who trips one check twice and the other twice is
   recognized as the same pattern, instead of neither counter ever reaching
   its own threshold alone.
"""
import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_voice_cheat_tests.db")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-that-is-long-enough")

from app import models, schemas
from app.routers import platform
from app.services import integrity_service


# --- 1. Mic-check phrase-match cliff -----------------------------------------

def test_near_miss_transcript_no_longer_hard_fails_a_good_voice_match():
    """Regression test for the reported 'voice test never passes' bug.

    A near-perfect voice match, but the (simulated) browser ASR dropped one
    word out of the challenge phrase -- exactly the kind of thing real
    SpeechRecognition does regularly. Under the old `phrase_score < 0.82`
    cliff this failed outright no matter how good the voice match was; now
    it should be judged on the blended score, and pass.
    """
    challenge = integrity_service.create_voice_challenge("user-1")
    baseline = SimpleNamespace(mean_energy=25.0, dominant_frequency=180.0, spectral_centroid=1900.0, pitch_variance=120.0)
    sample = {
        "mean_energy": 25.0, "dominant_frequency": 180.0, "spectral_centroid": 1900.0, "pitch_variance": 120.0,
        "duration_seconds": 4.0, "clipping_ratio": 0.0, "silence_ratio": 0.1,
    }
    # Drop one word from the middle of the phrase -- what ASR misrecognition
    # typically looks like -- rather than getting every word right.
    words = challenge["phrase"].rstrip(".").split()
    mangled = " ".join(words[: len(words) // 2] + words[len(words) // 2 + 1 :])

    result = integrity_service.verify_voice_sample("user-1", challenge["challenge_id"], mangled, sample, baseline)

    assert result["status"] in {"verified", "review"}
    assert result["action"] != "manual_review_or_terminate"


def test_completely_unrelated_speech_still_fails():
    """The phrase-match floor still exists -- it's just much lower. Reading a
    completely different sentence (not attempting the challenge at all) must
    still fail, regardless of how good the acoustic match is, or the
    liveness check would be meaningless."""
    challenge = integrity_service.create_voice_challenge("user-1")
    baseline = SimpleNamespace(mean_energy=25.0, dominant_frequency=180.0, spectral_centroid=1900.0, pitch_variance=120.0)
    sample = {
        "mean_energy": 25.0, "dominant_frequency": 180.0, "spectral_centroid": 1900.0, "pitch_variance": 120.0,
        "duration_seconds": 4.0, "clipping_ratio": 0.0, "silence_ratio": 0.1,
    }
    result = integrity_service.verify_voice_sample(
        "user-1", challenge["challenge_id"], "completely unrelated words about something else entirely", sample, baseline
    )
    assert result["status"] == "failed"
    assert result["action"] == "retry_challenge"


def test_challenge_phrases_are_short_and_plain():
    """Guards against reintroducing long/jargon-heavy phrases that increase
    ASR misrecognition risk independent of whether the right person spoke."""
    for phrase in integrity_service._CHALLENGE_PHRASES:
        assert len(phrase.split()) <= 9, f"phrase too long, raises ASR-miss risk: {phrase!r}"


# --- 2. Fused voice-mismatch counting ----------------------------------------

def test_voice_mismatch_event_count_covers_both_signal_types():
    assert set(integrity_service.VOICE_MISMATCH_EVENT_TYPES) == {
        "voice_continuity_mismatch",
        "voice_continuity_audio_mismatch",
    }
    db = MagicMock()
    q = MagicMock()
    db.query.return_value = q
    q.filter.return_value = q
    q.count.return_value = 3
    interview = SimpleNamespace(id="interview-1")

    assert integrity_service.voice_mismatch_event_count(db, interview) == 3
    db.query.assert_called_once_with(models.IntegrityEvent)


# --- 3. Notify-then-terminate wiring in the routers --------------------------

def _fake_interview(status=models.InterviewStatus.IN_PROGRESS):
    return SimpleNamespace(id="interview-1", role="Machine Learning Engineer", status=status, completed_at=None)


def _fake_user():
    return SimpleNamespace(id="user-1", full_name="Suriya J", email="suriya@example.com")


@patch("app.routers.platform.email_service.send_integrity_notification")
@patch("app.routers.platform.integrity_service.voice_mismatch_event_count", return_value=2)
@patch("app.routers.platform.integrity_service.add_event", return_value={"integrity_score": 80.0, "integrity_risk": 20.0, "action": "warning"})
@patch("app.routers.platform.integrity_service.verify_voice_continuity", return_value={"status": "mismatch", "voice_match": 0.40, "action": "warning"})
@patch("app.routers.platform._owned_interview")
def test_second_flagged_answer_sends_an_early_warning_not_a_termination(owned, verify, add_event, count, notify):
    interview = _fake_interview()
    owned.return_value = interview
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None  # no voice enrollment
    user = _fake_user()
    payload = schemas.VoiceContinuityRequest(interview_id="interview-1", mean_energy=1, dominant_frequency=1, spectral_centroid=1, pitch_variance=1, duration_seconds=4)

    result = platform.voice_continuity(payload, db=db, user=user)

    assert result["terminated"] is False
    assert result["warning_count"] == 2
    notify.assert_called_once()
    assert notify.call_args.kwargs["level"] == "warning"
    assert interview.status == models.InterviewStatus.IN_PROGRESS


@patch("app.routers.platform.email_service.send_integrity_notification")
@patch("app.routers.platform.integrity_service.voice_mismatch_event_count", return_value=4)
@patch("app.routers.platform.integrity_service.add_event", return_value={"integrity_score": 60.0, "integrity_risk": 40.0, "action": "warning"})
@patch("app.routers.platform.integrity_service.verify_voice_continuity", return_value={"status": "mismatch", "voice_match": 0.20, "action": "warning"})
@patch("app.routers.platform._owned_interview")
def test_sustained_pattern_terminates_and_notifies_recruiters(owned, verify, add_event, count, notify):
    interview = _fake_interview()
    owned.return_value = interview
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    user = _fake_user()
    payload = schemas.VoiceContinuityRequest(interview_id="interview-1", mean_energy=1, dominant_frequency=1, spectral_centroid=1, pitch_variance=1, duration_seconds=4)

    result = platform.voice_continuity(payload, db=db, user=user)

    assert result["terminated"] is True
    assert interview.status == models.InterviewStatus.TERMINATED_PROCTORING
    notify.assert_called_once()
    assert notify.call_args.kwargs["level"] == "terminated"


@patch("app.routers.platform.email_service.send_integrity_notification")
@patch("app.routers.platform.integrity_service.voice_mismatch_event_count", return_value=6)
@patch("app.routers.platform.integrity_service.add_event", return_value={"integrity_score": 40.0, "integrity_risk": 60.0, "action": "warning"})
@patch("app.routers.platform.integrity_service.verify_voice_continuity", return_value={"status": "mismatch", "voice_match": 0.10, "action": "warning"})
@patch("app.routers.platform._owned_interview")
def test_already_terminated_interview_does_not_send_duplicate_notifications(owned, verify, add_event, count, notify):
    """Once an interview has already been auto-terminated, later mismatch
    reports (e.g. an in-flight request that lands after termination) must not
    re-run the termination logic or fire a second recruiter email."""
    interview = _fake_interview(status=models.InterviewStatus.TERMINATED_PROCTORING)
    owned.return_value = interview
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    user = _fake_user()
    payload = schemas.VoiceContinuityRequest(interview_id="interview-1", mean_energy=1, dominant_frequency=1, spectral_centroid=1, pitch_variance=1, duration_seconds=4)

    result = platform.voice_continuity(payload, db=db, user=user)

    assert result["terminated"] is True
    notify.assert_not_called()


@patch("app.routers.platform.email_service.send_integrity_notification")
@patch("app.routers.platform.integrity_service.voice_mismatch_event_count", return_value=4)
@patch("app.routers.platform.integrity_service.add_event", return_value={"integrity_score": 55.0, "integrity_risk": 45.0, "action": "warning"})
@patch("app.routers.platform.integrity_service.verify_voice_continuity_audio", return_value={"status": "mismatch", "voice_match": 0.15, "action": "warning"})
@patch("app.routers.platform._owned_interview")
def test_real_speaker_embedding_mismatch_pattern_also_terminates_and_notifies(owned, verify, add_event, count, notify):
    """Same fused-count, notify-then-terminate wiring on the real
    speaker-embedding (SpeechBrain) endpoint, not just the FFT one."""
    import asyncio

    interview = _fake_interview()
    owned.return_value = interview
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    user = _fake_user()

    class _FakeUpload:
        async def read(self):
            return b"candidate audio bytes" * 20

    result = asyncio.run(platform.voice_continuity_audio(interview_id="interview-1", audio=_FakeUpload(), db=db, user=user))

    assert result["terminated"] is True
    assert interview.status == models.InterviewStatus.TERMINATED_PROCTORING
    notify.assert_called_once()
    assert notify.call_args.kwargs["level"] == "terminated"


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-v"]))
