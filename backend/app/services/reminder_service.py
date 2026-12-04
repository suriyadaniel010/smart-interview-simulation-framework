"""Idempotent interview reminder processing.

The worker can run repeatedly: timestamp columns prevent duplicate messages.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from app import models
from app.services import email_service


REMINDERS = (
    ("24 hours", timedelta(hours=24), "reminder_24h_sent_at"),
    ("1 hour", timedelta(hours=1), "reminder_1h_sent_at"),
    ("15 minutes", timedelta(minutes=15), "reminder_15m_sent_at"),
    ("5 minutes", timedelta(minutes=5), "reminder_5m_sent_at"),
)


def process_due_reminders(db: Session, now: datetime | None = None) -> dict:
    now = now or datetime.utcnow()
    # A 90-second window works with a 60-second poll while avoiding early delivery.
    window_start = now - timedelta(seconds=90)
    schedules = (
        db.query(models.InterviewSchedule)
        .filter(models.InterviewSchedule.scheduled_start > now)
        .filter(models.InterviewSchedule.status.in_(["scheduled", "invited"]))
        .all()
    )
    sent = 0
    attempted = 0
    for schedule in schedules:
        for label, offset, attr in REMINDERS:
            if getattr(schedule, attr):
                continue
            due_at = schedule.scheduled_start - offset
            if window_start <= due_at <= now:
                attempted += 1
                result = email_service.send_schedule_reminder(db, schedule, label)
                # Mark attempted even when provider is disabled, avoiding log spam every minute.
                setattr(schedule, attr, datetime.utcnow())
                db.commit()
                if result.get("sent"):
                    sent += 1
    return {"attempted": attempted, "sent": sent}


def process_finished_interviews(db: Session, now: datetime | None = None) -> dict:
    """Safety net, run by the same background worker every minute.

    1. An interview still "in progress" 3 minutes after its scheduled end (the
       candidate closed the browser, lost connection...) is finalized.
    2. A finished interview whose result emails have not gone out yet is retried
       (at most 3 failed attempts, only within 48 hours of finishing).
    Nothing is sent twice: the email service skips recipients already emailed.
    """
    from app.services import adaptive_engine

    now = now or datetime.utcnow()
    finalized = 0
    retried = 0

    stuck = (
        db.query(models.Interview)
        .filter(models.Interview.status == models.InterviewStatus.IN_PROGRESS)
        .filter(models.Interview.scheduled_end.isnot(None))
        .filter(models.Interview.scheduled_end < now - timedelta(minutes=3))
        .filter(models.Interview.scheduled_end > now - timedelta(hours=48))
        .all()
    )
    for interview in stuck:
        adaptive_engine.finalize_ended_interview(db, interview, models.InterviewStatus.TERMINATED_NO_RESPONSE)
        finalized += 1

    pending = (
        db.query(models.Interview)
        .filter(models.Interview.status != models.InterviewStatus.IN_PROGRESS)
        .filter(models.Interview.completed_at.isnot(None))
        .filter(models.Interview.completed_at < now - timedelta(seconds=45))
        .filter(models.Interview.completed_at > now - timedelta(hours=48))
        .filter(models.Interview.candidate_result_email_sent_at.is_(None))
        .all()
    )
    for interview in pending:
        failures = (
            db.query(models.EmailDeliveryLog)
            .filter(models.EmailDeliveryLog.interview_id == interview.id)
            .filter(models.EmailDeliveryLog.email_type == "candidate_result")
            .filter(models.EmailDeliveryLog.status != "sent")
            .count()
        )
        if failures >= 3:
            continue
        adaptive_engine.finalize_ended_interview(db, interview, interview.status)
        retried += 1
    return {"finalized": finalized, "retried": retried}
