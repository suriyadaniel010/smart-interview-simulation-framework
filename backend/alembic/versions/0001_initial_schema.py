"""initial schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-07-16 00:00:00

Hand-authored baseline migration matching app/models.py exactly. Generated
without a live autogenerate diff (see docs/INSTALLATION.md for why), so it
was written directly against the ORM model definitions rather than a DB
introspection diff. Future changes to models.py should use
`alembic revision --autogenerate -m "..."` against a running Postgres
instance, which will diff cleanly against this baseline.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

interview_status_enum = postgresql.ENUM(
    "in_progress",
    "completed",
    "terminated_no_response",
    "terminated_proctoring",
    "terminated_low_score",
    name="interviewstatus",
)


def upgrade() -> None:
    bind = op.get_bind()
    interview_status_enum.create(bind, checkfirst=True)

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("college", sa.String(length=255), nullable=True),
        sa.Column("branch", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=True),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "interviews",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", sa.String(length=120), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM(
                "in_progress",
                "completed",
                "terminated_no_response",
                "terminated_proctoring",
                "terminated_low_score",
                name="interviewstatus",
                create_type=False,
            ),
            nullable=True,
        ),
        sa.Column("current_round_index", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("technical_score", sa.Float(), nullable=True),
        sa.Column("communication_score", sa.Float(), nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.Column("overall_score", sa.Float(), nullable=True),
        sa.Column("strengths", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("weaknesses", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("recommendations", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("decision", sa.String(length=60), nullable=True),
        sa.Column("proctoring_warnings", sa.Integer(), nullable=True),
        sa.Column("report_pdf_path", sa.String(length=500), nullable=True),
    )
    op.create_index("ix_interviews_user_id", "interviews", ["user_id"])

    op.create_table(
        "interview_rounds",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("interview_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("interviews.id"), nullable=False),
        sa.Column("round_name", sa.String(length=60), nullable=False),
        sa.Column("round_index", sa.Integer(), nullable=False),
        sa.Column("technical_score", sa.Float(), nullable=True),
        sa.Column("communication_score", sa.Float(), nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.Column("advanced_to_next", sa.Boolean(), nullable=True),
    )
    op.create_index("ix_interview_rounds_interview_id", "interview_rounds", ["interview_id"])

    op.create_table(
        "question_answers",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("round_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("interview_rounds.id"), nullable=False),
        sa.Column("question_id", sa.String(length=60), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("difficulty", sa.String(length=20), nullable=False),
        sa.Column("is_followup", sa.Boolean(), nullable=True),
        sa.Column("parent_question_id", sa.String(length=60), nullable=True),
        sa.Column("transcript", sa.Text(), nullable=True),
        sa.Column("audio_path", sa.String(length=500), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.Column("asked_at", sa.DateTime(), nullable=True),
        sa.Column("answered_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_question_answers_round_id", "question_answers", ["round_id"])

    op.create_table(
        "question_history",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("question_id", sa.String(length=60), nullable=False),
        sa.Column("round_name", sa.String(length=60), nullable=False),
        sa.Column("difficulty", sa.String(length=20), nullable=False),
        sa.Column("asked_at", sa.DateTime(), nullable=True),
        sa.Column("answer_score", sa.Float(), nullable=True),
    )
    op.create_index("ix_question_history_user_id", "question_history", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_question_history_user_id", table_name="question_history")
    op.drop_table("question_history")

    op.drop_index("ix_question_answers_round_id", table_name="question_answers")
    op.drop_table("question_answers")

    op.drop_index("ix_interview_rounds_interview_id", table_name="interview_rounds")
    op.drop_table("interview_rounds")

    op.drop_index("ix_interviews_user_id", table_name="interviews")
    op.drop_table("interviews")

    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")

    interview_status_enum.drop(op.get_bind(), checkfirst=True)
