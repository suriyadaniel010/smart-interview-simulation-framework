"""
Core adaptive interview engine.

Responsible for:
  - Starting an interview and picking the first question
  - Scoring submitted answers via ai_service
  - Deciding whether to ask a follow-up, move to the next question,
    close out the round, or end the interview
  - Adjusting difficulty based on how the candidate is doing
  - Persisting everything to the database and to QuestionHistory so the
    same question is never served twice to the same candidate

This module is intentionally the single source of truth for interview
flow -- routers stay thin and just call into here.
"""
import logging
import re
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app import models
from app.config import settings
from app.services import question_bank, ai_service, speech_service, interview_director

logger = logging.getLogger("mock_interview_system.adaptive_engine")


ROUNDS = settings.ROUNDS
QUESTIONS_PER_ROUND = settings.QUESTIONS_PER_ROUND


def _record_history(db: Session, user_id: str, question: dict, round_name: str, score: Optional[float] = None):
    entry = models.QuestionHistory(
        user_id=user_id,
        question_id=question["id"],
        round_name=round_name,
        difficulty=question["difficulty"],
        answer_score=score,
    )
    db.add(entry)


def _tts_url_for(text: str) -> str:
    filename = speech_service.synthesize_speech(text)
    if filename:
        return f"/api/audio/{filename}"
    return ""  # empty means frontend should use browser speechSynthesis fallback


def _answer_meta_question(db: Session, category: str, interview: models.Interview, round_obj: models.InterviewRound, qa: models.QuestionAnswer) -> str:
    """Build the spoken answer for a bounded interview-logistics question.

    Every fact here comes from this interview's own real state (ROUNDS,
    round_obj.round_index, interview.scheduled_end, QUESTIONS_PER_ROUND) --
    never a model guess -- and every branch ends by returning to the current
    question so the candidate isn't left hanging.
    """
    total_rounds = len(ROUNDS)
    current_round_number = round_obj.round_index + 1
    round_label = settings.ROUND_LABELS.get(round_obj.round_name, round_obj.round_name.replace("_", " ").title())
    if category == "rounds_remaining":
        remaining = total_rounds - current_round_number
        if remaining <= 0:
            fact = f"This is the final round, round {current_round_number} of {total_rounds}: {round_label}."
        else:
            fact = f"You are in round {current_round_number} of {total_rounds}: {round_label}. {remaining} round{'s' if remaining != 1 else ''} remain after this one."
    elif category == "time_remaining":
        if interview.scheduled_end:
            remaining_seconds = (interview.scheduled_end - datetime.utcnow()).total_seconds()
            if remaining_seconds <= 0:
                fact = "The scheduled interview time has just about ended."
            else:
                minutes = max(1, round(remaining_seconds / 60))
                fact = f"You have about {minutes} minute{'s' if minutes != 1 else ''} remaining in this interview."
        else:
            fact = "This session does not have a strict countdown; please answer at a natural, unhurried pace."
    elif category == "questions_remaining":
        fact = f"Each round has {QUESTIONS_PER_ROUND} questions, and I ask a simpler follow-up only if it helps clarify your answer."
    elif category == "scoring_method":
        fact = "I score each answer on how accurately and completely it covers the key technical concept, not on how long the answer is."
    elif category == "expected_answer":
        fact = _expected_answer_explanation(db, round_obj)
    else:  # progress_check
        fact = "I can't share a running score during the interview, since it's still in progress, but you'll receive a full breakdown in your report at the end."
    return f"{fact} Now, back to the current question: {qa.question_text}"


def _expected_answer_explanation(db: Session, round_obj: models.InterviewRound) -> str:
    """Plain-language explanation of what a candidate's last answer was missing.

    Answers "what could I have said / what did you expect" -- a genuine
    conversational ask that used to have nowhere to go (it fell through to
    the normal answer pipeline and got scored as a bad answer to the CURRENT
    question). This looks at the most recently *answered* question in this
    round (not the one currently being asked, which the candidate hasn't
    answered yet) and reads back its own recorded missing/expected concepts
    -- the same ones the rubric already used to score it -- in plain,
    simple words, never a guess.
    """
    last_answered = (
        db.query(models.QuestionAnswer)
        .filter(models.QuestionAnswer.round_id == round_obj.id, models.QuestionAnswer.answered_at.isnot(None))
        .order_by(models.QuestionAnswer.answered_at.desc())
        .first()
    )
    if not last_answered:
        return "You haven't answered a question in this round yet, so there's nothing to review just yet."
    details = last_answered.evaluation_details or {}
    missing = details.get("missing_concepts") or details.get("missing_points") or []
    if missing:
        points = ", ".join(missing[:3])
        return f"For \"{last_answered.question_text}\", the key point I was expecting that your answer didn't fully cover was: {points}."
    score = last_answered.score
    if score is not None and score >= 7.0:
        return f"For \"{last_answered.question_text}\", your answer already covered the key idea well -- there wasn't a specific point missing."
    return f"For \"{last_answered.question_text}\", I was mainly looking for a clear, direct definition followed by one concrete example."




def resume_interview(db: Session, interview: models.Interview) -> dict:
    """Return the currently active unanswered question for an in-progress interview.

    This makes /start idempotent, which is especially important in React development
    mode where effects can be invoked twice.
    """
    round_obj = (
        db.query(models.InterviewRound)
        .filter(models.InterviewRound.interview_id == interview.id)
        .order_by(models.InterviewRound.round_index.desc())
        .first()
    )
    if not round_obj:
        raise ValueError("Active interview has no round")
    qa = (
        db.query(models.QuestionAnswer)
        .filter(models.QuestionAnswer.round_id == round_obj.id, models.QuestionAnswer.answered_at.is_(None))
        .order_by(models.QuestionAnswer.asked_at.desc())
        .first()
    )
    if not qa:
        qa = (
            db.query(models.QuestionAnswer)
            .filter(models.QuestionAnswer.round_id == round_obj.id)
            .order_by(models.QuestionAnswer.asked_at.desc())
            .first()
        )
    if not qa:
        raise ValueError("Active interview has no question")
    # If the page was reloaded while the candidate was mid-checkpoint (see
    # pending_round_checkpoint), qa.question_text is the still-withheld next
    # question -- resuming must re-ask the checkpoint, not blurt out the
    # question it's supposed to be gating.
    spoken = qa.question_text
    if isinstance(qa.evaluation_details, dict) and qa.evaluation_details.get("pending_round_checkpoint"):
        label = settings.ROUND_LABELS.get(round_obj.round_name, round_obj.round_name.replace("_", " ").title())
        spoken = f"Welcome back. Do you have any doubts about the round you just finished, or shall we move on to {label}?"
    return {
        "interview_id": interview.id,
        "round_name": round_obj.round_name,
        "round_index": round_obj.round_index,
        "question_id": qa.question_id,
        "question_text": spoken,
        "difficulty": qa.difficulty,
        "opening_message": spoken,
        "tts_audio_url": _tts_url_for(spoken),
        "ends_at": interview.scheduled_end,
        "interviewer_name": interview.interviewer_name,
    }

def start_interview(db: Session, user: models.User, schedule: models.InterviewSchedule | None = None) -> dict:
    now = datetime.utcnow()
    duration = schedule.duration_minutes if schedule else settings.INTERVIEW_DURATION_MINUTES
    interviewer_name = schedule.interviewer_name if schedule else "Maya"
    scheduled_start = schedule.scheduled_start if schedule else now
    scheduled_end = (schedule.scheduled_start + timedelta(minutes=duration)) if schedule else (now + timedelta(minutes=duration))
    interview = models.Interview(user_id=user.id, current_round_index=0, started_at=now, scheduled_start=scheduled_start, scheduled_end=scheduled_end, interviewer_name=interviewer_name, role=schedule.role if schedule else "Machine Learning Engineer")
    db.add(interview)
    db.flush()

    round_name = ROUNDS[0]
    round_obj = models.InterviewRound(interview_id=interview.id, round_name=round_name, round_index=0)
    db.add(round_obj)
    db.flush()

    question = question_bank.get_next_question(db, user.id, round_name, difficulty="easy")
    qa = models.QuestionAnswer(
        round_id=round_obj.id,
        question_id=question["id"],
        question_text=question["text"],
        difficulty=question["difficulty"],
    )
    db.add(qa)
    _record_history(db, user.id, question, round_name)
    db.commit()

    first_name = (user.full_name or "candidate").strip().split()[0]
    # datetime.now().hour used to read the SERVER's clock -- inside Docker
    # that's always UTC, not the candidate's actual local time. India is
    # UTC+5:30, so an evening/night interview in IST could land in the
    # afternoon UTC window and greet the candidate with "Good afternoon"
    # while it was actually night for them. Using DISPLAY_TIMEZONE (the same
    # setting the dashboard already uses for displaying times) makes the
    # greeting match the candidate's actual clock instead of the server's.
    try:
        hour = datetime.now(ZoneInfo(settings.DISPLAY_TIMEZONE)).hour
    except Exception:
        hour = datetime.now().hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    opening = (
        f"{greeting}, {first_name}. I am {interviewer_name}, your AI interviewer today. How are you doing? "
        "Thank you for joining. We will keep this conversation focused and finish within the scheduled time. "
        f"To begin, {question['text']}"
    )
    return {
        "interview_id": interview.id,
        "round_name": round_name,
        "round_index": 0,
        "question_id": question["id"],
        "question_text": question["text"],
        "difficulty": question["difficulty"],
        "opening_message": opening,
        "tts_audio_url": _tts_url_for(opening),
        "ends_at": interview.scheduled_end,
        "interviewer_name": interview.interviewer_name,
    }


def _current_round(db: Session, interview: models.Interview) -> models.InterviewRound:
    return (
        db.query(models.InterviewRound)
        .filter(models.InterviewRound.interview_id == interview.id)
        .order_by(models.InterviewRound.round_index.desc())
        .first()
    )


def _round_answered_count(db: Session, round_obj: models.InterviewRound) -> int:
    return (
        db.query(models.QuestionAnswer)
        .filter(models.QuestionAnswer.round_id == round_obj.id, models.QuestionAnswer.answered_at.isnot(None))
        .count()
    )


def _finalize_round(db: Session, interview: models.Interview, round_obj: models.InterviewRound) -> dict:
    qas = (
        db.query(models.QuestionAnswer)
        .filter(models.QuestionAnswer.round_id == round_obj.id)
        .all()
    )
    scores = [qa.score for qa in qas if qa.score is not None]
    avg_score = sum(scores) / len(scores) if scores else 0.0

    dimension_rows = [
        (qa.evaluation_details or {}).get("scores", {})
        for qa in qas
        if qa.score is not None and qa.evaluation_details
    ]

    def dimension_average(name: str, default: float) -> float:
        values = [float(row[name]) for row in dimension_rows if row.get(name) is not None]
        return round(sum(values) / len(values), 1) if values else round(default, 1)

    round_obj.technical_score = dimension_average("technical", avg_score)
    round_obj.communication_score = dimension_average("communication", avg_score)
    round_obj.confidence_score = dimension_average("confidence", avg_score)

    advance = avg_score >= settings.MIN_ROUND_SCORE_TO_ADVANCE
    round_obj.advanced_to_next = advance
    db.commit()

    return {
        "round_name": round_obj.round_name,
        "technical_score": round_obj.technical_score,
        "communication_score": round_obj.communication_score,
        "confidence_score": round_obj.confidence_score,
        "advanced_to_next": advance,
    }


def _finalize_interview(db: Session, interview: models.Interview, terminated_early: bool = False, final_status: "models.InterviewStatus | None" = None) -> None:
    rounds = (
        db.query(models.InterviewRound)
        .filter(models.InterviewRound.interview_id == interview.id)
        .all()
    )
    tech = [r.technical_score for r in rounds if r.technical_score is not None]
    comm = [r.communication_score for r in rounds if r.communication_score is not None]
    conf = [r.confidence_score for r in rounds if r.confidence_score is not None]

    interview.technical_score = round(sum(tech) / len(tech), 1) if tech else 0.0
    interview.communication_score = round(sum(comm) / len(comm), 1) if comm else 0.0
    interview.confidence_score = round(sum(conf) / len(conf), 1) if conf else 0.0
    interview.overall_score = round(
        (interview.technical_score * 0.5 + interview.communication_score * 0.3 + interview.confidence_score * 0.2), 1
    )
    interview.decision = "Strong Fit - Proceed to HR Review" if interview.overall_score >= 8.0 else ("Proceed to HR Review" if interview.overall_score >= 6.0 else "Needs Development - HR Review")

    qa_summary = []
    for r in rounds:
        for qa in r.qa_pairs:
            qa_summary.append({
                "round": r.round_name, "question": qa.question_text, "answer": qa.transcript or "",
                "score": qa.score or 0.0, "feedback": qa.feedback or "", "details": qa.evaluation_details or {},
            })
    round_results = [{
        "round_name": r.round_name,
        "technical_score": r.technical_score,
        "communication_score": r.communication_score,
    } for r in rounds]

    narrative = ai_service.generate_final_report_narrative(qa_summary, round_results)
    interview.strengths = narrative.get("strengths", [])
    interview.weaknesses = narrative.get("weaknesses", [])
    interview.recommendations = narrative.get("recommendations", [])

    # A professional mock interview always receives a complete final report.
    interview.status = final_status or models.InterviewStatus.COMPLETED
    interview.completed_at = interview.completed_at or datetime.utcnow()
    db.commit()
    candidate = db.query(models.User).filter(models.User.id == interview.user_id).first()
    if candidate:
        try:
            from app.services.email_service import send_result_emails
            send_result_emails(db, interview, candidate)
        except Exception:
            # Email/PDF provider problems must never invalidate a completed interview.
            import logging
            logging.getLogger("mock_interview_system.email").exception("Result email workflow failed")


# Short, low-content replies to the round-checkpoint prompt ("do you have
# any doubts, or shall we move on?") that mean "go ahead" rather than a real
# doubt. Deliberately generous/simple rather than model-classified: this is
# a yes/no gate, not open-ended understanding, and a candidate who is ready
# to continue should never be stuck here over a phrasing this list doesn't
# happen to include -- the 10-second no-reply timeout (see the frontend)
# is the real safety net for that.
_CHECKPOINT_CONTINUE_PHRASES = (
    "yes", "yeah", "yep", "yup", "ok", "okay", "no doubt", "no doubts", "nothing",
    "none", "let us continue", "lets continue", "let's continue", "continue", "move on", "move ahead",
    "ready", "i am ready", "i'm ready", "im ready", "go ahead", "no questions", "all good",
    "sure", "fine", "let's go", "lets go", "start",
    # Deliberately NOT "no" -- a bare "no" here means "no, I'm not ready" (see
    # _handle_round_checkpoint_reply), the opposite of continuing. It used to
    # be lumped in with "no doubts"/"no questions", which meant saying "no"
    # to ask for a moment was misread as "go ahead" and skipped straight to
    # the next round.
)


def _looks_like_continue(transcript: str) -> bool:
    """Whether a round-checkpoint reply means "go ahead" rather than "not yet".

    Empty counts as "go ahead" too -- the frontend calls this same path with
    an empty transcript after a no-response window at the checkpoint (10s on
    the first ask, 20s if the candidate already asked to wait -- see
    is_checkpoint_waiting), and per the requested behaviour that should
    auto-advance to the next round quietly, not nudge/terminate the way
    silence during an actual scored question does.
    """
    text = (transcript or "").strip().lower()
    if not text:
        return True
    words = re.findall(r"[a-z0-9']+", text)
    if len(words) > 6:
        return False  # a real sentence here is almost certainly a doubt, not a quick yes/no
    return any(phrase in text for phrase in _CHECKPOINT_CONTINUE_PHRASES)


def _reveal_pending_question(db: Session, qa: models.QuestionAnswer, round_obj: models.InterviewRound) -> dict:
    """Actually ask the next round's first question, held back until now."""
    qa.evaluation_details = None
    db.commit()
    return {
        "score": 0.0, "feedback": "", "next_action": "next_question",
        "next_question": {
            "question_id": qa.question_id, "question_text": qa.question_text, "display_question": qa.question_text,
            "difficulty": qa.difficulty, "round_name": round_obj.round_name, "round_index": round_obj.round_index,
            "tts_audio_url": _tts_url_for(qa.question_text),
        },
    }


def _handle_round_checkpoint_reply(db: Session, interview: models.Interview, round_obj: models.InterviewRound, qa: models.QuestionAnswer, transcript: str) -> dict:
    """Handle whatever the candidate says in reply to a round-checkpoint prompt.

    Deliberately simple, by request: this is not a "do you have any doubts"
    Q&A anymore (that used to explain the previous answer back to the
    candidate, which read as an interrogation rather than a courteous
    pause). It's now a plain yes/not-yet: either they're ready (reveal the
    withheld question) or they're not, in which case the interviewer just
    says it will wait and stays quiet -- no probing for what the "doubt"
    was. This never consumes/scores a question, and the wait can be
    re-entered as many times as the candidate needs.
    """
    if _looks_like_continue(transcript):
        return _reveal_pending_question(db, qa, round_obj)
    # Anything else means "not ready yet". Mark this question as already in
    # the extended wait so the frontend (see is_checkpoint_waiting in
    # interview/page.tsx) knows to: (a) give a longer no-response window
    # before continuing on its own, and (b) stop flagging the candidate for
    # being off-camera while they take a moment -- someone who just said
    # "give me a second" stepping out of frame briefly is not a proctoring
    # concern.
    already_waiting = isinstance(qa.evaluation_details, dict) and bool(qa.evaluation_details.get("checkpoint_waiting"))
    message = "Take your time. Let me know when you are ready." if already_waiting else "Okay, I will wait. Let me know when you are ready to continue."
    details = dict(qa.evaluation_details or {})
    details["checkpoint_waiting"] = True
    qa.evaluation_details = details
    db.commit()
    return {
        "score": 0.0, "feedback": message, "next_action": "repeat_question",
        "next_question": {
            "question_id": qa.question_id, "question_text": message,
            "display_question": message,
            "difficulty": qa.difficulty, "round_name": round_obj.round_name, "round_index": round_obj.round_index,
            "tts_audio_url": _tts_url_for(message), "is_checkpoint": True, "is_checkpoint_waiting": True,
        },
    }


def submit_answer(db: Session, interview: models.Interview, question_id: str, transcript: str, nervousness_score: Optional[float] = None) -> dict:
    if interview.scheduled_end and datetime.utcnow() >= interview.scheduled_end:
        _finalize_interview(db, interview, terminated_early=True)
        return {"score": 0.0, "feedback": "The scheduled interview time has ended.", "next_action": "interview_complete", "interview_status": interview.status.value, "termination_message": "The scheduled interview time is complete. Thank you for your time.", "tts_audio_url": _tts_url_for("The scheduled interview time is complete. Thank you for your time.")}
    round_obj = _current_round(db, interview)
    qa = (
        db.query(models.QuestionAnswer)
        .filter(models.QuestionAnswer.round_id == round_obj.id, models.QuestionAnswer.question_id == question_id)
        .order_by(models.QuestionAnswer.asked_at.desc())
        .first()
    )
    if qa is None:
        raise ValueError("Question not found for this interview/round")

    # The next round's question was already created at the moment the
    # previous round finished, but held back behind this checkpoint -- see
    # where `pending_round_checkpoint` is set above. Whatever the candidate
    # says in reply to the checkpoint prompt is never a real answer to that
    # question (they haven't heard it yet), so it's routed away from the
    # normal scoring pipeline entirely.
    if isinstance(qa.evaluation_details, dict) and qa.evaluation_details.get("pending_round_checkpoint"):
        return _handle_round_checkpoint_reply(db, interview, round_obj, qa, transcript)

    # Interview Director: understand intent before scoring. Clarification, candidate questions,
    # requests to repeat, pauses and other conversational turns never consume a scored answer.
    # Detect common external-assistant artifacts as a risk signal, not proof of cheating.
    low_text = transcript.lower()
    if any(x in low_text for x in ("if you want i can share", "let me know what you would like", "i can also provide", "what would you like to explore next")):
        try:
            from app.services import integrity_service
            integrity_service.add_event(db, interview, "possible_external_assistance", 14, 0.72, {"question_id": question_id, "reason": "assistant_style_phrase"})
        except Exception:
            # A missed risk-signal write must never break answer submission,
            # but it should still be visible server-side -- silently losing
            # an integrity event used to leave no trace at all.
            logger.exception("Failed to record possible_external_assistance integrity event for interview %s", interview.id)
    # Bounded interview-logistics FAQ, checked before conversation
    # classification (and before any Gemini call) so a genuine "how many
    # rounds are left" always gets a real, deterministic answer pulled from
    # this interview's own state -- never a guess, and never at the cost of
    # an extra LLM round-trip for something a lookup already answers exactly.
    meta_category = interview_director.meta_question_intent(transcript)
    if meta_category:
        spoken = _answer_meta_question(db, meta_category, interview, round_obj, qa)
        return {"score": 0.0, "feedback": spoken, "next_action": "repeat_question", "next_question": {
            "question_id": qa.question_id, "question_text": spoken, "display_question": qa.question_text, "difficulty": qa.difficulty,
            "round_name": round_obj.round_name, "round_index": round_obj.round_index, "tts_audio_url": _tts_url_for(spoken)}}

    conversation = ai_service.classify_conversation(qa.question_text, transcript)
    if not conversation.get("should_evaluate", True):
        intent = conversation.get("intent", "clarification")
        natural = conversation.get("natural_reply") or "Of course. I will clarify that before we continue."
        if "repeat" in intent:
            spoken = f"Certainly. {qa.question_text}"
        elif any(k in intent for k in ("clarif", "question", "explain", "understand")):
            spoken = f"{natural} In simple terms, {qa.question_text}"
        elif "pause" in intent:
            spoken = f"Take a moment. When you are ready, {qa.question_text}"
        else:
            spoken = f"{natural} When you are ready, please answer: {qa.question_text}"
        # Not a real score -- this turn was never scored at all -- but the
        # response schema's score field is a required float, not Optional,
        # so None here used to raise a validation error (a 500 for the
        # candidate) every time this branch fired without Gemini configured.
        # 0.0 matches the equivalent branch below for the same "conversational,
        # not scored" case.
        return {"score": 0.0, "feedback": natural, "next_action":"repeat_question", "next_question": {
            "question_id":qa.question_id,"question_text":spoken,"display_question":qa.question_text,"difficulty":qa.difficulty,
            "round_name":round_obj.round_name,"round_index":round_obj.round_index,"tts_audio_url":_tts_url_for(spoken)}}

    result = ai_service.evaluate_turn(qa.question_text, transcript, round_obj.round_name, qa.is_followup)
    intent = result["intent"]

    # Conversational requests are handled without scoring or consuming the question.
    if intent in {"repeat", "clarification", "conversation"}:
        if intent == "repeat":
            reply = f"Certainly. I will repeat the question. {qa.question_text}"
        elif intent == "clarification":
            reply = f"{result['reply']} In simple terms: {qa.question_text}"
        else:
            reply = f"{result['reply']} When you are ready, please answer this question: {qa.question_text}"
        return {
            "score": 0.0,
            "feedback": result["feedback"],
            "next_action": "repeat_question",
            "next_question": {
                "question_id": qa.question_id,
                "question_text": reply,
                "display_question": qa.question_text,
                "difficulty": qa.difficulty,
                "round_name": round_obj.round_name,
                "round_index": round_obj.round_index,
                "tts_audio_url": _tts_url_for(reply),
            },
        }

    qa.transcript = transcript
    qa.score = result["score"]
    evaluation_details = dict(result.get("evaluation_details") or {})
    if nervousness_score is not None:
        # Purely observational -- never affects scoring -- surfaced later as
        # a recruiter-facing conversational-engagement signal (see
        # reports.py). A client-computed acoustic/pacing estimate, not a
        # clinical claim about the candidate's emotional state.
        evaluation_details["nervousness_score"] = round(max(0.0, min(1.0, nervousness_score)), 3)
    qa.evaluation_details = evaluation_details
    qa.feedback = result["feedback"]
    qa.answered_at = datetime.utcnow()
    hist = (
        db.query(models.QuestionHistory)
        .filter(models.QuestionHistory.user_id == interview.user_id, models.QuestionHistory.question_id == qa.question_id)
        .order_by(models.QuestionHistory.asked_at.desc())
        .first()
    )
    if hist:
        hist.answer_score = result["score"]
    db.commit()

    # Partial answers and "I don't know" receive one easier follow-up. Follow-ups never chain.
    needs_easy_followup = not qa.is_followup and (result["correctness"] in {"partial", "incorrect"} or intent == "dont_know")
    if needs_easy_followup:
        reason = "dont_know" if intent == "dont_know" else "partial"
        followup_text = ai_service.generate_followup(qa.question_text, transcript, reason=reason)
        followup_qa = models.QuestionAnswer(
            round_id=round_obj.id,
            question_id=f"{qa.question_id}_fu",
            question_text=followup_text,
            difficulty="easy",
            is_followup=True,
            parent_question_id=qa.question_id,
        )
        db.add(followup_qa)
        db.commit()
        spoken = f"{result['reply']} {followup_text}".strip()
        return {
            "score": result["score"],
            "feedback": result["feedback"],
            "next_action": "followup",
            "next_question": {
                "question_id": followup_qa.question_id,
                "question_text": spoken,
                "display_question": followup_text,
                "difficulty": "easy",
                "round_name": round_obj.round_name,
                "round_index": round_obj.round_index,
                "tts_audio_url": _tts_url_for(spoken),
            },
        }

    # If the easier follow-up is also unknown/incorrect, teach the core concept before continuing.
    coaching = ""
    if qa.is_followup and (intent == "dont_know" or result["correctness"] == "incorrect"):
        parent = (
            db.query(models.QuestionAnswer)
            .filter(models.QuestionAnswer.round_id == round_obj.id, models.QuestionAnswer.question_id == qa.parent_question_id)
            .first()
        )
        coaching = ai_service.coaching_summary(parent.question_text if parent else qa.question_text)

    primary_answered = (
        db.query(models.QuestionAnswer)
        .filter(models.QuestionAnswer.round_id == round_obj.id, models.QuestionAnswer.is_followup.is_(False), models.QuestionAnswer.answered_at.isnot(None))
        .count()
    )

    if primary_answered < QUESTIONS_PER_ROUND:
        next_q = question_bank.get_next_question(db, interview.user_id, round_obj.round_name, "easy")
        next_qa = models.QuestionAnswer(round_id=round_obj.id, question_id=next_q["id"], question_text=next_q["text"], difficulty=next_q["difficulty"])
        db.add(next_qa)
        _record_history(db, interview.user_id, next_q, round_obj.round_name)
        db.commit()
        prefix = coaching or result["reply"]
        spoken = f"{prefix} Let us continue with the next question. {next_q['text']}".strip()
        return {
            "score": result["score"], "feedback": result["feedback"], "next_action": "next_question",
            "next_question": {"question_id": next_qa.question_id, "question_text": spoken, "display_question": next_q["text"], "difficulty": next_qa.difficulty, "round_name": round_obj.round_name, "round_index": round_obj.round_index, "tts_audio_url": _tts_url_for(spoken)},
        }

    round_result = _finalize_round(db, interview, round_obj)
    score = round_result["technical_score"]

    if round_obj.round_index == 0 and not round_result["advanced_to_next"]:
        interview.status = models.InterviewStatus.TERMINATED_LOW_SCORE
        interview.completed_at = datetime.utcnow()
        interview.technical_score = score
        interview.communication_score = round_result["communication_score"]
        interview.confidence_score = round_result["confidence_score"]
        interview.overall_score = score
        interview.decision = "Assessment Ended - HR Review"
        interview.strengths = ["Completed the qualifying round."]
        interview.weaknesses = ["The Round 1 technical score was below the required 50%."]
        interview.recommendations = ["Revise basic ML definitions and practise one simple example for each concept."]
        db.commit()
        try:
            from app.services.email_service import send_result_emails
            candidate = db.query(models.User).filter(models.User.id == interview.user_id).first()
            if candidate:
                send_result_emails(db, interview, candidate)
        except Exception:
            import logging
            logging.getLogger("mock_interview_system.email").exception("Low-score result email workflow failed")
        message = f"Round 1 is complete. Your score is {score:.1f} out of 10, which is below the required 5 out of 10. You are not qualified for the next round. Please revise the fundamentals and try again."
        return {"score": result["score"], "feedback": result["feedback"], "next_action": "round_failed", "round_result": round_result, "interview_status": interview.status.value, "termination_message": message, "tts_audio_url": _tts_url_for(message)}

    next_round_index = round_obj.round_index + 1
    if next_round_index >= len(ROUNDS):
        _finalize_interview(db, interview)
        message = f"The final round is complete. Your round score is {score:.1f} out of 10. Thank you for completing the assessment. Your results will support recruiter review; only authorized HR personnel make the final hiring decision."
        return {"score": result["score"], "feedback": result["feedback"], "next_action": "interview_complete", "round_result": round_result, "interview_status": interview.status.value, "termination_message": message, "tts_audio_url": _tts_url_for(message)}

    interview.current_round_index = next_round_index
    next_round_name = ROUNDS[next_round_index]
    new_round = models.InterviewRound(interview_id=interview.id, round_name=next_round_name, round_index=next_round_index)
    db.add(new_round)
    db.flush()
    next_q = question_bank.get_next_question(db, interview.user_id, next_round_name, "easy")
    # The next round's first question is created now (so question selection/
    # history-tracking happens exactly once), but it is *not* asked yet --
    # `pending_round_checkpoint` holds it back until the candidate has had a
    # chance to ask about the round that just ended. See
    # _handle_round_checkpoint_reply for what happens to whatever the
    # candidate says next.
    next_qa = models.QuestionAnswer(round_id=new_round.id, question_id=next_q["id"], question_text=next_q["text"], difficulty=next_q["difficulty"], evaluation_details={"pending_round_checkpoint": True})
    db.add(next_qa)
    _record_history(db, interview.user_id, next_q, next_round_name)
    db.commit()
    label = settings.ROUND_LABELS.get(next_round_name, next_round_name.replace("_", " ").title())
    # Plain announcement, not a "do you have any doubts" prompt -- by
    # request, this no longer invites a Q&A about the round that just
    # ended. Say yes/ready to continue right away, or say nothing and it
    # continues on its own shortly; either way there's no interrogation.
    checkpoint = f"Round {round_obj.round_index + 1} is complete. Your score is {score:.1f} out of 10. You have qualified for the next round. Let's move on to {label}. Say yes whenever you are ready, or I will continue in a few seconds."
    return {
        "score": result["score"], "feedback": result["feedback"], "next_action": "round_complete", "round_result": round_result,
        "transition_message": checkpoint,
        "next_question": {"question_id": next_qa.question_id, "question_text": checkpoint, "display_question": "Let's move on to the next round when you're ready.", "difficulty": next_qa.difficulty, "round_name": next_round_name, "round_index": next_round_index, "tts_audio_url": _tts_url_for(checkpoint), "is_checkpoint": True},
    }


def handle_no_response(db: Session, interview: models.Interview, stage: int) -> dict:
    """Stage 1/2 -> gentle nudge messages. Stage 3 -> terminate interview."""
    if stage == 1:
        text = "I am waiting for your response. Please begin when you are ready."
    elif stage == 2:
        text = "I still have not received your response. Please answer to continue the interview."
    else:
        text = "No response was received. The interview has been ended. Thank you for your time."
        interview.status = models.InterviewStatus.TERMINATED_NO_RESPONSE
        interview.completed_at = datetime.utcnow()
        db.commit()

    return {"message": text, "tts_audio_url": _tts_url_for(text), "terminated": stage >= 3}


def handle_proctoring_event(db: Session, interview: models.Interview, event_type: str) -> dict:
    from app.services import integrity_service
    severity = {"multiple_faces": 18, "camera_covered": 14, "no_face": 8, "looking_away": 5, "camera_disconnected": 2, "phone_detected": 18}.get(event_type, 5)
    result = integrity_service.add_event(db, interview, event_type, severity, 0.75, {})
    interview.proctoring_warnings = (interview.proctoring_warnings or 0) + 1
    db.commit()
    message = "An interview-integrity event was recorded. Please remain visible and focused."
    if result["action"] == "verification_challenge":
        message = "Several integrity signals need verification. Please follow the live verification instruction shown on screen."
    return {"warning_count": interview.proctoring_warnings, "terminated": False, "message": message}



def finalize_ended_interview(db: Session, interview: models.Interview, final_status: "models.InterviewStatus | None" = None) -> dict:
    """Make sure an interview that ENDED (integrity stop, candidate left, time ran out)
    always gets scores, a PDF report and the result emails -- exactly once.

    Safe to call repeatedly: finished interviews are not re-scored, and the email
    service itself skips recipients that were already emailed.
    """
    import logging
    log = logging.getLogger("mock_interview_system.email")
    try:
        if interview.status == models.InterviewStatus.IN_PROGRESS or interview.overall_score is None:
            _finalize_interview(db, interview, terminated_early=True, final_status=final_status or interview.status)
            if interview.status == models.InterviewStatus.IN_PROGRESS:
                interview.status = final_status or models.InterviewStatus.COMPLETED
                db.commit()
            return {"finalized": True}
        if not interview.candidate_result_email_sent_at or not interview.recruiter_result_email_sent_at:
            candidate = db.query(models.User).filter(models.User.id == interview.user_id).first()
            if candidate:
                from app.services.email_service import send_result_emails
                send_result_emails(db, interview, candidate)
        return {"finalized": False}
    except Exception:
        log.exception("finalize_ended_interview failed for %s", interview.id)
        try:
            db.rollback()
        except Exception:
            pass
        return {"finalized": False, "error": True}
