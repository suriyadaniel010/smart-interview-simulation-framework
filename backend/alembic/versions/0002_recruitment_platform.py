"""recruitment platform features

Revision ID: 0002_recruitment_platform
Revises: 0001_initial_schema
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_recruitment_platform"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("interviews", sa.Column("recording_path", sa.String(500), nullable=True))
    op.add_column("interviews", sa.Column("scheduled_start", sa.DateTime(), nullable=True))
    op.add_column("interviews", sa.Column("scheduled_end", sa.DateTime(), nullable=True))
    op.add_column("interviews", sa.Column("integrity_score", sa.Float(), server_default="100", nullable=True))
    op.add_column("interviews", sa.Column("integrity_risk", sa.Float(), server_default="0", nullable=True))
    op.add_column("interviews", sa.Column("consent_recording", sa.Boolean(), server_default=sa.false(), nullable=True))
    op.add_column("interviews", sa.Column("interviewer_name", sa.String(60), server_default="Maya", nullable=True))

    op.create_table(
        "interview_schedules",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("candidate_email", sa.String(255), nullable=False),
        sa.Column("candidate_name", sa.String(120), nullable=False),
        sa.Column("role", sa.String(120), nullable=True),
        sa.Column("scheduled_start", sa.DateTime(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("difficulty", sa.String(20), nullable=True),
        sa.Column("interviewer_name", sa.String(60), nullable=True),
        sa.Column("secure_token", sa.String(120), nullable=False, unique=True),
        sa.Column("status", sa.String(30), nullable=True),
        sa.Column("created_by_email", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_interview_schedules_candidate_email", "interview_schedules", ["candidate_email"])
    op.create_index("ix_interview_schedules_secure_token", "interview_schedules", ["secure_token"], unique=True)

    op.create_table(
        "voice_enrollments",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("users.id"), nullable=False, unique=True),
        sa.Column("sample_count", sa.Integer(), nullable=True),
        sa.Column("mean_energy", sa.Float(), nullable=True),
        sa.Column("dominant_frequency", sa.Float(), nullable=True),
        sa.Column("spectral_centroid", sa.Float(), nullable=True),
        sa.Column("pitch_variance", sa.Float(), nullable=True),
        sa.Column("profile_json", postgresql.JSONB(), nullable=True),
        sa.Column("enrolled_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )

    op.create_table(
        "integrity_events",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("interview_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("interviews.id"), nullable=False),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("severity", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("details", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_integrity_events_interview_id", "integrity_events", ["interview_id"])

    op.create_table(
        "conversation_events",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("interview_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("interviews.id"), nullable=False),
        sa.Column("speaker", sa.String(20), nullable=False),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_conversation_events_interview_id", "conversation_events", ["interview_id"])


def downgrade() -> None:
    op.drop_index("ix_conversation_events_interview_id", table_name="conversation_events")
    op.drop_table("conversation_events")
    op.drop_index("ix_integrity_events_interview_id", table_name="integrity_events")
    op.drop_table("integrity_events")
    op.drop_table("voice_enrollments")
    op.drop_index("ix_interview_schedules_secure_token", table_name="interview_schedules")
    op.drop_index("ix_interview_schedules_candidate_email", table_name="interview_schedules")
    op.drop_table("interview_schedules")
    for col in ["interviewer_name", "consent_recording", "integrity_risk", "integrity_score", "scheduled_end", "scheduled_start", "recording_path"]:
        op.drop_column("interviews", col)
