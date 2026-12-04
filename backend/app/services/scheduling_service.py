from datetime import datetime, timedelta
import secrets
import time
from sqlalchemy.orm import Session
from app import models
from app.services import email_service


def _same_recent_schedule(db: Session, creator_email: str, data) -> models.InterviewSchedule | None:
    """Return a just-created identical schedule so repeated button clicks do not create duplicates."""
    cutoff = datetime.utcnow() - timedelta(seconds=45)
    email = str(data.candidate_email).lower()
    return (
        db.query(models.InterviewSchedule)
        .filter(
            models.InterviewSchedule.created_by_email == creator_email,
            models.InterviewSchedule.candidate_email == email,
            models.InterviewSchedule.scheduled_start == data.scheduled_start,
            models.InterviewSchedule.status.in_(["scheduled", "invited"]),
            models.InterviewSchedule.created_at >= cutoff,
        )
        .order_by(models.InterviewSchedule.created_at.desc())
        .first()
    )


def _send_invitation_with_retry(db: Session, schedule: models.InterviewSchedule, attempts: int = 3) -> dict:
    """Try provider delivery on the same schedule; never create duplicate interview rows."""
    result: dict = {"sent": False, "provider": "unknown", "reason": "not attempted"}
    for index in range(max(1, attempts)):
        result = email_service.send_schedule_invitation(db, schedule)
        if result.get("sent"):
            return result
        # Fast retry for transient provider/network errors only.
        if result.get("provider") == "disabled":
            break
        if index < attempts - 1:
            time.sleep(0.35 * (index + 1))
    return result


def create_schedule(db: Session, creator_email: str, data) -> models.InterviewSchedule:
    existing = _same_recent_schedule(db, creator_email, data)
    if existing:
        if not existing.invitation_sent_at:
            result = _send_invitation_with_retry(db, existing)
            existing.status = "invited" if result.get("sent") else "scheduled"
            db.commit(); db.refresh(existing)
        return existing

    schedule = models.InterviewSchedule(
        candidate_name=data.candidate_name,
        candidate_email=str(data.candidate_email).lower(),
        role=data.role,
        scheduled_start=data.scheduled_start,
        duration_minutes=data.duration_minutes,
        difficulty=data.difficulty,
        interviewer_name=data.interviewer_name,
        secure_token=secrets.token_urlsafe(32),
        created_by_email=creator_email,
    )
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    email_result = _send_invitation_with_retry(db, schedule)
    schedule.status = "invited" if email_result.get("sent") else "scheduled"
    db.commit()
    db.refresh(schedule)
    return schedule


def resend_invitation(db: Session, schedule: models.InterviewSchedule) -> dict:
    return email_service.send_schedule_invitation(db, schedule)


def join_state(schedule: models.InterviewSchedule, now: datetime | None = None) -> dict:
    now = now or datetime.utcnow()
    early = schedule.scheduled_start - timedelta(minutes=10)
    end = schedule.scheduled_start + timedelta(minutes=schedule.duration_minutes)
    late_close = schedule.scheduled_start + timedelta(minutes=5)
    if now < early:
        return {"can_join": False, "state": "too_early", "seconds_until_open": int((early-now).total_seconds())}
    if now > late_close and schedule.status in {"scheduled", "invited"}:
        return {"can_join": False, "state": "join_window_closed"}
    if now >= end:
        return {"can_join": False, "state": "expired"}
    return {"can_join": True, "state": "ready" if now >= schedule.scheduled_start else "waiting", "seconds_until_start": max(0, int((schedule.scheduled_start-now).total_seconds()))}
