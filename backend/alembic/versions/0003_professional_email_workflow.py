"""professional email workflow

Revision ID: 0003_professional_email_workflow
Revises: 0002_recruitment_platform
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_professional_email_workflow"
down_revision = "0002_recruitment_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for column in (
        "candidate_result_email_sent_at",
        "recruiter_result_email_sent_at",
    ):
        op.add_column("interviews", sa.Column(column, sa.DateTime(), nullable=True))

    for column in (
        "invitation_sent_at",
        "reminder_24h_sent_at",
        "reminder_1h_sent_at",
        "reminder_15m_sent_at",
        "reminder_5m_sent_at",
    ):
        op.add_column("interview_schedules", sa.Column(column, sa.DateTime(), nullable=True))

    op.create_table(
        "email_delivery_logs",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("recipient", sa.String(255), nullable=False),
        sa.Column("email_type", sa.String(50), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("provider", sa.String(30), nullable=True),
        sa.Column("provider_id", sa.String(255), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("schedule_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("interview_schedules.id"), nullable=True),
        sa.Column("interview_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("interviews.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_email_delivery_logs_recipient", "email_delivery_logs", ["recipient"])
    op.create_index("ix_email_delivery_logs_email_type", "email_delivery_logs", ["email_type"])
    op.create_index("ix_email_delivery_logs_schedule_id", "email_delivery_logs", ["schedule_id"])
    op.create_index("ix_email_delivery_logs_interview_id", "email_delivery_logs", ["interview_id"])


def downgrade() -> None:
    for index in (
        "ix_email_delivery_logs_interview_id",
        "ix_email_delivery_logs_schedule_id",
        "ix_email_delivery_logs_email_type",
        "ix_email_delivery_logs_recipient",
    ):
        op.drop_index(index, table_name="email_delivery_logs")
    op.drop_table("email_delivery_logs")
    for column in (
        "reminder_5m_sent_at",
        "reminder_15m_sent_at",
        "reminder_1h_sent_at",
        "reminder_24h_sent_at",
        "invitation_sent_at",
    ):
        op.drop_column("interview_schedules", column)
    op.drop_column("interviews", "recruiter_result_email_sent_at")
    op.drop_column("interviews", "candidate_result_email_sent_at")
