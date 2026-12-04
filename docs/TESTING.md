# Testing Guide

## 1. Smoke-test the backend alone

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

Then, via Swagger (`/docs`) or curl:

```bash
curl -X POST http://localhost:8000/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"full_name":"Test User","email":"test@example.com","password":"password123"}'
```

Copy the returned `access_token`, then:

```bash
curl -X POST http://localhost:8000/api/interview/start \
  -H "Authorization: Bearer <token>"
```

You should get back a question. Submit an answer:

```bash
curl -X POST http://localhost:8000/api/interview/submit-answer \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"interview_id":"<id>","question_id":"<qid>","transcript":"I am a final year CSE student passionate about ML."}'
```

Repeat until `next_action` is `interview_complete`, then:

```bash
curl -H "Authorization: Bearer <token>" http://localhost:8000/api/reports/<interview_id>
curl -H "Authorization: Bearer <token>" http://localhost:8000/api/reports/<interview_id>/pdf -o report.pdf
```

This validates the full engine end-to-end without touching the frontend at all —
useful for confirming the adaptive logic, scoring fallback, and PDF generation work
before wiring up the UI.

## 2. Full voice flow (frontend)

Use **Chrome** (best Web Speech API support). With both servers running:

1. Register/login at `/login`.
2. `/dashboard` → **Start Interview**.
3. `/rules` → check the box → continue.
4. `/camera-check` → grant camera permission, confirm the "Camera OK" badge, check the box.
5. `/mic-check` → grant mic permission, speak until the level bar responds → **Begin Interview**.
6. `/interview` → the avatar asks the first question out loud, then automatically starts
   listening (green pulsing dot + live transcript preview). Speak your answer; after
   ~5s of silence it auto-submits and you'll see a short feedback line before the next
   question plays.

### Things to specifically verify

- **Silence tolerance**: pause mid-sentence for 2-3 seconds — it should NOT cut you off
  before ~5s of continuous silence.
- **No-response termination**: don't say anything at all after a question — you should
  see nudge messages at ~8s and ~16s, then termination at ~21s.
- **Proctoring**: cover your webcam — a warning should fire within a few seconds; do
  this 3 times to confirm auto-termination.
- **Adaptive difficulty**: answer very briefly/"I don't know" — the next question should
  stay easy and you should hear a varied encouragement phrase, never the same one twice
  in a row.
- **Never-repeat**: complete an interview, then start a new one as the same user — none
  of the primary questions should repeat.
- **Report + PDF**: after `interview_complete`, you're redirected to `/report/{id}`;
  confirm scores render and **Download PDF** produces a valid file.

## 3. Testing without an Gemini key

Leave `GEMINI_API_KEY` blank in `backend/.env` and repeat the flow above. You should see:

- Questions spoken via the browser's built-in voice instead of a natural browser speech synthesis voice.
- Scoring still works (heuristic fallback) and feedback text still varies.
- Follow-up questions still ask (from the generic follow-up bank) but won't reference
  your specific answer content the way GPT-generated ones do.

## 4. Backend unit-style checks (manual)

Because this is a reference/demo project rather than a CI-heavy production repo, a
lightweight manual checklist is provided instead of a full pytest suite:

- [ ] `question_bank.get_next_question` never returns a question already in
      `QuestionHistory` for that user (verify via two consecutive `/api/interview/start`
      calls for the same user across two completed interviews).
- [ ] `adaptive_engine.submit_answer` correctly advances `round_index` only when the
      round's average score ≥ `MIN_ROUND_SCORE_TO_ADVANCE` (default 4.0/10).
- [ ] `report_service.generate_pdf_report` produces a non-zero-byte, valid PDF for a
      completed interview with all 4 rounds.
