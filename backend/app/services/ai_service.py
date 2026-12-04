"""Gemini-powered conversational evaluation for an entry-level ML interview.

When GEMINI_API_KEY is missing or Gemini is temporarily unavailable, the
service falls back to deterministic local evaluation so the interview never
crashes or exits immediately during a student demo.
"""
import json
import logging
import re
from typing import Any, Optional

from app.config import settings
from app.services import interview_director

try:
    from google import genai
    from google.genai import types
except ImportError:  # Allows the app to start before dependencies are installed.
    genai = None
    types = None

logger = logging.getLogger("mock_interview_system.ai_service")



DIMENSION_KEYS = ("technical", "communication", "confidence", "reasoning", "examples", "problem_solving")


def _dimension_payload(base_score: float, transcript: str, correctness: str) -> dict:
    """Create deterministic, explainable dimension scores for offline mode."""
    words = len(transcript.split())
    has_example = any(token in transcript.lower() for token in ("for example", "example", "such as", "in my project", "real world", "real-world"))
    communication = min(10.0, max(1.0, 4.0 + min(words, 48) / 8.0))
    confidence = min(10.0, max(1.0, base_score + (0.4 if words >= 12 else -0.5)))
    reasoning = min(10.0, max(1.0, base_score + (0.3 if any(x in transcript.lower() for x in ("because", "therefore", "so that", "depends")) else -0.4)))
    examples = min(10.0, max(1.0, base_score + (1.0 if has_example else -1.5)))
    problem_solving = min(10.0, max(1.0, (reasoning + examples + base_score) / 3.0))
    scores = {
        "technical": round(base_score, 1),
        "communication": round(communication, 1),
        "confidence": round(confidence, 1),
        "reasoning": round(reasoning, 1),
        "examples": round(examples, 1),
        "problem_solving": round(problem_solving, 1),
    }
    explanations = {
        "technical": "Based on factual correctness and coverage of the expected concept.",
        "communication": "Based on clarity, structure, and whether the response was understandable.",
        "confidence": "Estimated from response continuity and completeness; it is not a biometric diagnosis.",
        "reasoning": "Based on whether the candidate explained why, how, or cause-and-effect relationships.",
        "examples": "Based on the presence and relevance of a practical or real-world example.",
        "problem_solving": "Based on the ability to connect the concept to a usable approach or decision.",
    }
    return {"scores": scores, "explanations": explanations, "correctness": correctness}


def _normalize_dimensions(data: dict, fallback_score: float, transcript: str, correctness: str) -> dict:
    fallback = _dimension_payload(fallback_score, transcript, correctness)
    raw_scores = data.get("dimension_scores") or data.get("scores") or {}
    raw_explanations = data.get("score_explanations") or data.get("explanations") or {}
    scores = {}
    explanations = {}
    for key in DIMENSION_KEYS:
        try:
            scores[key] = round(max(0.0, min(10.0, float(raw_scores.get(key, fallback["scores"][key])))), 1)
        except (TypeError, ValueError):
            scores[key] = fallback["scores"][key]
        explanations[key] = str(raw_explanations.get(key) or fallback["explanations"][key]).strip()[:240]
    return {"scores": scores, "explanations": explanations, "correctness": correctness}

_client: Optional[Any] = (
    genai.Client(api_key=settings.GEMINI_API_KEY)
    if genai is not None and settings.GEMINI_API_KEY
    else None
)

ACK_PARTIAL = [
    "You have identified part of the idea.",
    "Your answer is moving in the right direction.",
    "You mentioned one relevant point.",
    "There is a useful idea in your response.",
    "You have the basic direction.",
]
ACK_CORRECT = [
    "That is a clear and relevant explanation.",
    "Your response covers the main concept accurately.",
    "You explained the essential point in a structured way.",
    "That answer is technically sound and appropriately concise.",
    "You connected the concept to the question effectively.",
]
DONT_KNOW = [
    "That is alright. Let us approach it with a simpler question.",
    "No problem. I will make the follow-up easier.",
    "That is okay. We can break the concept into a simpler part.",
]


def _clean_json(raw: str) -> dict:
    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def _gemini_text(system_prompt: str, user_prompt: str, *, json_mode: bool = False, max_tokens: int = 300) -> str:
    """Call Gemini and return response text.

    Raises an exception on API errors; callers deliberately catch it and use
    the local fallback so a quota/network issue cannot terminate an interview.
    """
    if _client is None or types is None:
        raise RuntimeError("Gemini is not configured")

    config_kwargs: dict[str, Any] = {
        "system_instruction": system_prompt,
        "max_output_tokens": max_tokens,
        "temperature": 0.25,
    }
    if json_mode:
        config_kwargs["response_mime_type"] = "application/json"

    last_error: Exception | None = None
    for model_name in (settings.GEMINI_MODEL, settings.GEMINI_FALLBACK_MODEL):
        try:
            response = _client.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            text = getattr(response, "text", None)
            if text:
                return text.strip()
        except Exception as exc:
            logger.warning("Gemini model %s failed, trying next fallback: %s", model_name, exc)
            last_error = exc
    # Every caller of _gemini_text catches this and drops to a deterministic
    # local heuristic (see the bare `except Exception` blocks below) so a
    # quota/network/API-key problem never breaks an interview -- but that
    # silent degradation used to be invisible server-side. This is the single
    # choke point all of those callers route through, so logging it once
    # here covers evaluate_turn, generate_followup, summary generation, and
    # conversation classification without duplicating the log call four times.
    logger.warning("Both Gemini models were unavailable; falling back to local heuristic evaluation. Last error: %s", last_error)
    raise RuntimeError(f"Gemini models were unavailable: {last_error}")


def _intent_fallback(text: str) -> str:
    """Keyword-based intent guess, used whenever Gemini is unconfigured OR
    fails (bad/expired API key, quota, network hiccup -- evaluate_turn and
    classify_conversation both fall back here on ANY exception, silently).

    This used to only match a handful of exact phrases ("repeat the
    question", "say it again", ...). A real candidate saying almost anything
    else asking for a repeat -- "can you repeat that", "come again", "sorry,
    what was the question", "pardon", "one more time" -- fell through to the
    "answer" branch below and got scored as a genuine (short, off-topic)
    answer by _heuristic, which can score low enough to fail the round and
    end the interview outright. That is a repeat REQUEST being mistaken for
    a wrong ANSWER, and it only shows up once Gemini stops answering for
    that turn -- e.g. an invalid API key -- which made it look random.
    Matching on the word "repeat" (and its common synonyms) alone, rather
    than requiring one exact fixed sentence, makes this robust to however
    the candidate actually phrases the request.
    """
    low = re.sub(r"[^a-z0-9' ]", " ", text.lower()).strip()
    words = low.split()
    repeat_markers = (
        "repeat", "again", "once more", "one more time", "come again",
        "pardon", "say that", "say it", "what was the question",
        "didn't hear", "did not hear", "didn't catch", "did not catch",
        "couldn't hear", "could not hear", "missed that", "missed what",
    )
    if any(p in low for p in repeat_markers):
        return "repeat"
    if low in {"i don't know", "i dont know", "don't know", "dont know", "no idea", "not sure", "i forgot"} or (len(words) <= 2 and "know" in low):
        return "dont_know"
    if any(p in low for p in ["what do you mean", "can you explain the question", "can you clarify", "i didn't understand", "i dont understand", "not clear", "unclear", "confused"]):
        return "clarification"
    return "answer"


def _hint_for(question: str) -> str:
    q = question.lower()
    if "accuracy" in q:
        return "Accuracy is the proportion of correct predictions, but it can be misleading for imbalanced classes."
    if "classification" in q and "regression" in q:
        return "Classification predicts categories, whereas regression predicts continuous numerical values."
    if "supervised" in q:
        return "Supervised learning learns from labelled input-output examples."
    if "feature" in q:
        return "A feature is an input variable used by the model to make a prediction."
    if "training" in q and "test" in q:
        return "Training data teaches the model; test data checks performance on unseen examples."
    if "overfitting" in q:
        return "Overfitting means learning the training data too closely and performing poorly on new data."
    if "missing" in q:
        return "First inspect why values are missing, then remove or impute them using an appropriate method."
    if "precision" in q or "recall" in q:
        return "Precision measures how many predicted positives were correct; recall measures how many actual positives were found."
    if "project" in q:
        return "Mention the problem, your role, tools, one challenge, and the result."
    return "Start with a short definition, state the purpose, and add one simple example."


def _heuristic(question: str, transcript: str, is_followup: bool) -> dict:
    intent = _intent_fallback(transcript)
    if intent == "repeat":
        return {"intent": intent, "score": None, "correctness": "not_evaluated", "feedback": "Certainly. I will repeat the question.", "reply": "Certainly. I will repeat the question."}
    if intent == "clarification" or interview_director.likely_non_answer(transcript):
        return {"intent": "clarification", "score": None, "correctness": "not_evaluated", "feedback": "Of course. I will rephrase the question more simply.", "reply": "Of course. I will rephrase the question more simply."}
    if intent == "dont_know":
        reply = "That is okay. I will give you a small hint and let you try once more."
        return {"intent": intent, "score": 1.0, "correctness": "incorrect", "feedback": reply, "reply": reply, "evaluation_details": _dimension_payload(1.0, transcript, "incorrect")}
    words=len(transcript.split())
    coverage=interview_director.concept_coverage(question, transcript)
    expected=coverage['expected_concepts']; detected=coverage['detected_concepts']; missing=coverage['missing_concepts']
    if expected:
        ratio=len(detected)/max(1,min(2,len(expected)))
        if not detected: base,correctness=2.5,'incorrect'
        elif ratio<0.67: base,correctness=5.0,'partial'
        else: base,correctness=min(9.2,7.4+min(words,45)/30), 'correct'
    else:
        # No dedicated rubric for this question. A long response is not
        # automatically a good one -- check it actually engages with what was
        # asked before rewarding it for length, so rambling/off-topic answers
        # do not get scored as "correct" just for being wordy.
        overlap=interview_director.topical_overlap(question, transcript)
        if words>=8 and overlap==0:
            base,correctness=3.0,'incorrect'
        elif words<8:
            base,correctness=4.0,'partial'
        elif words<18:
            base,correctness=(6.0,'partial') if overlap>0 else (4.5,'partial')
        else:
            base,correctness=(7.6,'correct') if overlap>=0.15 else (5.0,'partial')
    reaction=interview_director.professional_reaction(correctness,missing)
    details=_dimension_payload(base, transcript, correctness)
    details.update(coverage)
    details['evidence_note']='Score is based on the candidate transcript and expected concepts; clarification requests are not scored.'
    return {"intent":"answer","score":round(base,1),"correctness":correctness,"feedback":reaction,"reply":reaction,"evaluation_details":details}


def preview_heuristic(question_text: str, partial_transcript: str) -> dict:
    """Cheap, instant, unauthoritative scoring of a still-growing transcript.

    This is deliberately always the local heuristic, never Gemini: it exists
    to be called every couple of seconds *while the candidate is still
    speaking* (see /api/interview/preview-answer), so it must never cost an
    LLM round-trip or a database write. It's what lets the interview react
    while an answer is in progress instead of only after it ends -- the
    authoritative score at submit-answer time is unaffected and still runs
    the full evaluate_turn path (Gemini when configured, this heuristic as
    its own fallback otherwise).
    """
    if not partial_transcript.strip():
        return {"score": None, "correctness": "not_evaluated", "topical_overlap": 0.0, "words": 0}
    result = _heuristic(question_text, partial_transcript, is_followup=False)
    details = result.get("evaluation_details") or {}
    overlap = details.get("topical_overlap")
    if overlap is None:
        overlap = interview_director.topical_overlap(question_text, partial_transcript)
    return {
        "score": result.get("score"),
        "correctness": result.get("correctness"),
        "topical_overlap": round(float(overlap), 3),
        "missing_concepts": (details.get("missing_concepts") or [])[:2],
        "words": len(partial_transcript.split()),
    }


def evaluate_turn(question_text: str, transcript: str, round_name: str, is_followup: bool = False) -> dict:
    """Understand the candidate's intent and evaluate only genuine answers."""
    if not transcript.strip():
        return {"intent": "dont_know", "score": 0.0, "correctness": "incorrect", "feedback": "No answer was detected.", "reply": "No answer was detected.", "evaluation_details": _dimension_payload(0.0, transcript, "incorrect")}
    if _client is None:
        return _heuristic(question_text, transcript, is_followup)

    system = (
        "You are a warm, realistic interviewer conducting an entry-level Machine Learning interview for engineering students. "
        "First determine whether the candidate is answering, asking to repeat, asking for clarification, saying they do not know, or making an unrelated conversational remark. "
        "Evaluate only a genuine answer. Accept simple student-level wording and judge factual meaning rather than length. "
        "For a partially correct answer, acknowledge the valid point and briefly explain what is missing. For an incorrect answer, gently explain the central concept. "
        "Return only valid JSON with keys: intent, correctness, feedback, reply, correct_points, missing_points, incorrect_claims, evaluator_confidence, dimension_scores, score_explanations. "
        "intent must be answer, repeat, clarification, dont_know, or conversation. correctness must be correct, partial, incorrect, or not_evaluated. "
        "Do NOT invent a final numeric overall score; the application computes it deterministically from evidence. "
        "correct_points, missing_points, and incorrect_claims must be short arrays grounded only in the candidate answer and expected concepts. "
        "evaluator_confidence must be 0-1. dimension_scores must contain communication, confidence, reasoning, examples, and problem_solving, each 0-10; technical may be supplied but will be overridden by the rubric engine. "
        "Feedback must be specific: say what was correct, what was missing/incorrect, and what a stronger answer should include. Never praise a weak answer as fully correct. Keep reply under 70 words."
    )
    rubric = interview_director.rubric_for(question_text)
    user = f"Round: {round_name}\nFollow-up: {is_followup}\nCurrent question: {question_text}\nExpected concepts (accept equivalent wording): {rubric}\nCandidate said: {transcript}"
    try:
        data = _clean_json(_gemini_text(system, user, json_mode=True, max_tokens=300))
        intent = data.get("intent", "answer")
        if intent not in {"answer", "repeat", "clarification", "dont_know", "conversation"}:
            intent = "answer"
        correctness = data.get("correctness", "partial")
        if correctness not in {"correct", "partial", "incorrect", "not_evaluated"}:
            correctness = "partial"
        if intent in {"repeat", "clarification", "conversation"}:
            score = None
            correctness = "not_evaluated"
        else:
            correct_points = [str(x).strip() for x in (data.get("correct_points") or []) if str(x).strip()][:8]
            missing_points = [str(x).strip() for x in (data.get("missing_points") or []) if str(x).strip()][:8]
            incorrect_claims = [str(x).strip() for x in (data.get("incorrect_claims") or []) if str(x).strip()][:6]
            # Deterministic anchored score: the LLM extracts evidence, application code assigns the mark.
            if correctness == "correct":
                score = 8.0 + min(1.5, 0.3 * max(0, len(correct_points) - 2)) - min(1.0, 0.25 * len(missing_points))
            elif correctness == "partial":
                score = 5.0 + min(1.5, 0.35 * len(correct_points)) - min(1.0, 0.35 * len(incorrect_claims))
            elif correctness == "incorrect":
                score = 2.0 + min(1.5, 0.25 * len(correct_points)) - min(1.0, 0.4 * len(incorrect_claims))
            else:
                score = 1.0
            score = round(max(0.0, min(10.0, score)), 1)
        reply = str(data.get("reply") or data.get("feedback") or "Please continue.").strip()
        details = _normalize_dimensions(data, float(score or 0), transcript, correctness) if score is not None else None
        if details is not None:
            coverage = interview_director.concept_coverage(question_text, transcript)
            details.update(coverage)
            details["correct_points"] = [str(x).strip() for x in (data.get("correct_points") or []) if str(x).strip()][:8]
            details["missing_points"] = [str(x).strip() for x in (data.get("missing_points") or []) if str(x).strip()][:8]
            details["incorrect_claims"] = [str(x).strip() for x in (data.get("incorrect_claims") or []) if str(x).strip()][:6]
            try: details["evaluator_confidence"] = round(max(0.0, min(1.0, float(data.get("evaluator_confidence", .7)))), 3)
            except (TypeError, ValueError): details["evaluator_confidence"] = .7
            details["scores"]["technical"] = score
            details["correctness"] = correctness
            details["scoring_method"] = "evidence_extraction_plus_deterministic_anchored_rubric"
        return {
            "intent": intent,
            "score": score,
            "correctness": correctness,
            "feedback": str(data.get("feedback") or reply).strip(),
            "reply": reply,
            "evaluation_details": details,
        }
    except Exception:
        return _heuristic(question_text, transcript, is_followup)


def generate_followup(question_text: str, transcript: str, reason: str = "partial") -> str:
    if _client is None:
        return interview_director.fallback_followup(question_text)
    system = (
        "Ask exactly one very easy follow-up question for an engineering student. It must be simpler than the original, directly related, "
        "answerable in one short sentence, and preferably ask for a basic purpose or practical example. Return only the question, maximum 18 words."
    )
    user = f"Original question: {question_text}\nCandidate response: {transcript}\nReason: {reason}"
    try:
        raw = _gemini_text(system, user, max_tokens=80).strip().strip('"')
        return interview_director.validate_followup(raw, question_text)
    except Exception:
        return interview_director.fallback_followup(question_text)


def coaching_summary(question_text: str) -> str:
    return f"The main concept to remember is this: {_hint_for(question_text)} Please focus on this point when you revise the topic."


def generate_final_report_narrative(qa_summary: list[dict], round_results: list[dict]) -> dict:
    # Previously this always manufactured a "weakness" and always handed back
    # the exact same three generic "needs improvement" recommendations, even
    # for a candidate who answered every question correctly -- a perfect run
    # still got told to "review concepts marked partial or incorrect" when
    # nothing was. Real performance now actually changes what gets said:
    # strong-across-the-board gets acknowledgment and forward-looking
    # (not remedial) suggestions, not invented gaps.
    good=[q for q in qa_summary if float(q.get("score",0) or 0)>=7]
    weak=[q for q in qa_summary if float(q.get("score",0) or 0)<6]
    strong_overall = bool(qa_summary) and not weak
    if strong_overall:
        fallback = {
            "strengths": [f"Answered {len(good)} of {len(qa_summary)} question(s) at a strong technical level, with clear and accurate explanations."],
            "weaknesses": [],
            "recommendations": ["Keep practising explaining concepts concisely -- this is already a strength worth maintaining, not an area of concern."],
        }
    else:
        fallback = {
            "strengths": [f"Answered {len(good)} question(s) at a strong technical level." if good else "Completed the structured interview."],
            "weaknesses": [f"Revisit: {weak[0].get('question','the lowest-scoring concept')}" if weak else "Add more concrete examples to otherwise correct answers."],
            "recommendations": ["Use a definition, reason, and example structure for technical answers.", "Practise explaining one ML concept in 30–45 seconds.", "Review any concepts marked partial or incorrect in the question analysis."],
        }
    if _client is None:
        return fallback
    system = (
        "Return only valid JSON with strengths, weaknesses, and recommendations arrays. "
        "Base every item strictly on the actual answers and scores provided -- do not invent a weakness or a corrective "
        "recommendation the candidate did not actually show. If the candidate answered strongly across the board (few or "
        "no scores below 6/10), the weaknesses array may be empty or have just one minor, genuinely-observed point, and "
        "recommendations should be forward-looking (e.g. what to explore next) rather than remedial. Do not pad arrays "
        "to a fixed count -- up to three concise, specific, and constructive items in each array, fewer is fine, for an "
        "entry-level ML candidate."
    )
    try:
        data = _clean_json(
            _gemini_text(
                system,
                json.dumps({"answers": qa_summary, "rounds": round_results}),
                json_mode=True,
                max_tokens=500,
            )
        )
        for key in ("strengths", "weaknesses", "recommendations"):
            # A genuinely empty weaknesses/recommendations list for a strong
            # performance is a valid answer, not a failure to backfill -- only
            # fall back when the model didn't return a list at all (missing
            # key, wrong type, or a parsing failure below).
            if not isinstance(data.get(key), list):
                data[key] = fallback[key]
            data[key] = [str(item).strip() for item in data[key]][:3]
        if not data.get("strengths"):
            data["strengths"] = fallback["strengths"]
        return data
    except Exception:
        return fallback


def classify_conversation(question_text: str, transcript: str) -> dict:
    """Open-ended semantic intent understanding; never depends on a fixed phrase list when Gemini is available."""
    if not transcript.strip():
        return {"intent": "silence", "confidence": 1.0, "should_evaluate": False, "natural_reply": ""}
    if _client is None:
        intent = _intent_fallback(transcript)
        return {"intent": intent, "confidence": 0.55, "should_evaluate": intent in {"answer", "dont_know"}, "natural_reply": ""}
    system = (
        "You are the dialogue-understanding layer of a professional interview. Infer what the speaker is trying to achieve "
        "from meaning, conversation context and pragmatic intent. Do not use keyword matching. The candidate may greet, answer, "
        "ask a question, request clarification, interrupt, ask for a pause, report an audio problem, correct themselves, or speak off-topic. "
        "Return JSON with intent as a short descriptive snake_case label of your own choosing, confidence 0-1, should_evaluate boolean, "
        "and natural_reply under 30 words. Evaluate only when the utterance substantially attempts the current technical question."
    )
    user = f"Current interview question: {question_text}\nCandidate utterance: {transcript}"
    try:
        data = _clean_json(_gemini_text(system, user, json_mode=True, max_tokens=180))
        return {
            "intent": str(data.get("intent", "technical_answer")),
            "confidence": float(max(0, min(1, data.get("confidence", 0.7)))),
            "should_evaluate": bool(data.get("should_evaluate", True)),
            "natural_reply": str(data.get("natural_reply", "")).strip(),
        }
    except Exception:
        intent = _intent_fallback(transcript)
        return {"intent": intent, "confidence": 0.5, "should_evaluate": intent in {"answer", "dont_know"}, "natural_reply": ""}
