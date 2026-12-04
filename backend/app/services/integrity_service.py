"""Multi-signal integrity risk aggregation.

Events are risk indicators, not proof of cheating. High-risk results trigger a
live re-verification challenge before termination is considered.
"""
import logging
import os

from sqlalchemy.orm import Session
from app import models
from app.config import settings

logger = logging.getLogger("mock_interview_system.integrity")

WEIGHTS = {
    "tab_hidden": 6,
    "window_blur": 3,
    "no_face": 8,
    "multiple_faces": 18,
    "looking_away": 5,
    "phone_detected": 16,
    "voice_continuity_mismatch": 24,
    # Slightly heavier than the FFT-based signal above: a real speaker-
    # embedding mismatch (integrity-engine ECAPA verifier) is stronger
    # evidence, though still soft/non-blocking on its own.
    "voice_continuity_audio_mismatch": 26,
    "camera_covered": 14,
    "camera_disconnected": 4,
    "voice_mismatch": 24,
    "multiple_speakers": 22,
    "playback_risk": 20,
    "possible_external_assistance": 14,
    "lip_audio_mismatch": 18,
    "verification_failed": 30,
    "verification_passed": -20,
}


# Camera-based signals can stay "on" for as long as something is in view, and a
# detector can misfire. Every event is still stored as evidence for the
# recruiter, but only the first few of each type add risk, so a lingering
# object or a false positive can never push the score down by itself and end
# the interview.
CAMERA_EVENT_RISK_CAP = {
    "phone_detected": 2,
    "multiple_faces": 2,
    "looking_away": 3,
    "no_face": 3,
    "camera_covered": 2,
}


def add_event(db: Session, interview: models.Interview, event_type: str, severity: float, confidence: float, details: dict) -> dict:
    base = WEIGHTS.get(event_type, severity)
    contribution = max(-30.0, min(35.0, base * max(0.1, confidence)))
    cap = CAMERA_EVENT_RISK_CAP.get(event_type)
    if cap is not None:
        earlier = (
            db.query(models.IntegrityEvent)
            .filter(models.IntegrityEvent.interview_id == interview.id, models.IntegrityEvent.event_type == event_type)
            .count()
        )
        if earlier >= cap:
            contribution = 0.0
    event = models.IntegrityEvent(
        interview_id=interview.id,
        event_type=event_type,
        severity=severity,
        confidence=confidence,
        details=details,
    )
    db.add(event)
    interview.integrity_risk = round(max(0.0, min(100.0, (interview.integrity_risk or 0.0) + contribution)), 1)
    interview.integrity_score = round(100.0 - interview.integrity_risk, 1)
    db.commit()
    risk = interview.integrity_risk
    action = "continue"
    if risk >= settings.INTEGRITY_TERMINATE_THRESHOLD:
        action = "review_or_terminate"
    elif risk >= settings.INTEGRITY_CHALLENGE_THRESHOLD:
        action = "verification_challenge"
    elif risk >= settings.INTEGRITY_WARNING_THRESHOLD:
        action = "warning"
    return {"integrity_score": interview.integrity_score, "integrity_risk": risk, "action": action}


# Event types that all represent the same underlying question -- "does the
# voice answering right now still belong to the enrolled candidate?" -- just
# from two different signals: the always-available FFT heuristic
# (voice_continuity_mismatch) and the stronger, additive real speaker-
# embedding check (voice_continuity_audio_mismatch) when a reference sample
# and the integrity engine are both available. Counting them separately (as
# this originally did) meant two FFT flags plus two real-audio flags -- four
# independent reasons to suspect a different speaker -- never added up to
# anything, because neither counter alone reached its own threshold. Fusing
# them into one running count gives a more honest picture of "how many times
# has *something* suggested this isn't the same voice" for both the
# early-notification and termination decisions below.
VOICE_MISMATCH_EVENT_TYPES = ("voice_continuity_mismatch", "voice_continuity_audio_mismatch")


def voice_mismatch_event_count(db: Session, interview: models.Interview) -> int:
    return (
        db.query(models.IntegrityEvent)
        .filter(
            models.IntegrityEvent.interview_id == interview.id,
            models.IntegrityEvent.event_type.in_(VOICE_MISMATCH_EVENT_TYPES),
        )
        .count()
    )


# --- Live voice challenge and lightweight anti-spoof screening ---
import base64
import hashlib
import hmac
import json
import random
import re
from datetime import datetime, timedelta, timezone

# Kept deliberately short and made of common, everyday words. The original
# set ("Seven blue lanterns glow beside the quiet river.", "Reliable models
# require careful testing and honest evidence.", ...) mixed longer sentences
# with jargon-heavy or less common vocabulary ("lanterns", "explainable"),
# which pushed up the rate at which the browser's own SpeechRecognition
# engine misheard or dropped a word for a genuine candidate speaking
# normally. A shorter, plainer phrase gives the ASR step fewer chances to
# fail independently of whether the right person is actually speaking.
_CHALLENGE_PHRASES = [
    "The sun rises in the east every morning.",
    "I am ready to begin my interview today.",
    "Please make sure this is my own voice.",
    "Clear skies are expected this afternoon.",
    "Learning something new is always useful.",
    "This is a short sentence for a voice check.",
]
_CHALLENGE_ACTIONS = ["speak the phrase clearly"]


def create_voice_challenge(user_id: str) -> dict:
    """Create a short-lived signed random challenge without server-side state."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "phrase": random.choice(_CHALLENGE_PHRASES),
        "action": random.choice(_CHALLENGE_ACTIONS),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=settings.CHALLENGE_TTL_SECONDS)).timestamp()),
        "purpose": "voice_liveness",
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    encoded = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    signature = hmac.new(settings.JWT_SECRET_KEY.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
    token = f"{encoded}.{base64.urlsafe_b64encode(signature).decode('ascii').rstrip('=')}"
    return {
        "challenge_id": token,
        "phrase": payload["phrase"],
        "action": payload["action"],
        "expires_at": datetime.fromtimestamp(payload["exp"], tz=timezone.utc),
    }


def _decode_challenge(token: str, user_id: str) -> dict:
    try:
        encoded, supplied_sig = token.split(".", 1)
        expected = hmac.new(settings.JWT_SECRET_KEY.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
        expected_sig = base64.urlsafe_b64encode(expected).decode("ascii").rstrip("=")
        if not hmac.compare_digest(supplied_sig, expected_sig):
            raise ValueError("signature mismatch")
        padding = "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(encoded + padding).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(datetime.now(timezone.utc).timestamp()):
            raise ValueError("expired")
    except Exception as exc:
        raise ValueError("The live verification challenge is invalid or expired.") from exc
    if payload.get("purpose") != "voice_liveness" or payload.get("sub") != user_id:
        raise ValueError("The live verification challenge does not belong to this candidate.")
    return payload


def _text_similarity(expected: str, spoken: str) -> float:
    """Order-aware phrase similarity using normalized word edit distance.

    This accepts harmless punctuation/case differences while rejecting missing,
    reordered or substituted key words more reliably than a set overlap.
    """
    words = lambda value: re.findall(r"[a-z0-9]+", value.lower())
    a, b = words(expected), words(spoken)
    if not a or not b:
        return 0.0
    previous = list(range(len(b) + 1))
    for i, wa in enumerate(a, 1):
        current = [i]
        for j, wb in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (wa != wb)))
        previous = current
    distance = previous[-1]
    return max(0.0, 1.0 - distance / max(len(a), len(b)))


def _ratio_similarity(current: float, baseline: float, tolerance: float) -> float:
    if baseline <= 0 or current <= 0:
        return 0.0
    relative_error = abs(current - baseline) / max(abs(baseline), 1e-6)
    return max(0.0, 1.0 - relative_error / tolerance)


def verify_voice_sample(user_id: str, challenge_token: str, spoken_text: str, sample: dict, enrollment: models.VoiceEnrollment | None) -> dict:
    """Return explainable liveness and voice-continuity risk signals.

    This deliberately avoids claiming biometric certainty. It combines phrase
    correctness, acoustic continuity, silence/clipping quality, and simple
    replay-risk indicators. A dedicated ASV/anti-spoof model can later replace
    this adapter without changing the API contract.
    """
    challenge = _decode_challenge(challenge_token, user_id)
    phrase_score = _text_similarity(challenge["phrase"], spoken_text)

    if enrollment:
        # These tolerances used to be materially stricter than the ones in
        # verify_voice_continuity below (0.85/0.55/0.60/1.30 here vs.
        # 1.90/1.30/1.40/2.80 there), even though both are comparing the same
        # person's voice across two separate utterances captured the same
        # way (browser mic, a few seconds apart). That mismatch meant a
        # candidate's second mic-check sample -- naturally a little
        # different from the first due to mic distance, breathing, or
        # background noise drifting -- was held to a tougher bar than any
        # answer during the actual interview. A first pass loosened this to
        # roughly half the interview-time tolerances, but real candidates
        # were still routinely failing their second sample -- the two
        # utterances are seconds apart, at slightly different mic distance
        # and breath, and this crude FFT-energy profile (not a real speaker
        # embedding) swings more than that between two genuine takes from
        # the SAME person. Moved to ~75% of the interview-time tolerances:
        # still a real check (a wildly different voice still fails it), but
        # no longer treating normal take-to-take variation as a mismatch.
        similarities = [
            _ratio_similarity(sample["mean_energy"], enrollment.mean_energy or 0, 1.40),
            _ratio_similarity(sample["dominant_frequency"], enrollment.dominant_frequency or 0, 0.95),
            _ratio_similarity(sample["spectral_centroid"], enrollment.spectral_centroid or 0, 1.05),
            _ratio_similarity(sample["pitch_variance"], enrollment.pitch_variance or 0, 2.10),
        ]
        voice_match = round(sum(similarities) / len(similarities), 3)
    else:
        voice_match = 1.0

    # Conservative heuristic risk. It is intentionally an indicator, not a detector.
    clipping = float(sample.get("clipping_ratio", 0.0))
    silence = float(sample.get("silence_ratio", 0.0))
    duration = float(sample.get("duration_seconds", 0.0))
    unnatural_uniformity = 1.0 if sample.get("pitch_variance", 0.0) < 2.0 else 0.0
    playback_risk = min(1.0, 0.35 * clipping + 0.25 * max(0.0, silence - 0.65) + 0.20 * unnatural_uniformity + 0.20 * (1.0 if duration < 1.0 else 0.0))

    combined = 0.50 * voice_match + 0.35 * phrase_score + 0.15 * (1.0 - playback_risk)
    # This used to hard-fail the whole attempt whenever phrase_score dropped
    # below 0.82, no matter how well the voice itself matched -- effectively
    # ignoring the blended `combined` score above it. In practice that made
    # mic-check far more fragile than the underlying signals warranted:
    # browser SpeechRecognition regularly mishears or drops a word or two in
    # a sentence (background noise, an accent, a non-native recognition
    # locale) even when the right person said the right phrase, and that was
    # enough on its own to fail a genuine candidate. Real liveness/anti-spoof
    # protection only needs to catch the case where the phrase is
    # essentially *not* an attempt at the right sentence at all (silence, a
    # wrong/unrelated sentence, someone reading something else) -- anything
    # short of that is free to succeed or fail on the blended score like
    # every other signal, since phrase_score already carries 35% of
    # `combined`.
    if phrase_score < 0.35:
        status = "failed"
        action = "retry_challenge"
    elif combined >= settings.VOICE_MATCH_THRESHOLD:
        status = "verified"
        action = "continue"
    elif combined >= settings.VOICE_REVIEW_THRESHOLD:
        status = "review"
        action = "retry_challenge"
    else:
        status = "failed"
        action = "manual_review_or_terminate"

    return {
        "status": status,
        "action": action,
        "voice_match": round(voice_match, 3),
        "phrase_match": round(phrase_score, 3),
        "playback_risk": round(playback_risk, 3),
        "combined_confidence": round(combined, 3),
        "required_action": challenge["action"],
        "limitations": "Risk assessment only; this is not conclusive biometric or AI-voice proof.",
    }


def _answer_playback_risk(sample: dict) -> float:
    """Same replay/synthetic-voice heuristic as verify_voice_sample's
    onboarding challenge (clipping, near-total silence, unnaturally flat
    pitch, a suspiciously short clip), applied to a mid-interview answer.

    This is deliberately speaker-agnostic: a phone speaker, a smart
    assistant (Alexa-style TTS), or a recording of the candidate's own
    voice all tend to leave the same acoustic tells (clipped/compressed
    dynamics, unnaturally uniform pitch, dead air where natural breathing
    would be) regardless of whose voice it resembles -- so this can catch
    "something other than a live human answering right now" even when the
    voice-match comparison against the enrollment baseline alone would not.
    """
    clipping = float(sample.get("clipping_ratio", 0.0) or 0.0)
    silence = float(sample.get("silence_ratio", 0.0) or 0.0)
    duration = float(sample.get("duration_seconds", 0.0) or 0.0)
    unnatural_uniformity = 1.0 if float(sample.get("pitch_variance", 0.0) or 0.0) < 2.0 else 0.0
    return round(min(1.0, 0.35 * clipping + 0.25 * max(0.0, silence - 0.65) + 0.20 * unnatural_uniformity + 0.20 * (1.0 if duration < 1.0 else 0.0)), 3)


# A played-back/AI/phone-speaker answer is flagged the same way regardless
# of enrollment state; a true different-speaker mismatch needs a baseline
# to compare against.
PLAYBACK_RISK_THRESHOLD = 0.6


def verify_voice_continuity(sample: dict, enrollment: models.VoiceEnrollment | None) -> dict:
    playback_risk = _answer_playback_risk(sample)
    playback_flag = playback_risk >= PLAYBACK_RISK_THRESHOLD

    if not enrollment:
        if playback_flag:
            return {"status":"mismatch","voice_match":1.0,"playback_risk":playback_risk,"action":"warning","limitations":"Recorded/played-back or synthetic-voice signal on this answer; not conclusive biometric proof."}
        return {"status":"no_baseline","voice_match":1.0,"playback_risk":playback_risk,"action":"continue"}
    # Very short answers ("yes", "no idea") do not carry enough audio for a
    # reliable FFT-based comparison against the enrollment baseline -- treat
    # them as inconclusive instead of risking a false mismatch on the
    # candidate's own voice. The playback heuristic above still applies to
    # them, since a suspiciously short clip is itself one of its signals.
    duration = float(sample.get("duration_seconds", 0) or 0)
    if duration < 2.0:
        if playback_flag:
            return {"status":"mismatch","voice_match":1.0,"playback_risk":playback_risk,"action":"warning","limitations":"Recorded/played-back or synthetic-voice signal on this answer; not conclusive biometric proof."}
        return {"status":"insufficient_sample","voice_match":1.0,"playback_risk":playback_risk,"action":"continue","limitations":"Answer was too short for a reliable continuity comparison; not evaluated."}
    # These tolerances are deliberately generous. A live browser mic's gain,
    # background noise, and distance from the mic can drift a fair amount
    # between the enrollment sample and any later answer even for the exact
    # same person -- and since this check is now a soft, non-blocking
    # background signal (it no longer forces a candidate to redo an answer),
    # there is little downside to erring toward not flagging the real
    # candidate's own voice.
    similarities = [
        _ratio_similarity(sample.get("mean_energy",0), enrollment.mean_energy or 0, 1.90),
        _ratio_similarity(sample.get("dominant_frequency",0), enrollment.dominant_frequency or 0, 1.30),
        _ratio_similarity(sample.get("spectral_centroid",0), enrollment.spectral_centroid or 0, 1.40),
        _ratio_similarity(sample.get("pitch_variance",0), enrollment.pitch_variance or 0, 2.80),
    ]
    # Drop the single weakest signal before averaging: one noisy acoustic
    # feature (background noise, a cough, mic clipping) should not alone be
    # able to flag the same speaker's own voice as a mismatch.
    trimmed = sorted(similarities)[1:]
    score=round(sum(trimmed)/len(trimmed),3)
    if playback_flag:
        # Overrides an otherwise-fine voice_match score: a played-back
        # recording of the *candidate's own* enrolled voice would still
        # score well on acoustic similarity, so playback risk has to be
        # able to flag on its own, not only add to a mismatch already
        # found some other way.
        status,action="mismatch","warning"
    elif score >= settings.VOICE_MATCH_THRESHOLD: status,action="verified","continue"
    elif score >= settings.VOICE_REVIEW_THRESHOLD: status,action="review","warning"
    else: status,action="mismatch","warning"
    return {"status":status,"voice_match":score,"playback_risk":playback_risk,"action":action,"limitations":"Continuity risk signal; not conclusive biometric proof."}


def verify_voice_continuity_audio(reference_audio_path: str | None, candidate_audio: bytes) -> dict:
    """Real speaker-embedding continuity check, using the integrity-engine's
    SpeechBrain ECAPA-TDNN speaker verifier (integrity-engine/app/analyzers/
    speaker.py) instead of the crude 4-feature FFT heuristic above.

    This is additive, not a replacement: verify_voice_continuity (FFT-based)
    still runs on every answer regardless, since it needs no server
    round-trip and no external model. This function is the stronger signal
    when a reference sample and a reachable integrity engine are both
    available, and it fails soft (never raises) in every other case -- a
    candidate's interview must never stall or be blocked because this extra
    check couldn't run.
    """
    import httpx

    if not reference_audio_path or not os.path.exists(reference_audio_path):
        return {"status": "no_baseline", "voice_match": 1.0, "action": "continue"}
    if not candidate_audio or len(candidate_audio) < 200:
        return {"status": "insufficient_sample", "voice_match": 1.0, "action": "continue", "limitations": "Answer audio was too short for a reliable comparison; not evaluated."}
    try:
        with open(reference_audio_path, "rb") as fh:
            reference_bytes = fh.read()
        files = {
            "reference": ("reference.wav", reference_bytes, "audio/wav"),
            "candidate": ("candidate.wav", candidate_audio, "audio/wav"),
        }
        base = settings.INTEGRITY_ENGINE_URL.rstrip("/")
        response = httpx.post(f"{base}/speaker/verify", files=files, timeout=20)
        response.raise_for_status()
        data = response.json()
    except Exception as exc:
        # Network error, engine down, unsupported audio, model not loaded --
        # all of these degrade to "we simply don't have this signal right
        # now", not a candidate-facing failure. Still worth a server-side
        # trace: an integrity engine that's silently down for every answer
        # in every interview is worth knowing about, even though no single
        # candidate should ever see it.
        logger.warning("Real speaker-verification check unavailable (integrity engine at %s): %s", settings.INTEGRITY_ENGINE_URL, exc)
        return {"status": "unavailable", "voice_match": None, "action": "continue"}

    score = float(data.get("speaker_similarity", 1.0))
    if data.get("match", score >= settings.VOICE_MATCH_THRESHOLD):
        status, action = "verified", "continue"
    elif score >= settings.VOICE_REVIEW_THRESHOLD:
        status, action = "review", "warning"
    else:
        status, action = "mismatch", "warning"
    return {
        "status": status,
        "voice_match": score,
        "action": action,
        "backend": data.get("backend"),
        "limitations": "Continuity risk signal from a real speaker-embedding comparison; not conclusive biometric proof.",
    }


def detect_multiple_speakers(reference_audio_path: str | None, candidate_audio: bytes) -> dict:
    """Ask the integrity engine whether MORE THAN ONE voice is present in this
    answer's audio (windowed speaker embeddings -- see integrity-engine
    SpeakerVerifier.multi_speaker). Fails soft exactly like the other voice
    checks: an unreachable engine or an unloaded model simply means "no signal",
    never an error for the candidate."""
    import httpx

    if not candidate_audio or len(candidate_audio) < 32000:  # < ~1 s of 16 kHz audio
        return {"speaker_count": 1, "reliable": False, "reason": "answer too short"}
    try:
        files = {"candidate": ("candidate.wav", candidate_audio, "audio/wav")}
        if reference_audio_path and os.path.exists(reference_audio_path):
            with open(reference_audio_path, "rb") as fh:
                files["reference"] = ("reference.wav", fh.read(), "audio/wav")
        base = settings.INTEGRITY_ENGINE_URL.rstrip("/")
        response = httpx.post(f"{base}/speaker/windows", files=files, timeout=30)
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        logger.warning("Multi-speaker check unavailable (integrity engine at %s): %s", settings.INTEGRITY_ENGINE_URL, exc)
        return {"speaker_count": 1, "reliable": False, "reason": "integrity engine unavailable"}
