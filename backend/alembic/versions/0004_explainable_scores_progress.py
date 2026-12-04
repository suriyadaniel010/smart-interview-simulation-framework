"""explainable scores and progress tracking

Revision ID: 0004_explainable_scores_progress
Revises: 0003_professional_email_workflow
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004_explainable_scores_progress"
down_revision = "0003_professional_email_workflow"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("question_answers", sa.Column("evaluation_details", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("question_answers", "evaluation_details")
