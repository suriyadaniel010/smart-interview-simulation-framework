import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File
from sqlalchemy.orm import Session

from app.database import get_db
from app import models, schemas
from app.security import get_current_user
from app.config import settings
from app.rate_limit import limiter
from app.services import adaptive_engine, speech_service, interview_director

router = APIRouter(prefix="/api/interview", tags=["interview"])


def _get_owned_interview(db: Session, interview_id: str, user: models.User) -> models.Interview:
    interview = db.query(models.Interview).filter(models.Interview.id == interview_id).first()
    if not interview:
        raise HTTPException(status_code=404, detail="Interview not found")
    if interview.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this interview")
    return interview


@router.post("/start", response_model=schemas.InterviewStartResponse)
@limiter.limit("20/minute")
def start_interview(request: Request, payload: schemas.InterviewStartRequest = schemas.InterviewStartRequest(), db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    # /start is intentionally idempotent. React development mode can invoke the
    # mounting effect twice; a duplicate request must resume the same interview
    # instead of terminating the first one and creating a second session.
    existing = (
        db.query(models.Interview)
        .filter(models.Interview.user_id == current_user.id, models.Interview.status == models.InterviewStatus.IN_PROGRESS)
        .order_by(models.Interview.started_at.desc())
        .first()
    )
    if existing:
        try:
            return adaptive_engine.resume_interview(db, existing)
        except ValueError:
            # Corrupt/incomplete sessions are closed defensively, then a fresh
            # interview can be created below.
            existing.status = models.InterviewStatus.TERMINATED_NO_RESPONSE
            db.commit()

    schedule = None
    if payload.schedule_token:
        schedule = db.query(models.InterviewSchedule).filter(models.InterviewSchedule.secure_token == payload.schedule_token).first()
        if not schedule:
            raise HTTPException(status_code=404, detail="Invalid schedule token")
        if schedule.candidate_email.lower() != current_user.email.lower():
            raise HTTPException(status_code=403, detail="This invitation is linked to a different email. Reopen the invitation link so the secure candidate session can be restored.")
        from app.services.scheduling_service import join_state
        state = join_state(schedule)
        if not state.get("can_join"):
            raise HTTPException(status_code=400, detail=f"Interview cannot start: {state.get('state')}")
        schedule.status = "in_progress"
        db.commit()
    result = adaptive_engine.start_interview(db, current_user, schedule)
    db.add(models.ConversationEvent(interview_id=result["interview_id"], speaker="system", event_type="interview_started", text=result.get("opening_message") or ""))
    db.add(models.ConversationEvent(interview_id=result["interview_id"], speaker="interviewer", event_type="question", text=result.get("question_text") or "", metadata_json={"question_id": result.get("question_id"), "round": result.get("round_name")}))
    db.commit()
    return result


@router.post("/submit-answer", response_model=schemas.SubmitAnswerResponse)
def submit_answer(
    payload: schemas.SubmitAnswerRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    interview = _get_owned_interview(db, payload.interview_id, current_user)
    if interview.status != models.InterviewStatus.IN_PROGRESS:
        raise HTTPException(status_code=400, detail="Interview is not currently in progress")

    db.add(models.ConversationEvent(interview_id=interview.id, speaker="candidate", event_type="utterance", text=payload.transcript, metadata_json={"question_id": payload.question_id}))
    db.commit()
    try:
        result = adaptive_engine.submit_answer(db, interview, payload.question_id, payload.transcript, payload.nervousness_score)
        reply_text = result.get("feedback") or result.get("termination_message") or ""
        if reply_text:
            db.add(models.ConversationEvent(interview_id=interview.id, speaker="interviewer", event_type="feedback", text=reply_text, metadata_json={"next_action": result.get("next_action")}))
        next_q = result.get("next_question") or {}
        if next_q.get("question_text"):
            db.add(models.ConversationEvent(interview_id=interview.id, speaker="interviewer", event_type="question", text=next_q.get("question_text"), metadata_json={"question_id": next_q.get("question_id"), "round": next_q.get("round_name")}))
        db.commit()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return result


@router.post("/preview-answer", response_model=schemas.PreviewAnswerResponse)
@limiter.limit("120/minute")
def preview_answer(
    request: Request,
    payload: schemas.PreviewAnswerRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    """Instant, unauthoritative scoring of a still-growing transcript.

    Called every couple of seconds while the candidate is still speaking
    (debounced client-side), not once at the end -- this is what lets the
    interview react to how the answer is shaping up (a quiet "good, keep
    going" or "let's refocus on X") instead of the candidate waiting several
    seconds after they stop talking before anything happens. Always the
    local heuristic (never Gemini, never a database write), so it stays
    cheap enough to call this often. The generous rate limit reflects that
    call pattern -- it is not a login-style endpoint.
    """
    interview = _get_owned_interview(db, payload.interview_id, current_user)
    round_obj = (
        db.query(models.InterviewRound)
        .filter(models.InterviewRound.interview_id == interview.id)
        .order_by(models.InterviewRound.round_index.desc())
        .first()
    )
    if not round_obj:
        return schemas.PreviewAnswerResponse()
    qa = (
        db.query(models.QuestionAnswer)
        .filter(models.QuestionAnswer.round_id == round_obj.id, models.QuestionAnswer.question_id == payload.question_id)
        .order_by(models.QuestionAnswer.asked_at.desc())
        .first()
    )
    if not qa:
        return schemas.PreviewAnswerResponse()
    from app.services import ai_service
    preview = ai_service.preview_heuristic(qa.question_text, payload.partial_transcript)
    return schemas.PreviewAnswerResponse(**preview)


@router.get("/cue-phrases", response_model=schemas.CuePhrasesResponse)
def cue_phrases(current_user: models.User = Depends(get_current_user)):
    """Pre-synthesized audio for every backchannel cue phrase.

    Fetched once, right when the interview page loads, so a live cue later
    (see conversationalCues.decideCue on the frontend) is just picking one
    already-cached URL and playing it -- speech_service.synthesize_speech
    itself is content-hash cached on disk, so repeated calls across
    interviews are nearly free, but this endpoint still lets the frontend
    avoid ever synthesizing on the hot path of a live pause.
    """
    out: dict[str, list[schemas.CuePhrase]] = {}
    for kind, phrases in interview_director.BACKCHANNEL_PHRASES.items():
        entries = []
        for text in phrases:
            filename = speech_service.synthesize_speech(text)
            entries.append(schemas.CuePhrase(text=text, tts_audio_url=f"/api/audio/{filename}" if filename else ""))
        out[kind] = entries
    # below_50 / below_40 map to the integrity_warning / integrity_terminate
    # response fields (see schemas.CuePhrasesResponse) -- same pre-synthesis
    # pattern as the backchannel phrases above, so the frontend never has to
    # fall back to the browser's own TTS for these.
    field_by_alert_kind = {"below_50": "integrity_warning", "below_40": "integrity_terminate"}
    for kind, phrases in interview_director.INTEGRITY_ALERT_PHRASES.items():
        entries = []
        for text in phrases:
            filename = speech_service.synthesize_speech(text)
            entries.append(schemas.CuePhrase(text=text, tts_audio_url=f"/api/audio/{filename}" if filename else ""))
        out[field_by_alert_kind[kind]] = entries
    return schemas.CuePhrasesResponse(**out)


@router.post("/transcribe")
async def transcribe_audio(
    audio: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
):
    """
    Optional server-side transcription endpoint used when the frontend
    records raw audio instead of using the browser's SpeechRecognition API.
    The free Gemini build normally uses browser speech recognition instead.
    """
    os.makedirs(settings.AUDIO_STORAGE_DIR, exist_ok=True)
    tmp_path = os.path.join(settings.AUDIO_STORAGE_DIR, f"upload_{uuid.uuid4().hex}.webm")
    with open(tmp_path, "wb") as f:
        f.write(await audio.read())

    try:
        transcript = speech_service.transcribe_audio(tmp_path)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    return {"transcript": transcript}


@router.post("/no-response-event", response_model=dict)
def no_response_event(
    payload: schemas.NoResponseEventRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    interview = _get_owned_interview(db, payload.interview_id, current_user)
    result = adaptive_engine.handle_no_response(db, interview, payload.stage)
    return result


@router.post("/proctoring-event", response_model=schemas.ProctoringEventResponse)
def proctoring_event(
    payload: schemas.ProctoringEventRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    interview = _get_owned_interview(db, payload.interview_id, current_user)
    result = adaptive_engine.handle_proctoring_event(db, interview, payload.event_type)
    return result


@router.get("/{interview_id}/status")
def interview_status(
    interview_id: str,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    interview = _get_owned_interview(db, interview_id, current_user)
    return {"status": interview.status.value, "current_round_index": interview.current_round_index}
