import os
import uuid
import csv
import io
import logging
import subprocess
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app import models, schemas
from app.security import get_current_user
from app.config import settings
from app.authz import is_admin_email
from app.services import scheduling_service, integrity_service, ai_service, reminder_service, email_service

router = APIRouter(prefix="/api/platform", tags=["platform"])
logger = logging.getLogger("mock_interview_system.recording")


def _remux_recording_for_seeking(raw_path: str) -> str:
    """Rewrite the just-uploaded recording's container so it has a proper
    duration/seek index, and return the path HR's replay page should use.

    The browser's MediaRecorder writes webm/mp4 as a live append-only
    stream: it never goes back and fills in the file's overall duration or
    a seek index (a "Cues"/moov index), because it doesn't know the total
    length until recording stops. Every browser that plays that raw file
    back therefore treats it exactly like a live stream -- it reports the
    duration as unknown/Infinity, and jumping to an arbitrary point (e.g.
    clicking a flagged moment in the timeline) is unreliable or silently
    does nothing, even though the whole file downloaded fine. That's
    "coming like live streaming video" rather than a normal recording.

    ffmpeg's `-c copy` remux reads the whole file once (now that recording
    has finished and the full length is known) and rewrites the container
    with a correct duration and seek index, without re-encoding a single
    frame -- lossless and fast. If ffmpeg is missing or the remux fails for
    any reason, the original upload is kept as-is: the recording still
    plays and downloads, it just won't seek cleanly, which is a strictly
    better failure mode than losing the recording entirely.
    """
    root, ext = os.path.splitext(raw_path)
    ext = ext.lower()
    fixed_path = f"{root}_seekable{ext}"
    cmd = ["ffmpeg", "-y", "-i", raw_path, "-c", "copy"]
    if ext == ".mp4":
        # faststart moves the moov atom (duration/seek index) to the front
        # of the file so players don't have to read to the end first.
        cmd += ["-movflags", "+faststart"]
    cmd.append(fixed_path)
    try:
        subprocess.run(cmd, check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os.path.exists(fixed_path) and os.path.getsize(fixed_path) > 0:
            os.remove(raw_path)
            return fixed_path
        raise RuntimeError("ffmpeg produced no output")
    except Exception:
        logger.warning("Recording remux failed for %s; keeping the original upload as-is.", raw_path, exc_info=True)
        if os.path.exists(fixed_path):
            try:
                os.remove(fixed_path)
            except OSError:
                pass
        return raw_path


def _is_admin(user: models.User) -> bool:
    return is_admin_email(user.email)


import threading as _threading
_FINALIZING: set = set()
_FINALIZING_LOCK = _threading.Lock()


def _finalize_in_background(interview_id: str, final_status: "models.InterviewStatus") -> None:
    """Score the interview, build the PDF and email the results without making the
    candidate's screen wait (report generation can take several seconds)."""
    import threading
    from app.database import SessionLocal

    # Never finalize the same interview twice at the same time (two end signals
    # can arrive together) -- that could send duplicate emails.
    with _FINALIZING_LOCK:
        if interview_id in _FINALIZING:
            return
        _FINALIZING.add(interview_id)

    def run():
        db = SessionLocal()
        try:
            interview = db.query(models.Interview).filter(models.Interview.id == interview_id).first()
            if interview:
                from app.services import adaptive_engine
                adaptive_engine.finalize_ended_interview(db, interview, final_status)
        except Exception:
            logging.getLogger("mock_interview_system.email").exception("Background finalize failed")
        finally:
            db.close()
            with _FINALIZING_LOCK:
                _FINALIZING.discard(interview_id)

    threading.Thread(target=run, daemon=True).start()


def _owned_interview(db: Session, interview_id: str, user: models.User) -> models.Interview:
    interview = db.query(models.Interview).filter(models.Interview.id == interview_id).first()
    if not interview:
        raise HTTPException(404, "Interview not found")
    if interview.user_id != user.id and not _is_admin(user):
        raise HTTPException(403, "Not authorized")
    return interview


@router.post("/schedules")
def create_schedule(payload: schemas.ScheduleCreateRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required. Add your email to ADMIN_EMAILS in .env.")
    schedule = scheduling_service.create_schedule(db, user.email, payload)
    latest_log = (
        db.query(models.EmailDeliveryLog)
        .filter(models.EmailDeliveryLog.schedule_id == schedule.id, models.EmailDeliveryLog.email_type == "invitation")
        .order_by(models.EmailDeliveryLog.created_at.desc())
        .first()
    )
    return {
        "id": schedule.id, "secure_token": schedule.secure_token, "status": schedule.status,
        "email_sent": bool(schedule.invitation_sent_at),
        "email_status": latest_log.status if latest_log else "unknown",
        "email_error": latest_log.error_message if latest_log else None,
    }


@router.post("/schedules/bulk")
async def bulk_create_schedules(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    raw = await file.read()
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(413, "CSV file is too large")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(400, "Upload a UTF-8 CSV file") from exc
    reader = csv.DictReader(io.StringIO(text))
    required = {"candidate_name", "candidate_email", "scheduled_start"}
    if not reader.fieldnames or not required.issubset({x.strip() for x in reader.fieldnames}):
        raise HTTPException(400, "CSV requires candidate_name,candidate_email,scheduled_start columns")
    created, errors = [], []
    for index, row in enumerate(reader, start=2):
        try:
            payload = schemas.ScheduleCreateRequest(
                candidate_name=(row.get("candidate_name") or "").strip(),
                candidate_email=(row.get("candidate_email") or "").strip(),
                role=(row.get("role") or "Machine Learning Engineer").strip(),
                scheduled_start=datetime.fromisoformat((row.get("scheduled_start") or "").strip().replace("Z", "+00:00")).replace(tzinfo=None),
                duration_minutes=int(row.get("duration_minutes") or settings.INTERVIEW_DURATION_MINUTES),
                difficulty=(row.get("difficulty") or "adaptive").strip(),
                interviewer_name=(row.get("interviewer_name") or "Maya").strip(),
            )
            schedule = scheduling_service.create_schedule(db, user.email, payload)
            created.append({"row": index, "id": schedule.id, "email": schedule.candidate_email, "status": schedule.status})
        except Exception as exc:
            db.rollback()
            errors.append({"row": index, "error": str(exc)[:300]})
    return {"created_count": len(created), "error_count": len(errors), "created": created, "errors": errors}


@router.put("/schedules/{schedule_id}")
def update_schedule(schedule_id: str, payload: schemas.ScheduleUpdateRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    row = db.query(models.InterviewSchedule).filter(models.InterviewSchedule.id == schedule_id).first()
    if not row:
        raise HTTPException(404, "Schedule not found")
    if row.status in {"in_progress", "completed"}:
        raise HTTPException(400, "An active or completed interview cannot be rescheduled")
    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(row, field, value)
    row.status = "rescheduled"
    db.commit(); db.refresh(row)
    result = scheduling_service.resend_invitation(db, row)
    return {"id": row.id, "status": row.status, "email_sent": bool(result.get("sent"))}


@router.delete("/schedules/{schedule_id}")
def cancel_schedule(schedule_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """Delete an unused schedule and its delivery log from the recruiter view/database."""
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    row = db.query(models.InterviewSchedule).filter(models.InterviewSchedule.id == schedule_id).first()
    if not row:
        raise HTTPException(404, "Schedule not found")
    if row.status in {"in_progress", "completed"}:
        raise HTTPException(400, "An active or completed interview cannot be deleted")
    # Clear invitation/reminder delivery history associated with this unused schedule.
    db.query(models.EmailDeliveryLog).filter(models.EmailDeliveryLog.schedule_id == schedule_id).delete(synchronize_session=False)
    db.delete(row)
    db.commit()
    return {"deleted": True, "logs_cleared": True}


@router.get("/schedules/{schedule_id}/calendar.ics")
def download_calendar(schedule_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    row = db.query(models.InterviewSchedule).filter(models.InterviewSchedule.id == schedule_id).first()
    if not row:
        raise HTTPException(404, "Schedule not found")
    from app.services.email_service import build_calendar_attachment
    filename, content, media_type = build_calendar_attachment(row)
    return Response(content=content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/schedules/template.csv")
def schedule_template(user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    content = (
        "candidate_name,candidate_email,role,scheduled_start,duration_minutes,difficulty,interviewer_name\n"
        "Suriya J,suriya@example.com,Machine Learning Engineer,2026-08-10T10:00:00,10,adaptive,Maya\n"
    )
    return Response(content=content, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="interview_schedule_template.csv"'})


@router.get("/schedules")
def list_schedules(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    rows = db.query(models.InterviewSchedule).filter(models.InterviewSchedule.status != "cancelled").order_by(models.InterviewSchedule.scheduled_start.desc()).all()
    return [{
        "id": r.id, "candidate_name": r.candidate_name, "candidate_email": r.candidate_email,
        "role": r.role, "scheduled_start": r.scheduled_start, "duration_minutes": r.duration_minutes,
        "status": r.status, "interviewer_name": r.interviewer_name, "secure_token": r.secure_token,
        "invitation_sent_at": r.invitation_sent_at,
        "reminder_24h_sent_at": r.reminder_24h_sent_at,
        "reminder_1h_sent_at": r.reminder_1h_sent_at,
        "reminder_15m_sent_at": r.reminder_15m_sent_at,
        "reminder_5m_sent_at": r.reminder_5m_sent_at,
    } for r in rows]


@router.post("/schedules/{schedule_id}/resend-invitation")
def resend_schedule_invitation(schedule_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    schedule = db.query(models.InterviewSchedule).filter(models.InterviewSchedule.id == schedule_id).first()
    if not schedule:
        raise HTTPException(404, "Schedule not found")
    return scheduling_service.resend_invitation(db, schedule)


@router.post("/admin/reminders/run")
def run_reminders(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    return reminder_service.process_due_reminders(db)


@router.get("/admin/email-logs")
def email_logs(limit: int = 100, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    rows = db.query(models.EmailDeliveryLog).order_by(models.EmailDeliveryLog.created_at.desc()).limit(min(max(limit, 1), 500)).all()
    return [{
        "id": row.id,
        "recipient": row.recipient,
        "email_type": row.email_type,
        "subject": row.subject,
        "status": row.status,
        "provider": row.provider,
        "provider_id": row.provider_id,
        "error_message": row.error_message,
        "created_at": row.created_at,
    } for row in rows]


@router.get("/join/{token}")
def join_schedule(token: str, db: Session = Depends(get_db)):
    row = db.query(models.InterviewSchedule).filter(models.InterviewSchedule.secure_token == token).first()
    if not row:
        raise HTTPException(404, "Invalid interview invitation")
    state = scheduling_service.join_state(row)
    return {**state, "candidate_name": row.candidate_name, "candidate_email": row.candidate_email,
            "role": row.role, "scheduled_start": row.scheduled_start, "duration_minutes": row.duration_minutes,
            "interviewer_name": row.interviewer_name}


@router.get("/integrity/challenge", response_model=schemas.IntegrityChallengeResponse)
def integrity_challenge(user: models.User = Depends(get_current_user)):
    return integrity_service.create_voice_challenge(user.id)


@router.post("/integrity/verify-voice")
def verify_voice(payload: schemas.VoiceVerificationRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    enrollment = db.query(models.VoiceEnrollment).filter(models.VoiceEnrollment.user_id == user.id).first()
    try:
        result = integrity_service.verify_voice_sample(
            user.id, payload.challenge_id, payload.spoken_text, payload.model_dump(), enrollment
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if payload.interview_id:
        interview = _owned_interview(db, payload.interview_id, user)
        if result["status"] == "verified":
            integrity_service.add_event(db, interview, "verification_passed", 1, result["combined_confidence"], result)
        elif result["status"] == "failed":
            integrity_service.add_event(db, interview, "verification_failed", 30, 1 - result["combined_confidence"], result)
        else:
            integrity_service.add_event(db, interview, "voice_mismatch", 15, 1 - result["combined_confidence"], result)
    return result


@router.post("/voice-enrollment")
def voice_enrollment(payload: schemas.VoiceEnrollmentRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    row = db.query(models.VoiceEnrollment).filter(models.VoiceEnrollment.user_id == user.id).first()
    if not row:
        row = models.VoiceEnrollment(user_id=user.id)
        db.add(row)
    row.sample_count = (row.sample_count or 0) + 1
    row.mean_energy = payload.mean_energy
    row.dominant_frequency = payload.dominant_frequency
    row.spectral_centroid = payload.spectral_centroid
    row.pitch_variance = payload.pitch_variance
    row.profile_json = payload.profile_json
    row.updated_at = datetime.utcnow()
    db.commit()
    return {"enrolled": True, "sample_count": row.sample_count}


@router.get("/voice-enrollment")
def get_voice_enrollment(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    row = db.query(models.VoiceEnrollment).filter(models.VoiceEnrollment.user_id == user.id).first()
    return {"enrolled": bool(row), "profile": row.profile_json if row else None}


@router.post("/voice-enrollment-audio")
async def voice_enrollment_audio(audio: UploadFile = File(...), db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """Store a real reference audio sample (WAV) for the candidate, used by
    the speaker-embedding continuity check below instead of just the crude
    FFT feature profile from /voice-enrollment above.
    """
    content = await audio.read()
    if len(content) < 200:
        raise HTTPException(400, "Audio sample is too short to be usable as a voice reference.")
    os.makedirs(settings.VOICE_ENROLLMENT_STORAGE_DIR, exist_ok=True)
    path = os.path.join(settings.VOICE_ENROLLMENT_STORAGE_DIR, f"{user.id}.wav")
    with open(path, "wb") as fh:
        fh.write(content)
    row = db.query(models.VoiceEnrollment).filter(models.VoiceEnrollment.user_id == user.id).first()
    if not row:
        row = models.VoiceEnrollment(user_id=user.id)
        db.add(row)
    row.reference_audio_path = path
    row.updated_at = datetime.utcnow()
    db.commit()
    return {"enrolled": True}


@router.post("/integrity/voice-continuity")
def voice_continuity(payload: schemas.VoiceContinuityRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    interview = _owned_interview(db, payload.interview_id, user)
    enrollment = db.query(models.VoiceEnrollment).filter(models.VoiceEnrollment.user_id == user.id).first()
    result = integrity_service.verify_voice_continuity(payload.model_dump(), enrollment)
    if result["status"] in {"review","mismatch"}:
        event_result = integrity_service.add_event(db, interview, "voice_continuity_mismatch", 24, max(0.55,1-result["voice_match"]), result)
        # Count both the FFT-based and real speaker-embedding mismatch
        # signals together (see voice_mismatch_event_count) so a candidate
        # who trips one check twice and the other twice is recognized as the
        # same sustained pattern as tripping one check four times, instead
        # of neither counter ever reaching its own threshold alone.
        count = integrity_service.voice_mismatch_event_count(db, interview)
        result.update(event_result); result["warning_count"]=count
        if interview.status == models.InterviewStatus.TERMINATED_PROCTORING:
            result["terminated"] = True
            result["big_warning"] = False
        else:
            # Two-strike policy for a different voice or a played-back/
            # AI/phone-speaker answer (see verify_voice_continuity's
            # playback_risk): the FIRST flagged answer is a full-screen
            # warning to the candidate (not just a quiet status line) and an
            # immediate recruiter heads-up; a SECOND one, on this or the
            # stronger speaker-embedding check below (they share one fused
            # counter), ends the interview right away. This is intentionally
            # a much lower bar than a generic acoustic glitch would deserve
            # -- it exists because this signal set specifically targets "is
            # a live human, and the same one, actually answering" rather
            # than ordinary mic/background variation.
            result["big_warning"] = count == 1
            if count == 1:
                email_service.send_integrity_notification(db, interview, user, level="warning", event_type="voice_continuity_mismatch", count=count, voice_match=result["voice_match"], playback_risk=result.get("playback_risk"))
            if count >= 2:
                interview.status=models.InterviewStatus.TERMINATED_PROCTORING; interview.completed_at=datetime.utcnow(); db.commit()
                result["terminated"]=True
                _finalize_in_background(interview.id, models.InterviewStatus.TERMINATED_PROCTORING)
                email_service.send_integrity_notification(db, interview, user, level="terminated", event_type="voice_continuity_mismatch", count=count, voice_match=result["voice_match"], playback_risk=result.get("playback_risk"))
            else:
                result["terminated"]=False
    return result


@router.post("/integrity/voice-continuity-audio")
async def voice_continuity_audio(interview_id: str = Form(...), audio: UploadFile = File(...), db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """Real speaker-embedding counterpart to /integrity/voice-continuity above.

    Uses the integrity-engine's SpeechBrain ECAPA verifier against the
    candidate's enrolled reference sample (see /voice-enrollment-audio). Soft
    signal, same non-blocking philosophy as the FFT check: "no_baseline" and
    "unavailable" are expected, normal outcomes (no enrollment yet, or the
    integrity engine isn't reachable in this deployment) and never fail the
    request or the interview.
    """
    interview = _owned_interview(db, interview_id, user)
    enrollment = db.query(models.VoiceEnrollment).filter(models.VoiceEnrollment.user_id == user.id).first()
    candidate_audio = await audio.read()
    reference_path = enrollment.reference_audio_path if enrollment else None
    result = integrity_service.verify_voice_continuity_audio(reference_path, candidate_audio)
    # Second, independent question: is MORE THAN ONE voice present in this answer
    # (someone prompting / whispering answers in the background)?
    multi = integrity_service.detect_multiple_speakers(reference_path, candidate_audio)
    result["multiple_voices"] = False
    if multi.get("reliable") and int(multi.get("speaker_count", 1)) >= 2:
        prior = db.query(models.IntegrityEvent).filter(models.IntegrityEvent.interview_id == interview.id, models.IntegrityEvent.event_type == "multiple_speakers").count()
        integrity_service.add_event(db, interview, "multiple_speakers", 22, 0.75, multi)
        result["multiple_voices"] = True
        result["multi_voice_detail"] = multi
        if prior == 0:  # recruiters are emailed once, not after every answer
            try:
                email_service.send_integrity_notification(db, interview, user, level="warning", event_type="multiple_speakers", count=1)
            except Exception:
                logger.warning("Could not send multiple-speaker notification email")
    if result["status"] in {"review", "mismatch"}:
        confidence = max(0.55, 1 - result["voice_match"]) if result["voice_match"] is not None else 0.55
        event_result = integrity_service.add_event(db, interview, "voice_continuity_audio_mismatch", 26, confidence, result)
        # Fused with the FFT-based check's own count -- see
        # voice_mismatch_event_count -- so this is "how many times has
        # *either* voice signal suggested a different speaker", not two
        # independent counters that individually never reach their bar.
        count = integrity_service.voice_mismatch_event_count(db, interview)
        result.update(event_result); result["warning_count"] = count
        if interview.status == models.InterviewStatus.TERMINATED_PROCTORING:
            result["terminated"] = True
            result["big_warning"] = False
        else:
            # Same two-strike policy as /integrity/voice-continuity above,
            # and sharing the same fused counter -- a candidate who trips
            # this check once and the FFT-based one once is on their second
            # strike, not each check's own first. A real speaker-embedding
            # mismatch is materially stronger evidence than the FFT
            # heuristic, so if anything this bar is generous, not harsh.
            result["big_warning"] = count == 1
            if count == 1:
                email_service.send_integrity_notification(db, interview, user, level="warning", event_type="voice_continuity_audio_mismatch", count=count, voice_match=result["voice_match"], playback_risk=result.get("playback_risk"))
            if count >= 2:
                interview.status = models.InterviewStatus.TERMINATED_PROCTORING; interview.completed_at = datetime.utcnow(); db.commit()
                result["terminated"] = True
                _finalize_in_background(interview.id, models.InterviewStatus.TERMINATED_PROCTORING)
                email_service.send_integrity_notification(db, interview, user, level="terminated", event_type="voice_continuity_audio_mismatch", count=count, voice_match=result["voice_match"], playback_risk=result.get("playback_risk"))
            else:
                result["terminated"] = False
    return result


@router.post("/interviews/{interview_id}/end")
def end_interview(interview_id: str, reason: str = "integrity", db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """Called by the interview page whenever it ends an interview on its own side
    (integrity score too low, candidate left). Guarantees scoring, the PDF report
    and the result emails to the candidate and HR. Safe to call more than once."""
    interview = _owned_interview(db, interview_id, user)
    if interview.status == models.InterviewStatus.IN_PROGRESS:
        interview.status = models.InterviewStatus.TERMINATED_PROCTORING if reason == "integrity" else models.InterviewStatus.TERMINATED_NO_RESPONSE
        interview.completed_at = datetime.utcnow()
        db.commit()
    _finalize_in_background(interview.id, interview.status)
    return {"status": interview.status.value, "results_queued": True}


@router.post("/integrity-event")
def integrity_event(payload: schemas.IntegrityEventRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    interview = _owned_interview(db, payload.interview_id, user)
    result = integrity_service.add_event(db, interview, payload.event_type, payload.severity, payload.confidence, payload.details)
    critical = {"voice_mismatch","voice_continuity_mismatch","multiple_speakers","multiple_faces","phone_detected","playback_risk"}
    if payload.event_type in critical and result.get("action") == "review_or_terminate":
        count = db.query(models.IntegrityEvent).filter(models.IntegrityEvent.interview_id==interview.id, models.IntegrityEvent.event_type==payload.event_type).count()
        if count >= 2 and interview.status != models.InterviewStatus.TERMINATED_PROCTORING:
            interview.status=models.InterviewStatus.TERMINATED_PROCTORING; interview.completed_at=datetime.utcnow(); db.commit(); result["terminated"]=True
            _finalize_in_background(interview.id, models.InterviewStatus.TERMINATED_PROCTORING)
            email_service.send_integrity_notification(db, interview, user, level="terminated", event_type=payload.event_type, count=count)
    return result


@router.post("/classify-conversation")
def classify_conversation(payload: schemas.ConversationClassifyRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    _owned_interview(db, payload.interview_id, user)
    return ai_service.classify_conversation(payload.question_text, payload.transcript)


@router.post("/conversation-event")
def conversation_event(payload: schemas.ConversationEventRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    interview = _owned_interview(db, payload.interview_id, user)
    row = models.ConversationEvent(
        interview_id=interview.id, speaker=payload.speaker, event_type=payload.event_type,
        text=(payload.text or "")[:5000], metadata_json=payload.metadata_json,
    )
    db.add(row); db.commit(); db.refresh(row)
    return {"id": row.id, "created_at": row.created_at}


@router.get("/admin/interviews/{interview_id}/replay")
def replay_manifest(interview_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    interview = db.query(models.Interview).filter(models.Interview.id == interview_id).first()
    if not interview:
        raise HTTPException(404, "Interview not found")
    candidate = db.query(models.User).filter(models.User.id == interview.user_id).first()
    conversations = db.query(models.ConversationEvent).filter(models.ConversationEvent.interview_id == interview_id).order_by(models.ConversationEvent.created_at).all()
    integrity = db.query(models.IntegrityEvent).filter(models.IntegrityEvent.interview_id == interview_id).order_by(models.IntegrityEvent.created_at).all()
    responses = (db.query(models.QuestionAnswer).join(models.InterviewRound, models.QuestionAnswer.round_id == models.InterviewRound.id).filter(models.InterviewRound.interview_id == interview_id).order_by(models.QuestionAnswer.answered_at).all())
    origin = interview.started_at
    def offset(ts):
        return max(0.0, round((ts - origin).total_seconds(), 3)) if ts and origin else 0.0
    timeline = []
    for row in conversations:
        timeline.append({"kind": "conversation", "at": offset(row.created_at), "speaker": row.speaker, "event_type": row.event_type, "text": row.text, "details": row.metadata_json or {}})
    for row in integrity:
        timeline.append({"kind": "integrity", "at": offset(row.created_at), "event_type": row.event_type, "severity": row.severity, "confidence": row.confidence, "details": row.details or {}})
    for row in responses:
        timeline.append({"kind": "answer", "at": offset(row.answered_at), "question_id": row.question_id, "text": row.transcript, "score": row.score, "feedback": row.feedback})
    timeline.sort(key=lambda item: item["at"])
    return {
        "interview": {"id": interview.id, "candidate_name": candidate.full_name if candidate else "Candidate", "candidate_email": candidate.email if candidate else "", "role": interview.role, "started_at": interview.started_at, "completed_at": interview.completed_at, "duration_seconds": offset(interview.completed_at) if interview.completed_at else None, "overall_score": interview.overall_score, "integrity_score": interview.integrity_score, "decision": interview.decision},
        "has_recording": bool(interview.recording_path and os.path.exists(interview.recording_path)),
        "timeline": timeline,
    }


@router.post("/recording/consent")
def recording_consent(payload: schemas.RecordingConsentRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    interview = _owned_interview(db, payload.interview_id, user)
    interview.consent_recording = payload.consent
    db.commit()
    return {"consent": interview.consent_recording}


@router.post("/recording/upload")
async def upload_recording(interview_id: str = Form(...), recording: UploadFile = File(...), db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    interview = _owned_interview(db, interview_id, user)
    if not interview.consent_recording:
        raise HTTPException(400, "Recording consent is required")
    os.makedirs(settings.RECORDING_STORAGE_DIR, exist_ok=True)
    ext = os.path.splitext(recording.filename or "recording.webm")[1] or ".webm"
    filename = f"interview_{interview.id}_{uuid.uuid4().hex}{ext}"
    path = os.path.join(settings.RECORDING_STORAGE_DIR, filename)
    content = await recording.read()
    if len(content) > 250 * 1024 * 1024:
        raise HTTPException(413, "Recording is too large")
    with open(path, "wb") as f:
        f.write(content)
    path = _remux_recording_for_seeking(path)
    interview.recording_path = path
    db.commit()
    return {"uploaded": True, "filename": filename}


@router.get("/recording/{interview_id}")
def download_recording(interview_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    interview = _owned_interview(db, interview_id, user)
    if not interview.recording_path or not os.path.exists(interview.recording_path):
        raise HTTPException(404, "Recording not available")
    # The upload can be either container depending on the candidate's
    # browser (mp4 on Safari, webm elsewhere -- see interview/page.tsx).
    # Serving every file back as "video/webm" regardless of what's actually
    # stored on disk broke playback for any mp4 recording, so this now
    # matches the response's Content-Type/filename to the real extension.
    ext = os.path.splitext(interview.recording_path)[1].lstrip(".").lower() or "webm"
    media_type = "video/mp4" if ext == "mp4" else "video/webm"
    return FileResponse(interview.recording_path, filename=f"interview_{interview.id}.{ext}", media_type=media_type)


@router.post("/admin/interviews/{interview_id}/send-results")
def resend_result_emails(interview_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    interview = db.query(models.Interview).filter(models.Interview.id == interview_id).first()
    if not interview:
        raise HTTPException(404, "Interview not found")
    candidate = db.query(models.User).filter(models.User.id == interview.user_id).first()
    if not candidate:
        raise HTTPException(404, "Candidate not found")
    # Manual resend intentionally clears timestamps so an admin can retry a failed or lost email.
    interview.candidate_result_email_sent_at = None
    interview.recruiter_result_email_sent_at = None
    db.commit()
    from app.services.email_service import send_result_emails
    return send_result_emails(db, interview, candidate)


@router.get("/admin/interviews")
def admin_interviews(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user):
        raise HTTPException(403, "Admin access required")
    rows = db.query(models.Interview).order_by(models.Interview.started_at.desc()).all()
    result = []
    for r in rows:
        candidate = db.query(models.User).filter(models.User.id == r.user_id).first()
        result.append({
            "id": r.id, "candidate_name": candidate.full_name if candidate else "Unknown",
            "candidate_email": candidate.email if candidate else "", "role": r.role,
            "status": r.status.value, "started_at": r.started_at, "completed_at": r.completed_at,
            "overall_score": r.overall_score, "integrity_score": r.integrity_score,
            # bool(r.recording_path) alone was true as long as the DB row had
            # *ever* had a path written to it, even if that file no longer
            # exists on disk -- so the admin list could show a working-looking
            # "watch recording" button that then 404s. Matches the check the
            # replay-manifest endpoint above already uses.
            "decision": r.decision, "has_recording": bool(r.recording_path and os.path.exists(r.recording_path)),
            "candidate_result_email_sent_at": r.candidate_result_email_sent_at,
            "recruiter_result_email_sent_at": r.recruiter_result_email_sent_at,
        })
    return result


@router.get("/admin/system-health")
def system_health(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    if not _is_admin(user): raise HTTPException(403, "Admin access required")
    import httpx
    checks={"database":True,"email_configured":bool(settings.RESEND_API_KEY or settings.SMTP_HOST),"recording_storage":os.path.isdir(settings.RECORDING_STORAGE_DIR),"gemini_configured":bool(settings.GEMINI_API_KEY)}
    try: checks["integrity_engine"]=httpx.get("http://integrity-engine:8100/health",timeout=3).status_code==200
    except Exception: checks["integrity_engine"]=False
    return checks
