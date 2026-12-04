import os
import tempfile
import unittest
from datetime import datetime
from unittest.mock import Mock, patch

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/interview_email_tests.db")

from app import models
from app.config import settings
from app.services import email_service


class FakeDB:
    def __init__(self):
        self.added = []
        self.commits = 0

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.commits += 1


class EmailWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.original = {
            "RESEND_API_KEY": settings.RESEND_API_KEY,
            "SMTP_HOST": settings.SMTP_HOST,
            "ADMIN_EMAILS": settings.ADMIN_EMAILS,
            "REPORT_STORAGE_DIR": settings.REPORT_STORAGE_DIR,
        }

    def tearDown(self):
        for name, value in self.original.items():
            setattr(settings, name, value)

    def test_safe_fallback_when_provider_is_missing(self):
        settings.RESEND_API_KEY = ""
        settings.SMTP_HOST = ""
        result = email_service.send_email("candidate@example.com", "Test", "<p>Hello</p>")
        self.assertFalse(result["sent"])
        self.assertEqual(result["provider"], "disabled")

    @patch("app.services.email_service.httpx.post")
    def test_resend_payload_contains_pdf_attachment(self, post):
        settings.RESEND_API_KEY = "re_test"
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"id": "email_123"}
        post.return_value = response
        result = email_service.send_email(
            "candidate@example.com",
            "Your result",
            "<p>Complete</p>",
            ("report.pdf", b"%PDF-test", "application/pdf"),
        )
        self.assertTrue(result["sent"])
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["attachments"][0]["filename"], "report.pdf")
        self.assertTrue(payload["attachments"][0]["content"])

    @patch("app.services.email_service.send_email")
    def test_invitation_is_tracked_and_timestamped(self, send):
        send.return_value = {"sent": True, "provider": "resend", "provider_id": "id1"}
        db = FakeDB()
        schedule = models.InterviewSchedule(
            id="schedule-1",
            candidate_name="Suriya",
            candidate_email="suriya@example.com",
            role="Machine Learning Engineer",
            scheduled_start=datetime(2026, 8, 10, 10, 0),
            duration_minutes=10,
            interviewer_name="Maya",
            secure_token="secure-token",
            created_by_email="admin@example.com",
        )
        result = email_service.send_schedule_invitation(db, schedule)
        self.assertTrue(result["sent"])
        self.assertIsNotNone(schedule.invitation_sent_at)
        self.assertEqual(db.added[0].email_type, "invitation")
        self.assertEqual(db.added[0].status, "sent")

    @patch("app.services.email_service.send_email")
    def test_candidate_and_recruiter_receive_pdf_results(self, send):
        send.return_value = {"sent": True, "provider": "resend", "provider_id": "id2"}
        settings.ADMIN_EMAILS = "hr@example.com"
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        settings.REPORT_STORAGE_DIR = temp.name

        db = FakeDB()
        candidate = models.User(id="user-1", full_name="Suriya J", email="suriya@example.com", hashed_password="x")
        interview = models.Interview(
            id="interview-1",
            user_id="user-1",
            role="Machine Learning Engineer",
            status=models.InterviewStatus.COMPLETED,
            started_at=datetime(2026, 8, 10, 10, 0),
            technical_score=8.0,
            communication_score=7.5,
            confidence_score=7.0,
            overall_score=7.7,
            integrity_score=96.0,
            integrity_risk=4.0,
            decision="Selected",
            strengths=["Strong fundamentals"],
            weaknesses=["Add more examples"],
            recommendations=["Practise deployment scenarios"],
        )
        interview.rounds = []
        result = email_service.send_result_emails(db, interview, candidate)
        self.assertTrue(result["candidate"]["sent"])
        self.assertTrue(result["recruiters"][0]["sent"])
        self.assertTrue(os.path.exists(interview.report_pdf_path))
        self.assertIsNotNone(interview.candidate_result_email_sent_at)
        self.assertIsNotNone(interview.recruiter_result_email_sent_at)
        self.assertEqual(send.call_count, 2)
        self.assertTrue(all(call.args[3][0].endswith(".pdf") for call in send.call_args_list))

    def test_integrity_notification_skipped_with_no_admins_configured(self):
        settings.ADMIN_EMAILS = ""
        db = FakeDB()
        interview = models.Interview(id="interview-1", role="Machine Learning Engineer")
        candidate = models.User(id="user-1", full_name="Suriya J", email="suriya@example.com", hashed_password="x")
        result = email_service.send_integrity_notification(
            db, interview, candidate, level="warning", event_type="voice_continuity_mismatch", count=2, voice_match=0.4,
        )
        self.assertFalse(result["sent"])
        self.assertEqual(result["provider"], "disabled")

    @patch("app.services.email_service.send_email")
    def test_integrity_warning_notification_is_sent_and_tracked(self, send):
        send.return_value = {"sent": True, "provider": "resend", "provider_id": "id3"}
        settings.ADMIN_EMAILS = "hr@example.com"
        db = FakeDB()
        interview = models.Interview(id="interview-1", role="Machine Learning Engineer")
        candidate = models.User(id="user-1", full_name="Suriya J", email="suriya@example.com", hashed_password="x")

        result = email_service.send_integrity_notification(
            db, interview, candidate, level="warning", event_type="voice_continuity_mismatch", count=2, voice_match=0.4,
        )

        self.assertTrue(result["sent"])
        self.assertEqual(send.call_args.args[0], "hr@example.com")
        self.assertEqual(db.added[0].email_type, "integrity_warning")
        self.assertIn("Suriya J", send.call_args.args[2])

    @patch("app.services.email_service.send_email")
    def test_integrity_termination_notification_uses_distinct_email_type(self, send):
        send.return_value = {"sent": True, "provider": "resend", "provider_id": "id4"}
        settings.ADMIN_EMAILS = "hr@example.com,talent@example.com"
        db = FakeDB()
        interview = models.Interview(id="interview-1", role="Machine Learning Engineer")
        candidate = models.User(id="user-1", full_name="Suriya J", email="suriya@example.com", hashed_password="x")

        result = email_service.send_integrity_notification(
            db, interview, candidate, level="terminated", event_type="voice_continuity_audio_mismatch", count=5, voice_match=0.12,
        )

        self.assertTrue(result["sent"])
        self.assertEqual(send.call_count, 2)
        self.assertEqual(db.added[0].email_type, "integrity_terminated")
        self.assertEqual(db.added[1].email_type, "integrity_terminated")


if __name__ == "__main__":
    unittest.main()
