"""Professional transactional email workflow.

Provider order:
1. Resend HTTPS API when RESEND_API_KEY is configured.
2. SMTP (for example Gmail App Password) when SMTP_HOST is configured.
3. Safe logging fallback when no provider is configured.

Every attempted delivery can be persisted through ``send_tracked_email`` so the
recruiter dashboard can show whether an invitation, reminder, or result message
was actually sent.
"""
from __future__ import annotations

import base64
import logging
import smtplib
from datetime import datetime
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from app import models
from app.config import settings

logger = logging.getLogger("mock_interview_system.email")
Attachment = tuple[str, bytes, str]
Attachments = Attachment | list[Attachment] | tuple[Attachment, ...]


def _attachment_list(value: Optional[Attachments]) -> list[Attachment]:
    if value is None:
        return []
    if isinstance(value, tuple) and len(value) == 3 and isinstance(value[0], str):
        return [value]  # one attachment
    return list(value)


def _sender_address() -> str:
    parsed = parseaddr(settings.EMAIL_FROM)[1]
    return parsed or settings.SMTP_USERNAME or "no-reply@localhost"


def _send_resend(to: str, subject: str, html: str, attachment: Optional[Attachments]) -> dict:
    payload: dict = {"from": settings.EMAIL_FROM, "to": [to], "subject": subject, "html": html}
    attachments = _attachment_list(attachment)
    if attachments:
        payload["attachments"] = [
            {"filename": name, "content": base64.b64encode(content).decode("ascii")}
            for name, content, _mime in attachments
        ]
    response = httpx.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}", "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    if response.status_code >= 400:
        # Surface Resend's actual error body (e.g. "you can only send testing
        # emails to your own email address" on an unverified/sandbox domain)
        # instead of a bare "403 Forbidden" that hides the real reason.
        raise RuntimeError(f"Resend {response.status_code}: {response.text[:400]}")
    return {"sent": True, "provider": "resend", "provider_id": response.json().get("id")}


def _send_smtp(to: str, subject: str, html: str, attachment: Optional[Attachments]) -> dict:
    message = EmailMessage()
    message["From"] = settings.EMAIL_FROM
    message["To"] = to
    message["Subject"] = subject
    message.set_content("This message contains an HTML interview notification. Please open it in an HTML-capable email client.")
    message.add_alternative(html, subtype="html")
    for name, content, mime in _attachment_list(attachment):
        maintype, subtype = (mime.split("/", 1) + ["octet-stream"])[:2]
        message.add_attachment(content, maintype=maintype, subtype=subtype, filename=name)

    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=30) as smtp:
        if settings.SMTP_USE_TLS:
            smtp.starttls()
        if settings.SMTP_USERNAME:
            smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        smtp.send_message(message, from_addr=_sender_address(), to_addrs=[to])
    return {"sent": True, "provider": "smtp", "provider_id": None}


def send_email(to: str, subject: str, html: str, attachment: Optional[Attachments] = None) -> dict:
    """Send one email and return a non-throwing delivery result."""
    try:
        # SMTP is tried first when configured: unlike Resend on its shared
        # onboarding@resend.dev test sender (no verified domain), SMTP has no
        # "only your own signup address" restriction, so it can deliver to
        # both the candidate and an arbitrary HR address right away. Resend
        # stays as a fallback for anyone who has verified their own domain.
        if settings.SMTP_HOST:
            return _send_smtp(to, subject, html, attachment)
        if settings.RESEND_API_KEY:
            return _send_resend(to, subject, html, attachment)
        logger.warning("Email provider not configured; skipped '%s' to %s", subject, to)
        return {"sent": False, "provider": "disabled", "reason": "No email provider is configured"}
    except Exception as exc:  # provider failure must never crash an interview
        logger.exception("Email send failed for %s: %s", to, exc)
        return {"sent": False, "provider": "error", "reason": str(exc)}


def _log_delivery(
    db: Session,
    *,
    to: str,
    email_type: str,
    subject: str,
    result: dict,
    schedule_id: str | None = None,
    interview_id: str | None = None,
) -> None:
    row = models.EmailDeliveryLog(
        recipient=to.lower(),
        email_type=email_type,
        subject=subject,
        status="sent" if result.get("sent") else "skipped" if result.get("provider") == "disabled" else "failed",
        provider=result.get("provider"),
        provider_id=result.get("provider_id"),
        error_message=result.get("reason"),
        schedule_id=schedule_id,
        interview_id=interview_id,
    )
    db.add(row)
    db.commit()


def send_tracked_email(
    db: Session,
    *,
    to: str,
    email_type: str,
    subject: str,
    html: str,
    attachment: Optional[Attachments] = None,
    schedule_id: str | None = None,
    interview_id: str | None = None,
) -> dict:
    result = send_email(to, subject, html, attachment)
    _log_delivery(
        db,
        to=to,
        email_type=email_type,
        subject=subject,
        result=result,
        schedule_id=schedule_id,
        interview_id=interview_id,
    )
    return result


def _frame(title: str, preheader: str, body: str, button_label: str | None = None, button_url: str | None = None) -> str:
    button = ""
    if button_label and button_url:
        button = f"""<p style='margin:28px 0'><a href='{button_url}' style='display:inline-block;background:#4f46e5;color:#fff;padding:13px 22px;border-radius:9px;text-decoration:none;font-weight:700'>{button_label}</a></p>"""
    return f"""
    <!doctype html><html><body style='margin:0;background:#f3f5f9;font-family:Arial,sans-serif;color:#172033'>
      <div style='display:none;max-height:0;overflow:hidden'>{preheader}</div>
      <div style='max-width:680px;margin:28px auto;background:#fff;border-radius:16px;overflow:hidden;box-shadow:0 8px 30px rgba(15,23,42,.08)'>
        <div style='background:linear-gradient(135deg,#312e81,#2563eb);padding:28px 34px;color:white'>
          <div style='font-size:12px;letter-spacing:1.4px;text-transform:uppercase;opacity:.85'>AI Recruitment Intelligence Platform</div>
          <h1 style='font-size:25px;margin:9px 0 0'>{title}</h1>
        </div>
        <div style='padding:30px 34px;line-height:1.65'>{body}{button}
          <p style='margin-top:30px;color:#667085;font-size:12px'>This is an automated recruitment notification. Please keep your secure interview link private.</p>
        </div>
      </div>
    </body></html>"""


def build_calendar_attachment(schedule: models.InterviewSchedule) -> Attachment:
    """Create a standards-compatible iCalendar invitation without extra packages."""
    start = schedule.scheduled_start
    end = start + __import__("datetime").timedelta(minutes=schedule.duration_minutes)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    dtstart = start.strftime("%Y%m%dT%H%M%SZ")
    dtend = end.strftime("%Y%m%dT%H%M%SZ")
    link = f"{settings.APP_BASE_URL}/join/{schedule.secure_token}"
    def esc(value: str) -> str:
        return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    ics = "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//AI Recruitment Intelligence Platform//EN",
        "CALSCALE:GREGORIAN", "METHOD:REQUEST", "BEGIN:VEVENT",
        f"UID:{schedule.id}@ai-recruitment.local", f"DTSTAMP:{stamp}",
        f"DTSTART:{dtstart}", f"DTEND:{dtend}",
        f"SUMMARY:{esc(schedule.role + ' Interview')}",
        f"DESCRIPTION:{esc('Secure interview link: ' + link)}",
        f"LOCATION:{esc(link)}", "STATUS:CONFIRMED",
        "BEGIN:VALARM", "TRIGGER:-PT15M", "ACTION:DISPLAY",
        "DESCRIPTION:AI interview begins in 15 minutes", "END:VALARM",
        "END:VEVENT", "END:VCALENDAR", ""
    ])
    return (f"interview_{schedule.id}.ics", ics.encode("utf-8"), "text/calendar")


def send_schedule_invitation(db: Session, schedule: models.InterviewSchedule) -> dict:
    link = f"{settings.APP_BASE_URL}/join/{schedule.secure_token}"
    start_text = schedule.scheduled_start.strftime("%d %b %Y, %I:%M %p UTC")
    body = f"""
      <p>Dear <b>{schedule.candidate_name}</b>,</p>
      <p>Your interview for <b>{schedule.role}</b> has been scheduled with <b>{schedule.interviewer_name}</b>.</p>
      <table style='border-collapse:collapse;width:100%;margin-top:18px'>
        <tr><td style='padding:10px;border:1px solid #e5e7eb;background:#f8fafc'>Start</td><td style='padding:10px;border:1px solid #e5e7eb'>{start_text}</td></tr>
        <tr><td style='padding:10px;border:1px solid #e5e7eb;background:#f8fafc'>Duration</td><td style='padding:10px;border:1px solid #e5e7eb'>{schedule.duration_minutes} minutes</td></tr>
        <tr><td style='padding:10px;border:1px solid #e5e7eb;background:#f8fafc'>Role</td><td style='padding:10px;border:1px solid #e5e7eb'>{schedule.role}</td></tr>
      </table>
      <p>Please join a few minutes early for identity, microphone and camera checks.</p>"""
    subject = f"Interview invitation · {schedule.role}"
    result = send_tracked_email(
        db,
        to=schedule.candidate_email,
        email_type="invitation",
        subject=subject,
        html=_frame("Interview Scheduled", f"Your {schedule.role} interview is scheduled.", body, "Open secure interview", link),
        attachment=build_calendar_attachment(schedule),
        schedule_id=schedule.id,
    )
    if result.get("sent"):
        schedule.invitation_sent_at = datetime.utcnow()
        db.commit()
    return result


def send_schedule_reminder(db: Session, schedule: models.InterviewSchedule, label: str) -> dict:
    link = f"{settings.APP_BASE_URL}/join/{schedule.secure_token}"
    body = f"""
      <p>Dear <b>{schedule.candidate_name}</b>,</p>
      <p>This is a reminder that your <b>{schedule.role}</b> interview begins {label}.</p>
      <p><b>Scheduled start:</b> {schedule.scheduled_start.strftime('%d %b %Y, %I:%M %p UTC')}<br>
      <b>Duration:</b> {schedule.duration_minutes} minutes</p>
      <p>Please verify your microphone, speaker, internet connection and camera before joining.</p>"""
    return send_tracked_email(
        db,
        to=schedule.candidate_email,
        email_type=f"reminder_{label.replace(' ', '_')}",
        subject=f"Interview reminder · starts {label}",
        html=_frame("Interview Reminder", f"Your interview starts {label}.", body, "Join waiting room", link),
        schedule_id=schedule.id,
    )


def _score_rows(interview: models.Interview) -> str:
    values = [
        ("Technical", interview.technical_score),
        ("Communication", interview.communication_score),
        ("Confidence", interview.confidence_score),
        ("Overall", interview.overall_score),
        ("Integrity", (interview.integrity_score or 100.0) / 10),
    ]
    return "".join(
        f"<tr><td style='padding:9px;border-bottom:1px solid #eef2f7'>{name}</td><td style='padding:9px;border-bottom:1px solid #eef2f7;text-align:right'><b>{(value or 0):.1f}/10</b></td></tr>"
        for name, value in values
    )


_INTEGRITY_EVENT_LABELS = {
    "voice_continuity_mismatch": "a voice pattern mismatch (acoustic signal)",
    "voice_continuity_audio_mismatch": "a voice pattern mismatch (speaker-verification signal)",
    "voice_mismatch": "a voice mismatch during identity verification",
    "multiple_speakers": "multiple speakers being detected",
    "multiple_faces": "multiple faces being detected on camera",
    "camera_disconnected": "the candidate's camera going dark mid-interview",
    "looking_away": "the candidate repeatedly looking away from or down off camera",
    "phone_detected": "a phone being detected in view",
    "playback_risk": "a possible recorded or played-back audio answer",
}


def send_integrity_notification(
    db: Session,
    interview: models.Interview,
    candidate: models.User,
    *,
    level: str,
    event_type: str,
    count: int | None = None,
    voice_match: float | None = None,
    playback_risk: float | None = None,
) -> dict:
    """Notify recruiters that the system suspects the candidate may not be who
    they were verified as -- a different voice answering mid-interview, or
    another proctoring signal repeating enough times to end the interview.

    ``level`` is either "warning" (a pattern is emerging; the interview is
    still running, so this is an early heads-up worth a look) or
    "terminated" (the interview has just been auto-ended over this pattern).
    Deliberately reuses the same admin recipient list and delivery-tracking
    path as the existing result emails, rather than inventing a second
    notification channel, so every alert shows up in the one Email Delivery
    Log the recruiter already checks.

    This never raises and never blocks the candidate's interview: exactly
    like verify_voice_continuity_audio's own philosophy, a notification that
    fails to send (no provider configured, Resend down, no admins on file)
    degrades to "not sent", not an error.
    """
    if not settings.admin_email_list:
        return {"sent": False, "provider": "disabled", "reason": "No admin recipients configured"}

    label = _INTEGRITY_EVENT_LABELS.get(event_type, event_type.replace("_", " "))
    if level == "terminated":
        title = "Interview Auto-Terminated · Possible Identity Concern"
        headline = f"An interview was automatically ended after a sustained pattern of {label}."
    else:
        title = "Integrity Alert · Review Recommended"
        headline = (
            f"A repeated signal ({label}) was detected during an active interview. "
            "The interview is continuing on its own -- this is an early heads-up, not a verdict."
        )
    details_rows = ""
    if count is not None:
        details_rows += f"<tr><td style='padding:9px;border-bottom:1px solid #eef2f7'>Flagged occurrences</td><td style='padding:9px;border-bottom:1px solid #eef2f7;text-align:right'><b>{count}</b></td></tr>"
    if voice_match is not None:
        details_rows += f"<tr><td style='padding:9px;border-bottom:1px solid #eef2f7'>Latest voice-match score</td><td style='padding:9px;border-bottom:1px solid #eef2f7;text-align:right'><b>{voice_match:.2f}</b></td></tr>"
    if playback_risk is not None:
        # Distinguishes, right in the recruiter's inbox, "a different person
        # answered" from "this looked like a recording/AI/phone-speaker
        # answer" -- see integrity_service._answer_playback_risk. Both raise
        # the same event type, so without this the two causes were
        # indistinguishable until someone opened the interview's timeline.
        cause = "recorded / played-back / AI-voice answer suspected" if playback_risk >= 0.6 else "live different-speaker mismatch"
        details_rows += f"<tr><td style='padding:9px;border-bottom:1px solid #eef2f7'>Likely cause</td><td style='padding:9px;border-bottom:1px solid #eef2f7;text-align:right'><b>{cause}</b></td></tr>"
    body = f"""
      <p>{headline}</p>
      <p><b>Candidate:</b> {candidate.full_name}<br><b>Email:</b> {candidate.email}<br><b>Role:</b> {interview.role}</p>
      {f"<table style='border-collapse:collapse;width:100%;margin:18px 0'>{details_rows}</table>" if details_rows else ""}
      <p style='color:#667085;font-size:12px'>This is an automated integrity signal based on voice/behavioral heuristics, not confirmed proof of misconduct. Please review the interview recording and timeline before acting on it.</p>"""

    sent_any = False
    for recruiter in settings.admin_email_list:
        result = send_tracked_email(
            db,
            to=recruiter,
            email_type=f"integrity_{level}",
            subject=f"{title} · {candidate.full_name}",
            html=_frame(title, headline, body, "Open recruiter console", f"{settings.APP_BASE_URL}/admin"),
            interview_id=interview.id,
        )
        sent_any = sent_any or bool(result.get("sent"))
    return {"sent": sent_any}


def send_result_emails(db: Session, interview: models.Interview, candidate: models.User) -> dict:
    """Send candidate PDF result and recruiter summary exactly once per recipient group."""
    from app.services import report_service

    pdf_path = report_service.generate_pdf_report(interview, candidate)
    interview.report_pdf_path = pdf_path
    db.commit()
    pdf_bytes = Path(pdf_path).read_bytes()
    attachment = (f"interview_report_{interview.id}.pdf", pdf_bytes, "application/pdf")
    report_url = f"{settings.APP_BASE_URL}/report/{interview.id}"

    outcomes: dict[str, object] = {}
    if not interview.candidate_result_email_sent_at:
        strengths = "".join(f"<li>{item}</li>" for item in (interview.strengths or [])) or "<li>See the attached detailed report.</li>"
        improvements = "".join(f"<li>{item}</li>" for item in (interview.weaknesses or [])) or "<li>Continue practising consistently.</li>"
        body = f"""
          <p>Dear <b>{candidate.full_name}</b>,</p>
          <p>Your interview for <b>{interview.role}</b> has been completed.</p>
          <table style='border-collapse:collapse;width:100%;margin:18px 0'>{_score_rows(interview)}</table>
          <p><b>Outcome:</b> {interview.decision}</p>
          <h3>Key strengths</h3><ul>{strengths}</ul>
          <h3>Areas to improve</h3><ul>{improvements}</ul>
          <p>Your detailed PDF report is attached to this email.</p>"""
        result = send_tracked_email(
            db,
            to=candidate.email,
            email_type="candidate_result",
            subject=f"Your interview result · {interview.role}",
            html=_frame("Interview Result", "Your interview report is ready.", body, "View report online", report_url),
            attachment=attachment,
            interview_id=interview.id,
        )
        outcomes["candidate"] = result
        if result.get("sent"):
            interview.candidate_result_email_sent_at = datetime.utcnow()
            db.commit()

    if not interview.recruiter_result_email_sent_at and settings.admin_email_list:
        sent_any = False
        recruiter_results = []
        for recruiter in settings.admin_email_list:
            body = f"""
              <p>A candidate interview has been completed.</p>
              <p><b>Candidate:</b> {candidate.full_name}<br><b>Email:</b> {candidate.email}<br><b>Role:</b> {interview.role}<br><b>Decision:</b> {interview.decision}</p>
              <table style='border-collapse:collapse;width:100%;margin:18px 0'>{_score_rows(interview)}</table>
              <p><b>Integrity risk:</b> {(interview.integrity_risk or 0):.1f}/100</p>
              <p>The recruiter PDF report is attached.</p>"""
            result = send_tracked_email(
                db,
                to=recruiter,
                email_type="recruiter_result",
                subject=f"Candidate result · {candidate.full_name} · {interview.role}",
                html=_frame("Recruiter Result Summary", f"{candidate.full_name}'s interview is complete.", body, "Open recruiter console", f"{settings.APP_BASE_URL}/admin"),
                attachment=attachment,
                interview_id=interview.id,
            )
            recruiter_results.append(result)
            sent_any = sent_any or bool(result.get("sent"))
        outcomes["recruiters"] = recruiter_results
        if sent_any:
            interview.recruiter_result_email_sent_at = datetime.utcnow()
            db.commit()
    return outcomes
