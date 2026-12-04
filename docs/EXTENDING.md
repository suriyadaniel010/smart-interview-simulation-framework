# Extending This Project to Full Spec Scale

This implementation covers the complete architecture end-to-end. A few items from the
original spec are intentionally scoped down to keep the delivered code real and
testable rather than padded with placeholders. Here's exactly how to scale each one up.

## 1. Growing the question bank to 750+

`backend/app/data/generate_questions.py` builds `questions.json` from plain Python lists
grouped by round/difficulty/category. To add hundreds more:

1. Add more strings to the relevant list (e.g. `ml_fundamentals_easy`).
2. Re-run `python3 generate_questions.py` inside `backend/app/data/`.
3. Restart the backend — `question_bank.py` loads the JSON fresh on startup, no other
   code changes needed. The never-repeat / adaptive-difficulty logic already scales to
   any bank size.

For fastest scaling, you can also have GPT bulk-generate question lists (same format)
and merge them into the topic lists before running the generator — the engine doesn't
care where the text came from as long as it matches the JSON schema:
`{"id","text","round","difficulty","category"}`.

## 2. Ready Player Me avatar (implemented)

`components/Avatar.tsx` loads a real Ready Player Me GLB via `useGLTF` and drives its
`mouthOpen`/`jawOpen`/viseme and `eyeBlinkLeft`/`eyeBlinkRight` morph targets directly
from the same `amplitude` (speaking) and `blink` (idle) signals used everywhere else in
the app. A procedural bust (the original fallback avatar) is wrapped around it via a
React error boundary + `Suspense`, so if the GLB fails to load — no internet access,
CORS issue, invalid URL — the interview seamlessly continues on the procedural avatar
instead of breaking.

**To use your own avatar** instead of the bundled default:

1. Create a free avatar at https://readyplayer.me.
2. Copy its `.glb` URL and append `?morphTargets=ARKit,Oculus%20Visemes` (required so
   the export includes the blend shapes this component reads).
3. Set `NEXT_PUBLIC_AVATAR_GLB_URL=<your-url>` in `frontend/.env`.

No code changes needed — `MOUTH_MORPH_CANDIDATES` / `BLINK_MORPH_CANDIDATES_L/R` in
`Avatar.tsx` already try several common RPM export naming conventions so most avatars
work out of the box.

## 3. Server-side Whisper STT instead of browser SpeechRecognition

Already implemented in `speech_service.py` / `POST /api/interview/transcribe` — it's
just not the default frontend path (browser STT is free and needs no API key). To
switch: in `lib/voice.ts`, record audio via `MediaRecorder` instead of using
`VoiceEngine`'s `SpeechRecognition` wrapper, and POST the blob to `/api/interview/transcribe`
to get the transcript, then call the same `submit-answer` endpoint.

## 4. MediaPipe FaceMesh + gaze tracking (implemented)

`CameraMonitor.tsx` uses the full 468-point MediaPipe `FaceMesh` model
(`maxNumFaces: 2`, `refineLandmarks: true`) rather than the lightweight
`FaceDetection` model. This gives:

- Reliable presence + multi-face counting via `results.multiFaceLandmarks.length`.
- A basic head-yaw gaze/attention estimate (`estimateYaw()`), comparing the nose-tip
  landmark against the eye-corner midpoint — sustained turning away from the camera
  (not a brief glance) fires a `looking_away` proctoring event, wired through to the
  same 3-warning termination policy as the other violation types.

To go further (blink-based drowsiness detection, mouth-open "talking to someone
off-camera" heuristics, etc.), the same `landmarks` array already gives you all 468
points per frame in `handleResults()` — just add more geometric checks there.

## 5. Alembic migrations (implemented)

The backend now uses Alembic for schema management instead of `create_all()`.
`backend/alembic/versions/0001_initial_schema.py` is the hand-authored baseline
(matches `app/models.py` exactly), and `backend/entrypoint.sh` runs
`alembic upgrade head` automatically before starting the API in Docker. For local
(non-Docker) setup, run `alembic upgrade head` manually — see `docs/INSTALLATION.md`.

Going forward, schema changes should be made by editing `app/models.py` and then
running `alembic revision --autogenerate -m "..."` against a real running Postgres
instance, which will diff cleanly against this baseline.
