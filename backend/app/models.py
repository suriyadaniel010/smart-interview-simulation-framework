import uuid
import enum
from datetime import datetime

from sqlalchemy import (
    Column, String, Integer, Float, Boolean, DateTime, ForeignKey, Text, Enum
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from app.database import Base


def gen_uuid():
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)
    full_name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    college = Column(String(255), nullable=True)
    branch = Column(String(120), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    is_active = Column(Boolean, default=True)

    interviews = relationship("Interview", back_populates="user", cascade="all, delete-orphan")
    question_history = relationship("QuestionHistory", back_populates="user", cascade="all, delete-orphan")


class InterviewStatus(str, enum.Enum):
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    TERMINATED_NO_RESPONSE = "terminated_no_response"
    TERMINATED_PROCTORING = "terminated_proctoring"
    TERMINATED_LOW_SCORE = "terminated_low_score"


class Interview(Base):
    __tablename__ = "interviews"

    id = Column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)
    user_id = Column(UUID(as_uuid=False), ForeignKey("users.id"), nullable=False)
    role = Column(String(120), default="Machine Learning Engineer")
    status = Column(
        Enum(
            InterviewStatus,
            name="interviewstatus",
            values_callable=lambda enum_class: [member.value for member in enum_class],
            create_type=False,
        ),
        nullable=False,
        default=InterviewStatus.IN_PROGRESS,
    )
    current_round_index = Column(Integer, default=0)
    started_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    technical_score = Column(Float, nullable=True)
    communication_score = Column(Float, nullable=True)
    confidence_score = Column(Float, nullable=True)
    overall_score = Column(Float, nullable=True)

    strengths = Column(JSONB, nullable=True)
    weaknesses = Column(JSONB, nullable=True)
    recommendations = Column(JSONB, nullable=True)
    decision = Column(String(60), nullable=True)  # e.g. "Selected", "Not Selected"

    proctoring_warnings = Column(Integer, default=0)
    report_pdf_path = Column(String(500), nullable=True)
    recording_path = Column(String(500), nullable=True)
    scheduled_start = Column(DateTime, nullable=True)
    scheduled_end = Column(DateTime, nullable=True)
    integrity_score = Column(Float, default=100.0)
    integrity_risk = Column(Float, default=0.0)
    consent_recording = Column(Boolean, default=False)
    interviewer_name = Column(String(60), default="Maya")
    candidate_result_email_sent_at = Column(DateTime, nullable=True)
    recruiter_result_email_sent_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="interviews")
    rounds = relationship("InterviewRound", back_populates="interview", cascade="all, delete-orphan")


class InterviewRound(Base):
    __tablename__ = "interview_rounds"

    id = Column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)
    interview_id = Column(UUID(as_uuid=False), ForeignKey("interviews.id"), nullable=False)
    round_name = Column(String(60), nullable=False)  # introduction/ml_fundamentals/algorithms/scenario
    round_index = Column(Integer, nullable=False)

    technical_score = Column(Float, nullable=True)
    communication_score = Column(Float, nullable=True)
    confidence_score = Column(Float, nullable=True)
    advanced_to_next = Column(Boolean, nullable=True)

    interview = relationship("Interview", back_populates="rounds")
    qa_pairs = relationship("QuestionAnswer", back_populates="round", cascade="all, delete-orphan")


class QuestionAnswer(Base):
    __tablename__ = "question_answers"

    id = Column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)
    round_id = Column(UUID(as_uuid=False), ForeignKey("interview_rounds.id"), nullable=False)
    question_id = Column(String(60), nullable=False)
    question_text = Column(Text, nullable=False)
    difficulty = Column(String(20), nullable=False)  # easy/medium/hard
    is_followup = Column(Boolean, default=False)
    parent_question_id = Column(String(60), nullable=True)

    transcript = Column(Text, nullable=True)
    audio_path = Column(String(500), nullable=True)

    score = Column(Float, nullable=True)  # 0-10
    evaluation_details = Column(JSONB, nullable=True)
    feedback = Column(Text, nullable=True)
    asked_at = Column(DateTime, default=datetime.utcnow)
    answered_at = Column(DateTime, nullable=True)

    round = relationship("InterviewRound", back_populates="qa_pairs")


class QuestionHistory(Base):
    """Tracks every question ever served to a user, to prevent repeats across attempts."""
    __tablename__ = "question_history"

    id = Column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)
    user_id = Column(UUID(as_uuid=False), ForeignKey("users.id"), nullable=False)
    question_id = Column(String(60), nullable=False)
    round_name = Column(String(60), nullable=False)
    difficulty = Column(String(20), nullable=False)
    asked_at = Column(DateTime, default=datetime.utcnow)
    answer_score = Column(Float, nullable=True)

    user = relationship("User", back_populates="question_history")


class InterviewSchedule(Base):
    __tablename__ = "interview_schedules"

    id = Column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)
    candidate_email = Column(String(255), nullable=False, index=True)
    candidate_name = Column(String(120), nullable=False)
    role = Column(String(120), default="Machine Learning Engineer")
    scheduled_start = Column(DateTime, nullable=False)
    duration_minutes = Column(Integer, default=10)
    difficulty = Column(String(20), default="adaptive")
    interviewer_name = Column(String(60), default="Maya")
    secure_token = Column(String(120), unique=True, nullable=False, index=True)
    status = Column(String(30), default="scheduled")
    created_by_email = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    invitation_sent_at = Column(DateTime, nullable=True)
    reminder_24h_sent_at = Column(DateTime, nullable=True)
    reminder_1h_sent_at = Column(DateTime, nullable=True)
    reminder_15m_sent_at = Column(DateTime, nullable=True)
    reminder_5m_sent_at = Column(DateTime, nullable=True)


class EmailDeliveryLog(Base):
    __tablename__ = "email_delivery_logs"

    id = Column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)
    recipient = Column(String(255), nullable=False, index=True)
    email_type = Column(String(50), nullable=False, index=True)
    subject = Column(String(255), nullable=False)
    status = Column(String(30), nullable=False)
    provider = Column(String(30), nullable=True)
    provider_id = Column(String(255), nullable=True)
    error_message = Column(Text, nullable=True)
    schedule_id = Column(UUID(as_uuid=False), ForeignKey("interview_schedules.id"), nullable=True, index=True)
    interview_id = Column(UUID(as_uuid=False), ForeignKey("interviews.id"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class VoiceEnrollment(Base):
    __tablename__ = "voice_enrollments"

    id = Column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)
    user_id = Column(UUID(as_uuid=False), ForeignKey("users.id"), nullable=False, unique=True)
    sample_count = Column(Integer, default=0)
    mean_energy = Column(Float, nullable=True)
    dominant_frequency = Column(Float, nullable=True)
    spectral_centroid = Column(Float, nullable=True)
    pitch_variance = Column(Float, nullable=True)
    profile_json = Column(JSONB, nullable=True)
    # Path to a stored raw-audio reference sample (WAV), used for real
    # speaker-embedding verification (see
    # app.services.integrity_service.verify_voice_continuity_audio) alongside
    # the FFT-feature profile above, which stays in place as the fallback
    # when this isn't available (no sample yet, or the integrity engine is
    # unreachable).
    reference_audio_path = Column(String(500), nullable=True)
    enrolled_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)


class IntegrityEvent(Base):
    __tablename__ = "integrity_events"

    id = Column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)
    interview_id = Column(UUID(as_uuid=False), ForeignKey("interviews.id"), nullable=False, index=True)
    event_type = Column(String(80), nullable=False)
    severity = Column(Float, default=5.0)
    confidence = Column(Float, default=0.5)
    details = Column(JSONB, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class ConversationEvent(Base):
    __tablename__ = "conversation_events"

    id = Column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)
    interview_id = Column(UUID(as_uuid=False), ForeignKey("interviews.id"), nullable=False, index=True)
    speaker = Column(String(20), nullable=False)
    event_type = Column(String(60), nullable=False)
    text = Column(Text, nullable=True)
    metadata_json = Column(JSONB, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
