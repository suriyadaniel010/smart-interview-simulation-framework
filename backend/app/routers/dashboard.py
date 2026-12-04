from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app import models, schemas
from app.security import get_current_user

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/history", response_model=list[schemas.InterviewSummary])
def get_history(db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    interviews = (
        db.query(models.Interview)
        .filter(models.Interview.user_id == current_user.id)
        .order_by(models.Interview.started_at.desc())
        .all()
    )
    return interviews


@router.get("/stats")
def get_stats(db: Session = Depends(get_db), current_user: models.User = Depends(get_current_user)):
    interviews = (
        db.query(models.Interview)
        .filter(
            models.Interview.user_id == current_user.id,
            models.Interview.status == models.InterviewStatus.COMPLETED,
        )
        .order_by(models.Interview.completed_at.desc())
        .all()
    )
    if not interviews:
        return {"total_interviews": 0, "average_score": 0, "best_score": 0, "latest_decision": None, "previous_score": None, "current_score": None, "improvement": None}

    scores = [i.overall_score or 0 for i in interviews]
    current = round((interviews[0].overall_score or 0) * 10, 1)
    previous = round((interviews[1].overall_score or 0) * 10, 1) if len(interviews) > 1 else None
    return {
        "total_interviews": len(interviews),
        "average_score": round(sum(scores) / len(scores), 1),
        "best_score": max(scores),
        "latest_decision": interviews[0].decision,
        "previous_score": previous,
        "current_score": current,
        "improvement": round(current - previous, 1) if previous is not None else None,
    }
