from fastapi import APIRouter

from app.config import settings
from app.services import question_bank

router = APIRouter(prefix="/api/meta", tags=["meta"])


@router.get("/rounds")
def get_rounds():
    return {
        "rounds": settings.ROUNDS,
        "questions_per_round": settings.QUESTIONS_PER_ROUND,
        "bank_size": {r: question_bank.get_round_question_count(r) for r in settings.ROUNDS},
    }


@router.get("/rules")
def get_rules():
    return {
        "rules": [
            "Keep your camera on for the entire duration of the interview.",
            "Stay visible within the camera frame at all times.",
            "Do not cover your camera during the interview.",
            "Only one candidate should be visible on camera.",
            "Make sure your microphone is working before you begin.",
            "Answer using your voice only -- there is no typing during the interview.",
            "The interview may be terminated after repeated proctoring violations.",
            "Take your time -- there's no need to rush your answers.",
        ]
    }
