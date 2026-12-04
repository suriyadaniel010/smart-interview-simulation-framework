from app.services import interview_director, ai_service


def test_malformed_followup_is_never_spoken():
    q = interview_director.validate_followup("Must be simpler than", "What is supervised learning?")
    assert q.endswith("?")
    assert "must be simpler" not in q.lower()
    assert len(q.split()) >= 5


def test_clarification_is_not_scored_offline(monkeypatch):
    monkeypatch.setattr(ai_service, "_client", None)
    r = ai_service.evaluate_turn("Which technical skill are you most confident in?", "Can you explain what type of skill you mean?", "ml_basics")
    assert r["intent"] in {"clarification", "repeat"}
    assert r["score"] is None


def test_partial_feedback_is_specific():
    text = interview_director.professional_reaction("partial", ["classification use case"])
    assert "partially correct" in text.lower()
    assert "classification use case" in text.lower()
