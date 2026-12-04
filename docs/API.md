# API Reference

Base URL: `http://localhost:8000`. Interactive Swagger UI at `/docs`.
All routes except `/api/auth/register` and `/api/auth/login` require:
`Authorization: Bearer <access_token>`.

## Auth

### `POST /api/auth/register`
```json
{ "full_name": "Asha Rao", "email": "asha@example.com", "password": "min8chars", "college": "XYZ Institute", "branch": "CSE" }
```
→ `201` `{ "access_token": "...", "token_type": "bearer", "user": {...} }`

### `POST /api/auth/login`
```json
{ "email": "asha@example.com", "password": "min8chars" }
```
→ `200` same shape as register.

### `GET /api/auth/me`
→ current user profile.

## Interview Flow

### `POST /api/interview/start`
Starts a new interview for the current user (terminates any stale in-progress one).
→
```json
{
  "interview_id": "uuid",
  "round_name": "introduction",
  "round_index": 0,
  "question_id": "intro_003",
  "question_text": "Tell me about yourself...",
  "difficulty": "easy",
  "tts_audio_url": "/api/audio/tts_xxx.mp3"
}
```
`tts_audio_url` is `""` when no `GEMINI_API_KEY` is set — the frontend then uses
`speechSynthesis` instead.

### `POST /api/interview/submit-answer`
```json
{ "interview_id": "uuid", "question_id": "intro_003", "transcript": "I'm a final year..." }
```
→
```json
{
  "score": 7.5,
  "feedback": "Clear and confident introduction.",
  "next_action": "next_question",
  "next_question": { "question_id": "...", "question_text": "...", "tts_audio_url": "..." }
}
```
`next_action` is one of: `followup`, `next_question`, `round_complete`, `interview_complete`.
When `round_complete`, a `round_result` object is included with that round's scores.
When `interview_complete`, `interview_status` is included and the frontend should
redirect to `/report/{interview_id}`.

### `POST /api/interview/transcribe`
`multipart/form-data` with an `audio` file field. Optional path used only if you choose
to record raw audio client-side instead of using browser `SpeechRecognition`. Requires
`GEMINI_API_KEY`.

### `POST /api/interview/no-response-event`
```json
{ "interview_id": "uuid", "question_id": "intro_003", "stage": 1 }
```
`stage` 1 and 2 return a nudge message; `stage` 3 terminates the interview.

### `POST /api/interview/proctoring-event`
```json
{ "interview_id": "uuid", "event_type": "no_face" }
```
`event_type` ∈ `no_face | multiple_faces | camera_covered | camera_disconnected`.
→ `{ "warning_count": 1, "terminated": false, "message": "..." }`. Terminates at 3 warnings.

### `GET /api/interview/{interview_id}/status`
→ `{ "status": "in_progress", "current_round_index": 1 }`

## Reports

### `GET /api/reports/{interview_id}`
Full structured report (scores, strengths/weaknesses/recommendations, per-round Q&A).

### `GET /api/reports/{interview_id}/pdf`
Streams a generated PDF (`application/pdf`).

## Dashboard

### `GET /api/dashboard/history`
List of the user's past interviews (summary).

### `GET /api/dashboard/stats`
`{ "total_interviews": N, "average_score": X, "best_score": Y, "latest_decision": "..." }`

## Meta

### `GET /api/meta/rounds`
Round names, questions-per-round, and current bank size per round.

### `GET /api/meta/rules`
List of interview rule strings shown on the Rules page.

## Audio

### `GET /api/audio/{filename}`
Serves a generated TTS mp3 file.

## Error Format

All errors return `{ "detail": "human readable message" }` with an appropriate HTTP
status code (400/401/403/404/429/500).
