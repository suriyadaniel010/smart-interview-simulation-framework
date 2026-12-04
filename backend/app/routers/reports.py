from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app import models, schemas
from app.security import get_current_user
from app.services import report_service
from app.config import settings

router = APIRouter(prefix="/api/reports", tags=["reports"])

DIMENSIONS = ("technical", "communication", "confidence", "reasoning", "examples", "problem_solving")


def _aggregate_details(interview: models.Interview) -> tuple[dict[str, float], dict[str, str]]:
    score_rows: list[dict] = []
    explanation_rows: dict[str, list[str]] = {key: [] for key in DIMENSIONS}
    for round_obj in interview.rounds:
        for qa in round_obj.qa_pairs:
            details = qa.evaluation_details or {}
            scores = details.get("scores") or {}
            explanations = details.get("explanations") or {}
            if scores:
                score_rows.append(scores)
            for key in DIMENSIONS:
                text = explanations.get(key)
                if text and text not in explanation_rows[key]:
                    explanation_rows[key].append(str(text))

    defaults = {
        "technical": interview.technical_score or 0.0,
        "communication": interview.communication_score or 0.0,
        "confidence": interview.confidence_score or 0.0,
        "reasoning": interview.overall_score or 0.0,
        "examples": interview.overall_score or 0.0,
        "problem_solving": interview.overall_score or 0.0,
    }
    detailed = {}
    explanations = {}
    for key in DIMENSIONS:
        values = [float(row[key]) for row in score_rows if row.get(key) is not None]
        detailed[key] = round(sum(values) / len(values), 1) if values else round(defaults[key], 1)
        explanations[key] = explanation_rows[key][0] if explanation_rows[key] else {
            "technical": "Measures factual correctness and coverage of the expected concepts.",
            "communication": "Measures clarity, structure, and ease of understanding.",
            "confidence": "Estimates continuity and completeness of delivery; it is not a biometric diagnosis.",
            "reasoning": "Measures explanation of why, how, and cause-and-effect relationships.",
            "examples": "Measures the relevance and quality of practical examples.",
            "problem_solving": "Measures the ability to turn concepts into a workable approach.",
        }[key]
    return detailed, explanations


def _progress(db: Session, interview: models.Interview) -> dict | None:
    previous = (
        db.query(models.Interview)
        .filter(
            models.Interview.user_id == interview.user_id,
            models.Interview.id != interview.id,
            models.Interview.status == models.InterviewStatus.COMPLETED,
            models.Interview.overall_score.isnot(None),
            models.Interview.started_at < interview.started_at,
        )
        .order_by(models.Interview.started_at.desc())
        .first()
    )
    if not previous or interview.overall_score is None:
        return None
    previous_score = round(float(previous.overall_score) * 10, 1)
    current_score = round(float(interview.overall_score) * 10, 1)
    delta = round(current_score - previous_score, 1)
    return {
        "previous_interview_id": previous.id,
        "previous_score_percent": previous_score,
        "current_score_percent": current_score,
        "improvement_percent": delta,
        "direction": "improved" if delta > 0 else "declined" if delta < 0 else "unchanged",
    }


def _conversational_engagement(interview: models.Interview) -> dict | None:
    """Aggregate the purely observational nervousness_score captured live
    during each answer (see adaptive_engine.submit_answer / _answer_meta_question
    and conversationalCues.estimateNervousness on the frontend) into a
    recruiter-facing summary.

    This is a coarse, explainable acoustic/pacing signal -- frame-to-frame
    energy jitter, filler-word rate, and speaking-pace deviation -- never a
    clinical or biometric claim about the candidate, and it never affected
    the technical score. It's presented here purely as extra delivery
    context alongside the score, not a substitute for it. Returns None when
    no interview had a browser new enough / mic access clean enough to
    produce even one sample, so the report simply omits the section rather
    than showing a misleading all-zero summary.
    """
    samples: list[tuple[str, float]] = []
    for round_obj in interview.rounds:
        for qa in round_obj.qa_pairs:
            details = qa.evaluation_details or {}
            score = details.get("nervousness_score")
            if score is not None:
                samples.append((qa.question_text, float(score)))
    if not samples:
        return None

    values = [s for _, s in samples]
    average = sum(values) / len(values)
    steadiest_q, steadiest_v = min(samples, key=lambda s: s[1])
    least_steady_q, least_steady_v = max(samples, key=lambda s: s[1])
    if average < 0.35:
        summary = "The candidate sounded calm and steady across most answers."
    elif average < 0.6:
        summary = "The candidate showed some moments of nervousness, but largely settled into a steady delivery."
    else:
        summary = "The candidate sounded noticeably nervous through much of the interview."

    return {
        "average_nervousness": round(average, 2),
        "sample_size": len(samples),
        "steadiest_moment": {"question": steadiest_q, "nervousness": round(steadiest_v, 2)},
        "least_steady_moment": {"question": least_steady_q, "nervousness": round(least_steady_v, 2)},
        "summary": summary,
        "disclaimer": "Estimated from voice pacing and steadiness while answering; not a clinical or biometric measurement, and it never affects scoring.",
    }


@router.get("/{interview_id}", response_model=schemas.InterviewReportOut)
def get_report(interview_id: str, db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    interview = db.query(models.Interview).filter(models.Interview.id == interview_id).first()
    is_admin = current_user.email.lower() in settings.admin_email_list
    if not interview or (interview.user_id != current_user.id and not is_admin):
        raise HTTPException(status_code=404, detail="Report not found")

    rounds_out = []
    for r in sorted(interview.rounds, key=lambda x: x.round_index):
        rounds_out.append({
            "round_name": r.round_name,
            "round_label": settings.ROUND_LABELS.get(r.round_name, r.round_name.replace("_", " ").title()),
            "technical_score": r.technical_score,
            "communication_score": r.communication_score,
            "confidence_score": r.confidence_score,
            "advanced_to_next": r.advanced_to_next,
            "questions": [
                {
                    "question": qa.question_text,
                    "transcript": qa.transcript,
                    "score": qa.score,
                    "feedback": qa.feedback,
                    "is_followup": qa.is_followup,
                    "evaluation_details": qa.evaluation_details or {},
                }
                for qa in sorted(r.qa_pairs, key=lambda x: x.asked_at)
            ],
        })

    detailed_scores, score_explanations = _aggregate_details(interview)
    return schemas.InterviewReportOut(
        id=interview.id,
        role=interview.role,
        status=interview.status.value,
        technical_score=interview.technical_score,
        communication_score=interview.communication_score,
        confidence_score=interview.confidence_score,
        overall_score=interview.overall_score,
        strengths=interview.strengths,
        weaknesses=interview.weaknesses,
        recommendations=interview.recommendations,
        decision=interview.decision,
        integrity_score=interview.integrity_score,
        integrity_risk=interview.integrity_risk,
        detailed_scores=detailed_scores,
        score_explanations=score_explanations,
        progress=_progress(db, interview),
        round_labels=settings.ROUND_LABELS,
        rounds=rounds_out,
        conversational_engagement=_conversational_engagement(interview),
    )


@router.get("/{interview_id}/pdf")
def download_report_pdf(interview_id: str, db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    interview = db.query(models.Interview).filter(models.Interview.id == interview_id).first()
    is_admin = current_user.email.lower() in settings.admin_email_list
    if not interview or (interview.user_id != current_user.id and not is_admin):
        raise HTTPException(status_code=404, detail="Report not found")

    report_user = interview.user if interview.user is not None else current_user
    filepath = report_service.generate_pdf_report(interview, report_user)
    interview.report_pdf_path = filepath
    db.commit()

    return FileResponse(filepath, media_type="application/pdf", filename=f"interview_report_{interview.id}.pdf")
