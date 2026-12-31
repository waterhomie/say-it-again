from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from hashlib import sha256
import logging
from threading import Lock
import time

from fastapi import APIRouter, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import Response

from ..core import config
from ..audio_services import (
    TTSProviderError,
    TTSResult,
    cached_speech,
    clean_tts_text,
    get_safe_tts_error_log_fields,
    get_tts_public_diagnostics,
    normalize_tts_provider_name,
)
from ..core.inflight import share_work
from ..core.rate_limit import client_key, enforce_rate_limit, record_hit
from ..core.scheduler import Busy
from ..engine import synthesize_speech, transcribe_audio
from ..core.measurements import measure
from ..local_transcription import RecordingTooLong
from ..schemas import TTSRequest, TranscriptionResponse


logger = logging.getLogger("examiner_victoria")
router = APIRouter(prefix="/api", tags=["audio"])
TTS_EXECUTOR = ThreadPoolExecutor(
    max_workers=config.TTS_MAX_CONCURRENCY,
    thread_name_prefix="victoria-tts",
)
TTS_PENDING: dict[tuple[str, str], tuple[str, Future[TTSResult]]] = {}
TTS_RATE_LIMIT_LOG: OrderedDict[str, deque[float]] = OrderedDict()
TTS_ADMISSION_LOCK = Lock()

TRANSCRIPTION_FAILURE_MESSAGE = (
    "Audio transcription is temporarily unavailable. Please switch to Text or try again."
)
TTS_USER_FALLBACK_MESSAGE = "Voice is temporarily unavailable. Continue with the text shown above."


def _log_tts_failure(error: Exception, duration_ms: int) -> None:
    error_fields = get_safe_tts_error_log_fields(error)
    tts_fields = get_tts_public_diagnostics()
    logger.warning(
        "TTS synthesis failed: error_code=%s error_message=%s request_id=%s "
        "provider=%s tts_duration_ms=%s model=%s voice=%s format=%s speed=%s",
        error_fields["error_code"],
        error_fields["error_message"],
        error_fields["request_id"],
        normalize_tts_provider_name(),
        duration_ms,
        tts_fields["tts_model"],
        tts_fields["tts_voice"],
        tts_fields["tts_format"],
        tts_fields["tts_speed"],
    )


def _reset_tts_admission_state_for_tests() -> None:
    with TTS_ADMISSION_LOCK:
        TTS_PENDING.clear()
        TTS_RATE_LIMIT_LOG.clear()


def _safe_tts_session_key(request_body: TTSRequest, request: Request) -> str:
    raw_session = request_body.session_id or request.headers.get("x-session-id") or ""
    safe_session = "".join(ch for ch in str(raw_session) if ch.isalnum() or ch in {"-", "_", ":"})
    if safe_session:
        return safe_session[:80]
    client_host = client_key(request)
    safe_host = "".join(ch for ch in str(client_host) if ch.isalnum() or ch in {"-", "_", ":", "."})
    return f"client:{safe_host[:80] or 'unknown'}"


async def _tts_job(session_key: str, text: str, *, prefetch: bool = False) -> tuple[Future[TTSResult] | None, str]:
    # IP limits cover all requests. Only new syntheses spend a session's quota.
    key = (normalize_tts_provider_name(), clean_tts_text(text))
    deadline = time.monotonic() + min(config.TTS_QUEUE_TIMEOUT_SECONDS, config.TTS_TIMEOUT_SECONDS)
    while True:
        with TTS_ADMISSION_LOCK:
            if key in TTS_PENDING:
                return TTS_PENDING[key][1], ""
            cached = cached_speech(key)
            if cached is not None:
                ready = Future()
                ready.set_result(cached)
                return ready, ""
            active = sum(owner == session_key for owner, _ in TTS_PENDING.values())
            if active >= config.TTS_MAX_CONCURRENCY_PER_SESSION:
                return None, "session_busy"
            if prefetch and len(TTS_PENDING) >= config.TTS_MAX_CONCURRENCY - 1:
                return None, "prefetch_skipped"
            if len(TTS_PENDING) < config.TTS_MAX_CONCURRENCY:
                # Leave the last synthesis for a learner actually pressing play.
                delay = record_hit(TTS_RATE_LIMIT_LOG, session_key, config.TTS_RATE_LIMIT_PER_MINUTE,
                                   reserve=1 if prefetch else 0)
                if delay:
                    if prefetch:
                        return None, "prefetch_skipped"
                    raise HTTPException(429, TTS_USER_FALLBACK_MESSAGE, headers={"Retry-After": str(delay)})
                if prefetch:
                    job = TTS_EXECUTOR.submit(synthesize_speech, text, prefetch=True)
                else:
                    job = TTS_EXECUTOR.submit(synthesize_speech, text)
                TTS_PENDING[key] = (session_key, job)
                break
        # A queued listener owns no slot and consumes no transcription thread.
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None, "queue_timeout"
        await asyncio.sleep(min(remaining, 0.05))

    def release(done):
        with TTS_ADMISSION_LOCK:
            if key in TTS_PENDING and TTS_PENDING[key][1] is done:
                del TTS_PENDING[key]

    # Register outside the lock. A cache hit may have finished synchronously.
    job.add_done_callback(release)
    return job, ""


def _transcribe_once(data: bytes, mime: str, caller: str) -> tuple[str, str | None, int]:
    # A retry can arrive while the preceding upload is still being recognised.
    # Hash off the event loop. Keep neither audio nor transcript after completion.
    digest = sha256(data)
    digest.update(("\0" + caller + "\0" + mime).encode())
    def recognise():
        with measure() as timing:
            text = transcribe_audio(data, mime)
        return text, timing.recognition, round(timing.queue_seconds * 1000)

    return share_work(("transcribe", digest.digest()), recognise)


@router.post("/transcribe", response_model=TranscriptionResponse)
async def transcribe(
    request: Request,
    file: UploadFile = File(...),
    content_type: str | None = Header(default=None),
) -> TranscriptionResponse:
    enforce_rate_limit(request)
    audio_bytes = await file.read(config.MAX_AUDIO_UPLOAD_BYTES + 1)
    if len(audio_bytes) < 1024:
        raise HTTPException(
            status_code=400,
            detail="Recording is too short or empty. Please tap again and answer in a complete sentence.",
        )
    if len(audio_bytes) > config.MAX_AUDIO_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=(
                "Audio file is too large. Please record a shorter answer "
                "or lower the upload limit with MAX_AUDIO_UPLOAD_MB."
            ),
        )
    mime_type = file.content_type or content_type or "audio/wav"
    started_at = time.perf_counter()
    try:
        text, recognition, queue_ms = await asyncio.wait_for(
            asyncio.to_thread(_transcribe_once, audio_bytes, mime_type, client_key(request)), timeout=75,
        )
    except RecordingTooLong:
        raise HTTPException(status_code=413, detail="Recording is too long. Please record a shorter answer.") from None
    except Busy:
        raise
    except TimeoutError:
        raise Busy("transcription_timeout") from None
    except Exception as error:
        logger.warning(
            "Audio transcription failed: size=%s error_type=%s stt_duration_ms=%s",
            len(audio_bytes), type(error).__name__, int((time.perf_counter() - started_at) * 1000),
        )
        raise HTTPException(status_code=502, detail=TRANSCRIPTION_FAILURE_MESSAGE) from None
    elapsed_ms = int((time.perf_counter() - started_at) * 1000)
    logger.info(
        "Audio transcription completed: size=%s mime=%s stt_duration_ms=%s",
        len(audio_bytes),
        mime_type,
        elapsed_ms,
    )
    return TranscriptionResponse(text=text, elapsed_ms=elapsed_ms, stt_duration_ms=elapsed_ms,
                                 recognition=recognition, queue_ms=queue_ms)


@router.post("/tts")
async def tts(request_body: TTSRequest, request: Request) -> Response:
    enforce_rate_limit(request)
    text = request_body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty.")
    if len(text) > config.TTS_MAX_TEXT_CHARS:
        raise HTTPException(
            status_code=413,
            detail="Voice playback text is too long. Please continue with the visible text.",
        )

    started_at = time.perf_counter()
    session_key = _safe_tts_session_key(request_body, request)
    job, admission_reason = await _tts_job(session_key, text, prefetch=request_body.prefetch)
    if job is None:
        if request_body.prefetch:
            # No synthesis started. A foreground listener may safely request it.
            return Response(status_code=204, headers={"Cache-Control": "no-store"})
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        admission_error = TTSProviderError(
            "TTS admission rejected",
            error_code=f"TTS_ADMISSION_{admission_reason.upper()}",
        )
        _log_tts_failure(admission_error, elapsed_ms)
        status_code = 429 if admission_reason == "session_busy" else 503
        raise HTTPException(status_code, TTS_USER_FALLBACK_MESSAGE, headers={"Retry-After": "1"})

    try:
        # One listener timing out must not cancel another listener's audio.
        future = asyncio.wrap_future(job)
        future.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        remaining = config.TTS_TIMEOUT_SECONDS - (time.perf_counter() - started_at)
        result = await asyncio.wait_for(asyncio.shield(future), timeout=max(0, remaining))
    except Busy as exc:
        if request_body.prefetch and exc.reason in {"queue_full", "queue_timeout"}:
            return Response(status_code=204, headers={"Cache-Control": "no-store"})
        raise
    except TimeoutError as error:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        timeout_error = TTSProviderError(
            "TTS request timed out",
            error_code="TTS_TIMEOUT",
        )
        _log_tts_failure(timeout_error, elapsed_ms)
        raise HTTPException(status_code=504, detail=TTS_USER_FALLBACK_MESSAGE) from error
    except Exception as error:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        _log_tts_failure(error, elapsed_ms)
        raise HTTPException(status_code=502, detail=TTS_USER_FALLBACK_MESSAGE) from error
    elapsed_ms = int((time.perf_counter() - started_at) * 1000)
    tts_fields = get_tts_public_diagnostics()
    logger.info(
        "TTS synthesis completed: provider=%s tts_duration_ms=%s request_id=%s "
        "model=%s voice=%s format=%s speed=%s",
        result.provider,
        elapsed_ms,
        result.request_id or "",
        tts_fields["tts_model"],
        tts_fields["tts_voice"],
        tts_fields["tts_format"],
        tts_fields["tts_speed"],
    )
    return Response(
        content=result.audio,
        media_type=result.content_type,
        headers={"X-TTS-Duration-Ms": str(elapsed_ms)},
    )
