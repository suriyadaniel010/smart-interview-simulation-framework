# Installation Guide

## Option A — Docker (recommended)

Prerequisites: Docker + Docker Compose.

```bash
cd mock-interview-system
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
docker compose up --build
```

This starts 4 containers: `postgres`, `redis`, `backend` (FastAPI on :8000), and
`frontend` (Next.js on :3000). Tables are auto-created on backend startup.

To stop: `docker compose down`. To wipe all data (fresh DB): `docker compose down -v`.

## Option B — Local (no Docker)

### 1. PostgreSQL & Redis

Install and start both locally, or run just those two via Docker:

```bash
docker compose up postgres redis
```

Create the database/user if not using the Docker Postgres image:

```sql
CREATE USER interview_user WITH PASSWORD 'interview_pass';
CREATE DATABASE mock_interview_db OWNER interview_user;
```

### 2. Backend

```bash
cd backend
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# edit .env: set DATABASE_URL to point at localhost, add GEMINI_API_KEY if you have one
alembic upgrade head             # creates all tables via migrations
uvicorn app.main:app --reload --port 8000
```

Schema changes going forward: after editing `app/models.py`, generate a new migration
with `alembic revision --autogenerate -m "describe the change"` (requires a running,
reachable Postgres instance so Alembic can diff against it), review the generated file
in `alembic/versions/`, then apply it with `alembic upgrade head`.

Visit http://localhost:8000/docs to confirm the API is up.

### A note on the baseline migration

`alembic/versions/0001_initial_schema.py` was hand-written directly against
`app/models.py` rather than produced by `alembic revision --autogenerate`, because
autogenerate requires a live, reachable Postgres connection to diff against, which
wasn't available in the environment this project was assembled in. It defines the exact
same tables/columns/types/indexes SQLAlchemy would create from the models, so
`alembic upgrade head` against a fresh database produces an identical schema either way.
Once you have Postgres running locally, it's worth sanity-checking this by running
`alembic upgrade head` on an empty DB and then `alembic revision --autogenerate -m "check"`
immediately after — the generated diff should be empty. Every migration after this
baseline should be produced normally via autogenerate.

### 3. Frontend

```bash
cd frontend
npm install
cp .env.example .env
# NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

Visit http://localhost:3000.

## Environment Variables Reference

### backend/.env

| Variable | Description | Default |
|---|---|---|
| `DATABASE_URL` | SQLAlchemy Postgres URL | see `.env.example` |
| `REDIS_URL` | Redis connection URL | see `.env.example` |
| `JWT_SECRET_KEY` | Secret used to sign JWTs — **change in production** | placeholder |
| `JWT_ALGORITHM` | JWT signing algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Token lifetime | `60` |
| `GEMINI_API_KEY` | Enables GPT scoring/follow-ups + browser STT/TTS | empty (fallback mode) |
| `GEMINI_MODEL` | Chat model for scoring/follow-ups/report | `gemini-2.5-flash` |
| `CORS_ORIGINS` | Comma-separated allowed origins | `http://localhost:3000` |

### frontend/.env

| Variable | Description |
|---|---|
| `NEXT_PUBLIC_API_URL` | Base URL of the backend API |

## Browser Requirements

The voice pipeline's fallback path relies on the Web Speech API
(`SpeechRecognition` / `speechSynthesis`), which is best supported in
**Chrome** and **Edge**. Camera/microphone permissions must be granted when
prompted on the Camera Check / Mic Check pages.
