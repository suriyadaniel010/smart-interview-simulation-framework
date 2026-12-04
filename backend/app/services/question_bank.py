"""
Question bank service.

Loads app/data/questions.json once at startup and exposes helpers to:
  - fetch a question for a given round/difficulty that a user has never seen
  - fetch a contextual follow-up question
  - keep things randomized so repeat attempts feel different

The JSON bank ships with ~90+ curated questions across all four rounds.
To scale to hundreds more, simply extend the topic lists in
app/data/generate_questions.py and re-run it -- the engine below needs
no code changes to support a larger bank.
"""
import json
import os
import random
from typing import Optional, List, Set

from sqlalchemy.orm import Session

from app import models

_DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "questions.json")

with open(_DATA_PATH, "r") as f:
    _BANK = json.load(f)

QUESTIONS: List[dict] = _BANK["questions"]
GENERIC_FOLLOWUPS: List[dict] = _BANK["generic_followups"]


def _asked_question_ids(db: Session, user_id: str) -> Set[str]:
    rows = db.query(models.QuestionHistory.question_id).filter(
        models.QuestionHistory.user_id == user_id
    ).all()
    return {r[0] for r in rows}


def get_next_question(
    db: Session,
    user_id: str,
    round_name: str,
    difficulty: str = "easy",
) -> Optional[dict]:
    """
    Returns a question dict for the given round/difficulty that this user
    has not seen before. Falls back to any unseen question in the round,
    then finally allows repeats only if the entire bank for that round
    has been exhausted (extremely unlikely given bank size).
    """
    asked = _asked_question_ids(db, user_id)

    candidates = [
        q for q in QUESTIONS
        if q["round"] == round_name and q["difficulty"] == difficulty and q["id"] not in asked
    ]
    if not candidates:
        candidates = [
            q for q in QUESTIONS
            if q["round"] == round_name and q["id"] not in asked
        ]
    if not candidates:
        candidates = [q for q in QUESTIONS if q["round"] == round_name]

    if not candidates:
        return None

    return random.choice(candidates)


def get_followup_question(previous_question_text: str, weaker: bool) -> dict:
    """
    Returns a generic but contextual follow-up prompt. The actual
    contextualization (referencing the candidate's specific answer) is
    layered on top by the AI service, which wraps this text with GPT-generated
    context. This function guarantees we always have a safe fallback even
    if the AI call fails.
    """
    choice = random.choice(GENERIC_FOLLOWUPS)
    return {
        "id": choice["id"],
        "text": choice["text"],
        "difficulty": "easy" if weaker else "easy",
        "category": "followup",
    }


def get_round_question_count(round_name: str) -> int:
    return len([q for q in QUESTIONS if q["round"] == round_name])
