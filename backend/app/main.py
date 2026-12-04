import asyncio
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.config import settings
from app.database import SessionLocal
from app.logging_context import RequestIdLogFilter, new_request_id
from app.rate_limit import limiter
from app.routers import auth, interview, reports, dashboard, questions, audio, platform, advanced_integrity

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)-28s | req=%(request_id)s | %(message)s",
)
# Every handler needs this filter (not just this module's logger) so that
# request_id shows up on log lines from any module -- services, routers,
# the reminder worker -- without each of them having to know about it.
for _handler in logging.getLogger().handlers:
    _handler.addFilter(RequestIdLogFilter())
logger = logging.getLogger("mock_interview_system")

# Schema is managed by Alembic migrations (see backend/alembic/), not
# Base.metadata.create_all(). Run `alembic upgrade head` before starting the
# app -- the Docker image's entrypoint does this automatically; for local
# dev see docs/INSTALLATION.md.

app = FastAPI(
    title="AI Mock Interview System",
    description="Voice-based AI mock interview platform for Machine Learning Engineer campus placements.",
    version="1.0.0",
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    request_id = new_request_id()
    logger.info(f"{request.method} {request.url.path}")
    response = await call_next(request)
    logger.info(f"{request.method} {request.url.path} -> {response.status_code}")
    # Echoed back to the client too, so a candidate/recruiter bug report that
    # includes this header can be grepped straight out of the server logs.
    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Unhandled error on {request.url.path}: {exc}")
    return JSONResponse(status_code=500, content={"detail": "Internal server error. Please try again."})


app.include_router(auth.router)
app.include_router(interview.router)
app.include_router(reports.router)
app.include_router(dashboard.router)
app.include_router(questions.router)
app.include_router(audio.router)
app.include_router(platform.router)
app.include_router(advanced_integrity.router)


async def _reminder_worker() -> None:
    """Process due email reminders without blocking API requests."""
    from app.services.reminder_service import process_due_reminders
    while True:
        try:
            db = SessionLocal()
            try:
                result = await asyncio.to_thread(process_due_reminders, db)
                if result.get("attempted"):
                    logger.info("Reminder worker: %s", result)
                from app.services.reminder_service import process_finished_interviews
                swept = await asyncio.to_thread(process_finished_interviews, db)
                if swept.get("finalized") or swept.get("retried"):
                    logger.info("Result-email sweep: %s", swept)
            finally:
                db.close()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Reminder worker failed")
        await asyncio.sleep(max(15, settings.EMAIL_REMINDER_POLL_SECONDS))


@app.on_event("startup")
async def start_reminder_worker():
    if settings.EMAIL_REMINDERS_ENABLED:
        app.state.reminder_task = asyncio.create_task(_reminder_worker())


@app.on_event("shutdown")
async def stop_reminder_worker():
    task = getattr(app.state, "reminder_task", None)
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@app.get("/")
def root():
    return {"status": "ok", "service": "AI Mock Interview System API"}


@app.get("/health")
def health():
    return {"status": "healthy"}
