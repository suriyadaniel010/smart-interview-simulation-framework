"""Guards against a real bug found only by running a migration against a real
Postgres instance: 0005's original revision id, "0005_voice_enrollment_reference_audio"
(37 characters), was one character too long for Alembic's own bookkeeping table
(`alembic_version.version_num`, VARCHAR(32) by default in Postgres). SQLite --
what this project's own test suite runs against everywhere else -- doesn't
enforce varchar length, so nothing here ever caught it; it only surfaced the
first time someone ran `alembic upgrade head` against real Postgres via
`docker compose up`, where it raised psycopg2.errors.StringDataRightTruncation
and crash-looped the backend container forever.

This test statically scans every migration file's `revision = "..."` value so
a future migration can't reintroduce an over-length id without a build
failure, instead of relying on someone happening to test against Postgres
before shipping.
"""
import ast
import os

VERSIONS_DIR = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions")
# Postgres's default VARCHAR(32) column for alembic_version.version_num.
MAX_REVISION_ID_LENGTH = 32


def _migration_files():
    return sorted(
        f for f in os.listdir(VERSIONS_DIR)
        if f.endswith(".py") and not f.startswith("__")
    )


def _extract_str_assignment(tree: ast.Module, name: str) -> str | None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return node.value.value
    return None


def test_every_migration_file_exists():
    # Sanity check the scan itself isn't silently looking at an empty/wrong
    # directory -- a passing test over zero files would be a false green.
    assert len(_migration_files()) >= 5


def test_no_revision_id_exceeds_postgres_varchar32():
    offenders = []
    for filename in _migration_files():
        path = os.path.join(VERSIONS_DIR, filename)
        with open(path) as f:
            tree = ast.parse(f.read(), filename=filename)
        revision = _extract_str_assignment(tree, "revision")
        assert revision is not None, f"{filename} has no `revision = ...` assignment"
        if len(revision) > MAX_REVISION_ID_LENGTH:
            offenders.append((filename, revision, len(revision)))
    assert not offenders, (
        f"Revision id(s) exceed Postgres's alembic_version VARCHAR({MAX_REVISION_ID_LENGTH}) column: "
        + ", ".join(f"{name}='{rev}' ({length} chars)" for name, rev, length in offenders)
    )


def test_no_down_revision_exceeds_postgres_varchar32():
    for filename in _migration_files():
        path = os.path.join(VERSIONS_DIR, filename)
        with open(path) as f:
            tree = ast.parse(f.read(), filename=filename)
        down_revision = _extract_str_assignment(tree, "down_revision")
        if down_revision is not None:
            assert len(down_revision) <= MAX_REVISION_ID_LENGTH, (
                f"{filename}: down_revision='{down_revision}' is {len(down_revision)} chars, "
                f"exceeds {MAX_REVISION_ID_LENGTH}"
            )
