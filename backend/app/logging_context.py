"""Request-ID log correlation.

Before this, every log line looked like `INFO | mock_interview_system | ...`
with no way to tell which lines belong to the same HTTP request -- on a busy
server, two concurrent requests' log lines interleave with no way to
separate them. This gives every request a short UUID (set by the middleware
in app.main), stashes it in a contextvar, and a logging.Filter injects it
into every log record's `request_id` field so it shows up in every line
emitted while handling that request, from any module, without threading a
parameter through every function call.
"""
from __future__ import annotations

import contextvars
import logging
import uuid

_request_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")


def new_request_id() -> str:
    """Generate and install a new request id for the current context, returning it."""
    request_id = uuid.uuid4().hex[:12]
    _request_id_ctx.set(request_id)
    return request_id


def current_request_id() -> str:
    return _request_id_ctx.get()


class RequestIdLogFilter(logging.Filter):
    """Attach the current request's id to every LogRecord as `request_id`.

    Outside of a request (startup, the background reminder worker) this is
    just "-", which is why the default above is a placeholder rather than
    None -- the log format string always has a request_id field to print.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id_ctx.get()
        return True
