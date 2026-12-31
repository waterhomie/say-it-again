from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .ai_provider import get_client
from .core import config
from .core.overload import RequestCapacity, handle_busy
from .core.payload_limits import enforce_payload_limits
from .core.rate_limit import REQUEST_LOG, enforce_rate_limit
from .core.scheduler import Busy
from .local_transcription import local_model
from . import meaning_model
from .routes import answer, audio, coach, health, report, sessions, telemetry


FRONTEND_DIST = config.FRONTEND_DIST
MAX_AUDIO_UPLOAD_BYTES = config.MAX_AUDIO_UPLOAD_BYTES
RATE_LIMIT_PER_MINUTE = config.RATE_LIMIT_PER_MINUTE
MAX_ANSWER_CHARS = config.MAX_ANSWER_CHARS
MAX_SESSION_MESSAGES = config.MAX_SESSION_MESSAGES
MAX_TTS_CHARS = config.MAX_TTS_CHARS
get_cors_origins = config.get_cors_origins


def frontend_dist_is_available() -> bool:
    return FRONTEND_DIST.exists() and (FRONTEND_DIST / "index.html").exists()


def configure_frontend(app: FastAPI) -> None:
    if not frontend_dist_is_available():
        return

    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="frontend-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found.")
        requested_path = (FRONTEND_DIST / full_path).resolve()
        dist_root = FRONTEND_DIST.resolve()
        if requested_path.is_file() and dist_root in requested_path.parents:
            return FileResponse(requested_path)
        return FileResponse(FRONTEND_DIST / "index.html")


def _warmup():
    # Construct local resources only. No provider calls, downloads or recordings.
    tasks = [meaning_model.warmup]
    if config.API_KEY:
        tasks.append(get_client)
    if config.STT_BASE_URL and config.remote_stt_configured():
        tasks.append(lambda: get_client(transcription=True))
    if config.LOCAL_WHISPER_DIR:
        tasks.append(lambda: local_model(config.LOCAL_WHISPER_DIR))
    for prepare in tasks:
        try:
            prepare()
        except Exception as error:
            logging.getLogger("uvicorn.error").warning("Warm-up unavailable error_type=%s", type(error).__name__)


async def _expire_retries():
    from .core.answer_retry import purge
    try:
        while True:
            await asyncio.sleep(5)
            purge()
    finally:
        purge(all_packets=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    warmup = asyncio.create_task(asyncio.to_thread(_warmup))
    cleanup = asyncio.create_task(_expire_retries())
    try:
        yield
    finally:
        cleanup.cancel()
        await asyncio.gather(warmup, cleanup, return_exceptions=True)


def create_app() -> FastAPI:
    app = FastAPI(
        lifespan=lifespan,
        title="Examiner Victoria API",
        version="0.1.0",
        description="Python API backend for the React/iOS-style IELTS speaking coach.",
    )

    app.add_exception_handler(Busy, handle_busy)
    app.add_middleware(RequestCapacity)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.get_cors_origins(),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Retry-After"],
    )

    app.include_router(health.router)
    app.include_router(sessions.router)
    app.include_router(answer.router)
    app.include_router(coach.router)
    app.include_router(audio.router)
    app.include_router(report.router)
    app.include_router(telemetry.router)
    configure_frontend(app)
    return app


app = create_app()
