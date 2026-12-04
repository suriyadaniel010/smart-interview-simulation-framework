"""Regression guard for the real (SpeechBrain ECAPA) speaker-verification path.

Before this, the integrity-engine already had a working speaker-embedding
verifier (integrity-engine/app/analyzers/speaker.py) and the backend already
proxied to it (/api/advanced-integrity/speaker-verify) -- but nothing in the
actual interview flow ever called it. app.services.integrity_service.
verify_voice_continuity_audio and the /voice-enrollment-audio +
/integrity/voice-continuity-audio endpoints are what actually wire it in.

These tests mock the integrity-engine HTTP call (no real SpeechBrain model is
available in this environment) and focus on the contract that matters for a
candidate's interview never being able to break because of this extra check:
graceful degradation with no reference sample, with a too-short clip, and
with the engine unreachable, plus the real match/mismatch mapping when the
engine *does* respond.
"""
import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_speaker_audio_tests.db")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-that-is-long-enough")

import pytest

from app.config import settings
from app.routers import platform
from app.services import integrity_service


def test_no_reference_sample_yields_no_baseline(tmp_path):
    result = integrity_service.verify_voice_continuity_audio(None, b"some audio bytes" * 20)
    assert result["status"] == "no_baseline"
    assert result["action"] == "continue"


def test_missing_reference_file_on_disk_yields_no_baseline(tmp_path):
    missing_path = str(tmp_path / "does-not-exist.wav")
    result = integrity_service.verify_voice_continuity_audio(missing_path, b"some audio bytes" * 20)
    assert result["status"] == "no_baseline"


def test_too_short_candidate_clip_is_not_evaluated(tmp_path):
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFF....WAVEfmt ")
    result = integrity_service.verify_voice_continuity_audio(str(reference), b"x")
    assert result["status"] == "insufficient_sample"
    assert result["action"] == "continue"


def test_engine_unreachable_degrades_to_unavailable_not_an_error(tmp_path):
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFF....WAVEfmt " * 20)
    with patch("httpx.post", side_effect=ConnectionError("engine is down")):
        result = integrity_service.verify_voice_continuity_audio(str(reference), b"candidate audio bytes" * 20)
    assert result["status"] == "unavailable"
    assert result["action"] == "continue"


def test_engine_match_response_maps_to_verified(tmp_path):
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFF....WAVEfmt " * 20)
    fake_response = SimpleNamespace(
        json=lambda: {"speaker_similarity": 0.91, "match": True, "backend": "speechbrain-ecapa-cpu"},
        raise_for_status=lambda: None,
    )
    with patch("httpx.post", return_value=fake_response):
        result = integrity_service.verify_voice_continuity_audio(str(reference), b"candidate audio bytes" * 20)
    assert result["status"] == "verified"
    assert result["voice_match"] == pytest.approx(0.91)
    assert result["backend"] == "speechbrain-ecapa-cpu"


def test_engine_mismatch_response_maps_to_mismatch(tmp_path):
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFF....WAVEfmt " * 20)
    fake_response = SimpleNamespace(
        json=lambda: {"speaker_similarity": 0.20, "match": False, "backend": "fallback"},
        raise_for_status=lambda: None,
    )
    with patch("httpx.post", return_value=fake_response):
        result = integrity_service.verify_voice_continuity_audio(str(reference), b"candidate audio bytes" * 20)
    assert result["status"] == "mismatch"
    assert result["action"] == "warning"


class _FakeUploadFile:
    def __init__(self, content: bytes):
        self._content = content

    async def read(self) -> bytes:
        return self._content


@pytest.fixture(autouse=True)
def _isolated_voice_enrollment_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "VOICE_ENROLLMENT_STORAGE_DIR", str(tmp_path / "voice_enrollment"))
    yield


def test_voice_enrollment_audio_endpoint_rejects_too_short_clip():
    import asyncio

    db = MagicMock()
    upload = _FakeUploadFile(b"x")
    with pytest.raises(Exception) as exc_info:
        asyncio.run(platform.voice_enrollment_audio(audio=upload, db=db, user=MagicMock(id="user-1")))
    assert "short" in str(exc_info.value).lower()


def test_voice_enrollment_audio_endpoint_persists_reference_path():
    import asyncio

    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    upload = _FakeUploadFile(b"RIFF....WAVEfmt " * 50)

    result = asyncio.run(platform.voice_enrollment_audio(audio=upload, db=db, user=MagicMock(id="user-1")))

    assert result["enrolled"] is True
    db.add.assert_called_once()
    added_row = db.add.call_args[0][0]
    assert added_row.reference_audio_path is not None
    assert os.path.exists(added_row.reference_audio_path)
