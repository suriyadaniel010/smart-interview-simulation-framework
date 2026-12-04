"""voice enrollment reference audio path

Revision ID: 0005_voice_enrollment_audio
Revises: 0004_explainable_scores_progress

Note: this revision id is deliberately kept to 27 characters. Alembic's
bookkeeping table (`alembic_version.version_num`) defaults to VARCHAR(32),
and the original id here -- "0005_voice_enrollment_reference_audio" -- was
37 characters, one column too long for Postgres. It never failed in this
project's own test suite (sqlite + a mocked Session, never a real Postgres
`alembic upgrade head`), so it was a real, previously-undetected bug: the
very first real `docker compose up` against a real Postgres instance hit
`psycopg2.errors.StringDataRightTruncation` here and looped forever with the
backend container restarting. Keep every future revision id at or under 32
characters -- there is no built-in warning for this at migration-authoring
time, it only ever surfaces at apply time.
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_voice_enrollment_audio"
down_revision = "0004_explainable_scores_progress"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("voice_enrollments", sa.Column("reference_audio_path", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("voice_enrollments", "reference_audio_path")
