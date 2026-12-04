"""Regression guard for the recording-upload path.

The user-reported bug this protects against: a candidate's interview WAS
being recorded correctly in the browser, but the final upload was silently
rejected by the server because the one-shot "recording consent" call made
when recording started had failed to land first (a transient network blip),
so `interview.consent_recording` was never set to True. The fix (frontend)
re-sends consent immediately before uploading; this test protects the
server-side contract that fix depends on: consent must be True before an
upload is accepted, and once it is True, the upload must succeed and persist
`recording_path` on the interview.
"""
import asyncio
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_recording_upload_tests.db")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-that-is-long-enough")

import pytest

from app.routers import platform
from app.config import settings


class _FakeUploadFile:
    def __init__(self, filename: str, content: bytes):
        self.filename = filename
        self._content = content

    async def read(self) -> bytes:
        return self._content


def _make_interview(consent: bool):
    return SimpleNamespace(id="interview-1", consent_recording=consent, recording_path=None)


@pytest.fixture(autouse=True)
def _isolated_storage_dir(monkeypatch, tmp_path):
    # Never write test recordings into the real storage directory.
    monkeypatch.setattr(settings, "RECORDING_STORAGE_DIR", str(tmp_path))
    yield


def test_upload_is_rejected_without_consent(monkeypatch):
    interview = _make_interview(consent=False)
    monkeypatch.setattr(platform, "_owned_interview", lambda db, interview_id, user: interview)
    db = MagicMock()
    upload = _FakeUploadFile("clip.webm", b"fake-video-bytes")

    with pytest.raises(Exception) as exc_info:
        asyncio.run(platform.upload_recording(interview_id="interview-1", recording=upload, db=db, user=MagicMock()))
    # FastAPI's HTTPException -- checked by message rather than importing the
    # exception class, so this test doesn't couple to the exact exception type.
    assert "consent" in str(exc_info.value).lower()
    assert interview.recording_path is None


def test_upload_succeeds_and_persists_path_once_consent_is_set(monkeypatch):
    interview = _make_interview(consent=True)
    monkeypatch.setattr(platform, "_owned_interview", lambda db, interview_id, user: interview)
    db = MagicMock()
    upload = _FakeUploadFile("clip.webm", b"fake-video-bytes")

    result = asyncio.run(platform.upload_recording(interview_id="interview-1", recording=upload, db=db, user=MagicMock()))

    assert result["uploaded"] is True
    assert interview.recording_path is not None
    assert os.path.exists(interview.recording_path)
    with open(interview.recording_path, "rb") as fh:
        assert fh.read() == b"fake-video-bytes"
    db.commit.assert_called_once()
