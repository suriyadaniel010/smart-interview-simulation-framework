from datetime import datetime
from typing import Optional, List, Any

from pydantic import BaseModel, EmailStr, Field


# ---------- Auth ----------

class UserRegister(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=100)
    college: Optional[str] = None
    branch: Optional[str] = None


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: str
    full_name: str
    email: EmailStr
    college: Optional[str] = None
    branch: Optional[str] = None
    is_admin: bool = False

    class Config:
        from_attributes = True


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class GuestClaimResponse(TokenResponse):
    schedule_token: str
    scheduled_start: datetime
    duration_minutes: int



# ---------- Interview lifecycle ----------



class InterviewStartRequest(BaseModel):
    schedule_token: Optional[str] = None

class InterviewStartResponse(BaseModel):
    interview_id: str
    round_name: str
    round_index: int
    question_id: str
    question_text: str
    difficulty: str
    tts_audio_url: str
    opening_message: Optional[str] = None
    ends_at: Optional[datetime] = None
    interviewer_name: Optional[str] = None


class SubmitAnswerRequest(BaseModel):
    interview_id: str
    question_id: str
    transcript: str
    # Client-computed nervousness signal (0-1) from acoustic instability,
    # speaking pace and filler-word rate while this answer was being spoken.
    # Optional and purely additive -- never affects scoring, only surfaced in
    # the recruiter report's conversational-engagement summary.
    nervousness_score: Optional[float] = Field(None, ge=0, le=1)


class SubmitAnswerResponse(BaseModel):
    score: float
    feedback: str
    next_action: str  # "followup" | "next_question" | "round_complete" | "interview_complete"
    round_result: Optional[dict] = None
    next_question: Optional[dict] = None
    interview_status: Optional[str] = None
    termination_message: Optional[str] = None
    tts_audio_url: Optional[str] = None


class PreviewAnswerRequest(BaseModel):
    """A still-growing, not-yet-final transcript, sent every couple of
    seconds while the candidate is speaking. Never persisted, never scored
    authoritatively -- see ai_service.preview_heuristic."""
    interview_id: str
    question_id: str
    partial_transcript: str = Field("", max_length=4000)


class PreviewAnswerResponse(BaseModel):
    score: Optional[float] = None
    correctness: Optional[str] = None
    topical_overlap: float = 0.0
    missing_concepts: list[str] = Field(default_factory=list)
    words: int = 0


class CuePhrase(BaseModel):
    text: str
    tts_audio_url: str = ""


class CuePhrasesResponse(BaseModel):
    """Pre-synthesized audio for the fixed backchannel phrase bank (see
    interview_director.BACKCHANNEL_PHRASES), fetched once when an interview
    starts so playing a cue later is just picking a cached URL -- there is no
    time budget to synthesize speech in the middle of a live pause."""
    good: list[CuePhrase] = Field(default_factory=list)
    refocus: list[CuePhrase] = Field(default_factory=list)
    encourage: list[CuePhrase] = Field(default_factory=list)
    # The two integrity-threshold alerts (see interview_director.INTEGRITY_ALERT_PHRASES)
    # -- pre-synthesized here too so they speak in the same Piper voice as
    # everything else instead of falling back to the browser's own TTS.
    integrity_warning: list[CuePhrase] = Field(default_factory=list)
    integrity_terminate: list[CuePhrase] = Field(default_factory=list)


class NoResponseEventRequest(BaseModel):
    interview_id: str
    question_id: str
    stage: int  # 1, 2, or 3 (3 = terminate)


class ProctoringEventRequest(BaseModel):
    interview_id: str
    event_type: str  # "no_face" | "multiple_faces" | "camera_covered" | "camera_disconnected"


class ProctoringEventResponse(BaseModel):
    warning_count: int
    terminated: bool
    message: str


# ---------- Reports / dashboard ----------

class InterviewSummary(BaseModel):
    id: str
    role: str
    status: str
    overall_score: Optional[float]
    decision: Optional[str]
    started_at: datetime
    completed_at: Optional[datetime]

    class Config:
        from_attributes = True


class InterviewReportOut(BaseModel):
    id: str
    role: str
    status: str
    technical_score: Optional[float]
    communication_score: Optional[float]
    confidence_score: Optional[float]
    overall_score: Optional[float]
    strengths: Optional[List[str]]
    weaknesses: Optional[List[str]]
    recommendations: Optional[List[str]]
    decision: Optional[str]
    integrity_score: Optional[float] = None
    integrity_risk: Optional[float] = None
    detailed_scores: dict[str, float] = Field(default_factory=dict)
    score_explanations: dict[str, str] = Field(default_factory=dict)
    progress: Optional[dict] = None
    round_labels: dict[str, str] = Field(default_factory=dict)
    rounds: List[dict]
    # Aggregated, purely observational voice-delivery summary (see
    # reports._conversational_engagement) -- never a factor in scoring, and
    # absent entirely for an interview with no captured samples.
    conversational_engagement: Optional[dict] = None

    class Config:
        from_attributes = True


class ScheduleCreateRequest(BaseModel):
    candidate_name: str = Field(..., min_length=2, max_length=120)
    candidate_email: EmailStr
    role: str = "Machine Learning Engineer"
    scheduled_start: datetime
    duration_minutes: int = Field(10, ge=5, le=60)
    difficulty: str = "adaptive"
    interviewer_name: str = "Maya"


class VoiceEnrollmentRequest(BaseModel):
    mean_energy: float = Field(..., ge=0)
    dominant_frequency: float = Field(..., ge=0)
    spectral_centroid: float = Field(..., ge=0)
    pitch_variance: float = Field(..., ge=0)
    profile_json: dict[str, Any] = Field(default_factory=dict)



class VoiceContinuityRequest(BaseModel):
    interview_id: str
    mean_energy: float = Field(..., ge=0)
    dominant_frequency: float = Field(..., ge=0)
    spectral_centroid: float = Field(..., ge=0)
    pitch_variance: float = Field(..., ge=0)
    duration_seconds: float = Field(..., ge=0.2, le=180)
    # Same replay/synthetic-voice tells as VoiceVerificationRequest above
    # (clipping, near-total silence). Previously missing here, so a
    # recorded or AI/phone-speaker answer played back mid-interview had no
    # way to be flagged -- only the one-time onboarding challenge checked
    # for this at all. See integrity_service.verify_voice_continuity.
    clipping_ratio: float = Field(0.0, ge=0, le=1)
    silence_ratio: float = Field(0.0, ge=0, le=1)

class IntegrityEventRequest(BaseModel):
    interview_id: str
    event_type: str
    severity: float = Field(5.0, ge=0, le=100)
    confidence: float = Field(0.5, ge=0, le=1)
    details: dict[str, Any] = Field(default_factory=dict)


class ConversationClassifyRequest(BaseModel):
    interview_id: str
    question_text: str
    transcript: str


class RecordingConsentRequest(BaseModel):
    interview_id: str
    consent: bool


class IntegrityChallengeResponse(BaseModel):
    challenge_id: str
    phrase: str
    action: str
    expires_at: datetime


class VoiceVerificationRequest(BaseModel):
    interview_id: Optional[str] = None
    challenge_id: str
    spoken_text: str
    mean_energy: float = Field(..., ge=0)
    dominant_frequency: float = Field(..., ge=0)
    spectral_centroid: float = Field(..., ge=0)
    pitch_variance: float = Field(..., ge=0)
    duration_seconds: float = Field(..., ge=0.2, le=30)
    clipping_ratio: float = Field(0.0, ge=0, le=1)
    silence_ratio: float = Field(0.0, ge=0, le=1)


class ScheduleUpdateRequest(BaseModel):
    scheduled_start: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(None, ge=5, le=60)
    interviewer_name: Optional[str] = Field(None, min_length=2, max_length=60)
    role: Optional[str] = Field(None, min_length=2, max_length=120)


class ConversationEventRequest(BaseModel):
    interview_id: str
    speaker: str = Field(..., pattern="^(candidate|interviewer|system)$")
    event_type: str = Field(..., min_length=2, max_length=60)
    text: Optional[str] = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
