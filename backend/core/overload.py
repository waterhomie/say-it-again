"""Reject excess work before parsing uploads or occupying a FastAPI worker."""

from threading import BoundedSemaphore

from fastapi.responses import JSONResponse

from . import config
from .scheduler import Busy


def busy_response(seconds: int = 2) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={"detail": "Clara is busy. Please try again in a moment."},
        headers={"Retry-After": str(seconds), "Cache-Control": "no-store"},
    )


async def handle_busy(_request, exc: Busy) -> JSONResponse:
    return busy_response(exc.retry_after)


class RequestCapacity:
    """Bound listeners separately. Identical requests can share one provider call."""

    def __init__(self, app):
        self.app = app
        # Leave room for retries joining existing work and for real-time traffic.
        total = config.AI_MAX_CONCURRENCY + config.AI_MAX_QUEUED + 6
        self.requests = BoundedSemaphore(total)
        self.uploads = BoundedSemaphore(min(6, total))

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] in {
            "/api/telemetry", "/api/sessions",
        }:
            return await self.app(scope, receive, send)

        upload = scope["path"] == "/api/transcribe"
        if upload and not self.uploads.acquire(blocking=False):
            return await busy_response()(scope, receive, send)
        try:
            if not self.requests.acquire(blocking=False):
                return await busy_response()(scope, receive, send)
            try:
                return await self.app(scope, receive, send)
            finally:
                self.requests.release()
        finally:
            if upload:
                self.uploads.release()
