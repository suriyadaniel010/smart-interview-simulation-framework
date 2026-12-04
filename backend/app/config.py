"""
Centralized application configuration.
All values are pulled from environment variables (see docker-compose.yml / .env)
with sensible local-development defaults.
"""
from typing import ClassVar

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DATABASE_URL: str = "postgresql+psycopg2://interview_user:interview_pass@localhost:5432/mock_interview_db"
    REDIS_URL: str = "redis://localhost:6379/0"

    JWT_SECRET_KEY: str = "change_this_secret_in_production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    # The candidate auth token is delivered as an httpOnly cookie so it can't be
    # read by injected/XSS'd JS. Set COOKIE_SECURE=true once the app is served
    # over HTTPS (browsers drop `Secure` cookies over plain http, which is why
    # local docker-compose/dev defaults this to False).
    COOKIE_SECURE: bool = False

    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.1-pro-preview"
    GEMINI_FALLBACK_MODEL: str = "gemini-3.6-flash"

    CORS_ORIGINS: str = "http://localhost:3000"
    AUDIO_STORAGE_DIR: str = "storage/audio"
    REPORT_STORAGE_DIR: str = "storage/reports"
    RECORDING_STORAGE_DIR: str = "storage/recordings"
    VOICE_ENROLLMENT_STORAGE_DIR: str = "storage/voice_enrollment"

    # Base URL of the integrity-engine microservice (real SpeechBrain ECAPA
    # speaker verification, among other analyzers). Used for the real
    # audio-based voice-continuity check; when the engine is unreachable that
    # check degrades gracefully to "unavailable" rather than blocking the
    # interview -- see app.services.integrity_service.verify_voice_continuity_audio.
    INTEGRITY_ENGINE_URL: str = "http://integrity-engine:8100"

    INTERVIEW_DURATION_MINUTES: int = 15
    JOIN_EARLY_MINUTES: int = 10
    JOIN_LATE_MINUTES: int = 5
    ADMIN_EMAILS: str = ""
    DEMO_ADMIN_AUTO_LOGIN: bool = True
    DEMO_ADMIN_NAME: str = "Recruiter"
    DISPLAY_TIMEZONE: str = "Asia/Kolkata"

    RESEND_API_KEY: str = ""
    EMAIL_FROM: str = "AI Recruitment Platform <onboarding@resend.dev>"
    APP_BASE_URL: str = "http://localhost:3000"

    # Optional SMTP fallback (useful with a Gmail App Password).
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_TLS: bool = True

    # Reminder worker checks schedules periodically. Keep enabled for Docker/local runs.
    EMAIL_REMINDERS_ENABLED: bool = True
    EMAIL_REMINDER_POLL_SECONDS: int = 60

    INTEGRITY_WARNING_THRESHOLD: float = 45.0
    INTEGRITY_CHALLENGE_THRESHOLD: float = 65.0
    INTEGRITY_TERMINATE_THRESHOLD: float = 85.0

    VOICE_MATCH_THRESHOLD: float = 0.68
    VOICE_REVIEW_THRESHOLD: float = 0.52
    CHALLENGE_TTL_SECONDS: int = 120

    # Professional ML Engineer interview structure. These are constants, not env fields.
    ROUNDS: ClassVar[list[str]] = [
        "ml_basics",
        "data_and_evaluation",
        "algorithms_and_application",
        "project_and_workplace",
    ]
    ROUND_LABELS: ClassVar[dict[str, str]] = {
        "ml_basics": "Round 1 · Professional Introduction & Career Profile",
        "data_and_evaluation": "Round 2 · Core Machine Learning Competency",
        "algorithms_and_application": "Round 3 · Algorithms, Reasoning & Practical Application",
        "project_and_workplace": "Round 4 · Real-World Problem Solving & Deployment",
    }

    QUESTIONS_PER_ROUND: int = 2
    # Round 1 is a qualifying round. A score below 5/10 ends the interview.
    MIN_ROUND_SCORE_TO_ADVANCE: float = 5.0

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def admin_email_list(self) -> list[str]:
        return [email.strip().lower() for email in self.ADMIN_EMAILS.split(",") if email.strip()]


settings = Settings()
