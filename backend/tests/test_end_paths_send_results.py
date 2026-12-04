"""Every way an interview can end must lead to scoring + result emails."""
import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_end_paths_tests.db")

from app import models
from app.services import adaptive_engine


def _interview(status, overall=None, cand_sent=None, rec_sent=None):
    return SimpleNamespace(
        id="i1", user_id="u1", status=status, overall_score=overall,
        candidate_result_email_sent_at=cand_sent, recruiter_result_email_sent_at=rec_sent,
    )


def test_integrity_ended_interview_is_finalized_with_its_status():
    db = MagicMock()
    interview = _interview(models.InterviewStatus.IN_PROGRESS)
    with patch.object(adaptive_engine, "_finalize_interview") as fin:
        out = adaptive_engine.finalize_ended_interview(db, interview, models.InterviewStatus.TERMINATED_PROCTORING)
    assert out["finalized"] is True
    assert fin.call_args.kwargs["final_status"] == models.InterviewStatus.TERMINATED_PROCTORING


def test_already_scored_interview_only_retries_missing_emails():
    db = MagicMock()
    interview = _interview(models.InterviewStatus.TERMINATED_PROCTORING, overall=6.5)
    with patch.object(adaptive_engine, "_finalize_interview") as fin, \
         patch("app.services.email_service.send_result_emails") as send:
        out = adaptive_engine.finalize_ended_interview(db, interview, interview.status)
    assert out["finalized"] is False
    fin.assert_not_called()
    send.assert_called_once()


def test_fully_emailed_interview_is_left_alone():
    from datetime import datetime
    db = MagicMock()
    interview = _interview(models.InterviewStatus.COMPLETED, overall=7.0, cand_sent=datetime.utcnow(), rec_sent=datetime.utcnow())
    with patch("app.services.email_service.send_result_emails") as send:
        adaptive_engine.finalize_ended_interview(db, interview)
    send.assert_not_called()
