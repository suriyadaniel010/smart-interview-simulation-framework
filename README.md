# Smart Interview Simulation Framework

An AI interview platform that combines an adaptive **LLM interviewer** with **real-time integrity monitoring**. A 3D avatar conducts a four-round voice interview, Google Gemini extracts evidence from every answer, a deterministic rubric turns that evidence into an explainable score, and face, phone, tab and voice checks feed one weighted integrity-risk score. The final hiring decision always stays with a human recruiter.

> Major Project (Phase-II), B.E. Computer Science and Engineering, Dr. T. Thimmaiah Institute of Technology, Kolar Gold Fields (VTU), 2026-27. Won 1st place in the Innovative Project category at the internal project expo.

## Screenshots

![Live interview with 3D avatar](03-live-interview.png)

| Voice verification | Face liveness check |
|---|---|
| ![Voice verification](04-voice-verification.png) | ![Face liveness](05-face-liveness.png) |

![Recruiter dashboard](06-recruiter-dashboard.png)

![Sample scored report](07-sample-report.png)

## How it works

![Interview pipeline](02-pipeline.png)

![System architecture](01-architecture.png)

## Features

- **Voice-only interview:** the candidate speaks, and the answer is evaluated after about 5 seconds of silence. If the candidate keeps speaking, it counts as the same answer.
- **Four-round adaptive interview** with a 3D avatar interviewer and contextual follow-up questions.
- **Explainable scoring:** Gemini extracts evidence from each answer, and a deterministic rubric calculates the score, so every result can be traced back to what the candidate said.
- **Integrity monitoring:** head turned away for more than 7 seconds, a phone in view, more than one person, a second voice, and tab switching each show a visible warning and are recorded.
- **Warn first, terminate rarely:** all signals are combined into one weighted risk score, and the interview ends only on a sustained or critical pattern.
- **Reports and email:** scored reports for the recruiter and candidate, with optional SMTP email delivery.
- **Admin and scheduling:** an admin area for HR, interview scheduling and reminders.

## Architecture

```
Browser (Next.js)  ─────►  Backend API (FastAPI)  ─────►  PostgreSQL
 avatar, camera, mic        auth, interview director,      Redis (sessions, rate limits)
 voice + tab events         scoring, reports, email
                                   │
                                   ▼
                       Integrity engine (FastAPI)
                       face / voice / phone checks
                                   │
                                   ▼
                          Google Gemini API
```

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | Next.js, React, TypeScript, Tailwind CSS |
| Backend | FastAPI, SQLAlchemy, Alembic |
| Database and cache | PostgreSQL 16, Redis 7 |
| AI | Google Gemini (evidence extraction and follow-ups) |
| Integrity engine | FastAPI, OpenCV, with optional heavy models (PyTorch, SpeechBrain, pyannote.audio, InsightFace) |
| Infrastructure | Docker, Docker Compose, GitHub Actions CI |

## Quick start (Docker)

Requirements: Docker Desktop (running) and a Gemini API key.

```bash
git clone https://github.com/suriyadaniel010/smart-interview-simulation-framework.git
cd smart-interview-simulation-framework
cp .env.example .env        # then edit .env (see below)
bash start.sh
```

When the script prints READY, open the website.

| Service | Address |
|---|---|
| Website | http://localhost:3100 |
| Backend API | http://localhost:8200 (docs at `/docs`) |
| Integrity engine | http://localhost:8300 |
| PostgreSQL / Redis | 5450 / 6390 |

Stop the app with `bash stop.sh`. Your data is kept. Do not run `docker compose down -v` after real interviews, because it deletes the database volume. `bash reset-demo-data.sh` clears demo data.

## Configuration

Copy `.env.example` to `.env` and set:

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Google Gemini API key (required for AI scoring) |
| `JWT_SECRET_KEY` | A long random secret for login tokens |
| `ADMIN_EMAILS` | Email addresses that get admin access and HR reports |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS` | Optional email delivery (for Gmail, use an App Password) |

Never commit your `.env` file. It is already listed in `.gitignore`.

## Project structure

```
backend/            FastAPI app: routers, services (interview director, adaptive engine,
                    scoring, reports, email, scheduling), models, Alembic migrations, tests
frontend/           Next.js app: interview, camera and mic check, dashboard, report, admin pages
integrity-engine/   Face, voice and phone integrity service (CPU and GPU Dockerfiles)
docs/               API.md, INSTALLATION.md, TESTING.md, EXTENDING.md
.github/workflows/  CI pipeline
docker-compose.yml  Runs the full stack
```

## Documentation

- [Installation guide](docs/INSTALLATION.md)
- [API reference](docs/API.md)
- [Testing guide](docs/TESTING.md)
- [Extending the question bank and scoring](docs/EXTENDING.md)

## Limitations

- Integrity signals are indicators for a human reviewer, not proof of cheating.
- Voice and face checks depend on camera, microphone and lighting quality.
- Designed as a college major project and demo, so review security settings before any production use.

## Author

Built by Suriya J, Department of CSE, Dr. TTIT, K.G.F.

[GitHub](https://github.com/suriyadaniel010) · suriyadaniel010@gmail.com
