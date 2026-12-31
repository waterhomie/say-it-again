from __future__ import annotations

from collections.abc import Callable
import logging
import re
import threading
import time

from .core import config
from .core.scheduler import Busy, provider_jobs
from .core.config import (
    API_KEY,
    BASE_URL,
    LLM_TIMEOUT_SECONDS,
    MODEL,
    TRANSCRIPTION_MODEL,
    TTS_CACHE_MAX_ITEMS,
    get_runtime_config_summary,
)


logger = logging.getLogger("uvicorn.error")


_CLIENT = None
_STT_CLIENT = None
_CLIENT_LOCK = threading.Lock()


def _new_client(key, base):
    import httpx
    from openai import OpenAI

    # Keep a bounded set of connections across a learner's typing or speaking
    # pause. The HTTP transport closes stale sockets. No background requests.
    slots = config.AI_MAX_CONCURRENCY
    limits = httpx.Limits(max_connections=slots, max_keepalive_connections=slots, keepalive_expiry=60)
    transport = httpx.Client(limits=limits, follow_redirects=True)
    try:
        client = OpenAI(api_key=key, base_url=base, http_client=transport)
        # Resolve lazy SDK modules before parallel calls can race their imports.
        _ = client.chat.completions, client.audio.transcriptions, client.audio.speech
    except Exception:
        transport.close()
        raise
    return client


def get_client(*, transcription: bool = False):
    """Pool connections per channel. A partial override must never mix credentials."""
    global _CLIENT, _STT_CLIENT
    if transcription and (config.STT_API_KEY or config.STT_BASE_URL):
        if not config.remote_stt_configured():
            raise RuntimeError("Incomplete speech provider configuration.")
        if _STT_CLIENT is None:
            with _CLIENT_LOCK:
                if _STT_CLIENT is None:
                    _STT_CLIENT = _new_client(config.STT_API_KEY, config.STT_BASE_URL)
        return _STT_CLIENT
    if not API_KEY:
        raise RuntimeError("Missing API_KEY environment variable.")
    if _CLIENT is None:
        with _CLIENT_LOCK:
            if _CLIENT is None:
                _CLIENT = _new_client(API_KEY, BASE_URL)
    return _CLIENT


# Leave time for the local fallback before the 60 s recap or 90 s answer deadline.
OPERATION_TIMEOUTS = {
    "feedback": 60, "part3_followup": 20, "question_rephrase": 20, "retake": 45,
    "report": 50,
    "coach_turn": 10, "coach_help": 10, "coach_note": 18,
}


class IncompleteFeedback(RuntimeError):
    """A partial completion cannot be used for the final review."""


def _read_feedback(stream, on_prefix: Callable[[str], bool], deadline: float) -> str:
    """Offer only terminated lines to the local checker. Always retain all text."""
    pieces = []
    watching = True
    with stream as chunks:
        for chunk in chunks:
            if time.perf_counter() >= deadline:
                raise TimeoutError("Feedback stream exceeded its deadline")
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            content = choice.delta.content or ""
            pieces.append(content)
            if choice.finish_reason is not None:
                result = "".join(pieces).strip()
                if choice.finish_reason != "stop" or not result:
                    raise IncompleteFeedback("Feedback did not finish normally")
                return result
            if watching and "\n" in content:
                prefix = "".join(pieces).rsplit("\n", 1)[0]
                try:
                    watching = len(prefix) <= 8192 and not on_prefix(prefix)
                except Exception:
                    # A disconnected observer must not spoil shared work.
                    watching = False
                    logger.warning("Feedback preview skipped")
    raise IncompleteFeedback("Feedback stream closed before completion")


def _stream_unsupported(exc: Exception) -> bool:
    # Only an explicit rejection before any generation justifies a second POST.
    if getattr(exc, "status_code", None) not in (400, 422, 501):
        return False
    body = getattr(exc, "body", None)
    if not isinstance(body, dict):
        return False
    detail = body.get("error", body)
    if not isinstance(detail, dict):
        return False
    message = str(detail.get("message", "")).lower()
    targets_stream = (detail.get("param") == "stream" or
                      (not detail.get("param") and re.search(r"\bstream(?:ing)?\b", message)))
    return bool(targets_stream) and (
        detail.get("code") == "unsupported_parameter"
        or any(term in message for term in ("unsupported", "not supported", "does not support"))
    )


def call_model(
    messages: list[dict[str, str]], *, operation: str = "unspecified",
    on_prefix: Callable[[str], bool] | None = None,
) -> str:
    started_at = time.perf_counter()
    try:
        limit = OPERATION_TIMEOUTS.get(operation, 60)
        timeout = min(LLM_TIMEOUT_SECONDS, limit) if LLM_TIMEOUT_SECONDS > 0 else limit
        result = provider_jobs.run(
            operation,
            lambda remaining: _complete(messages, operation, on_prefix, remaining),
            timeout,
        )
    except Exception as exc:
        duration_ms = int((time.perf_counter() - started_at) * 1000)
        logger.warning(
            "LLM call failed: operation=%s duration_ms=%s error_type=%s",
            operation,
            duration_ms,
            type(exc).__name__,
        )
        busy = Busy.from_provider(exc)
        if busy is not None:
            raise busy from None
        raise
    duration_ms = int((time.perf_counter() - started_at) * 1000)
    logger.info("LLM call completed: operation=%s duration_ms=%s", operation, duration_ms)
    return result


def _complete(messages, operation, on_prefix, timeout):
    deadline = time.perf_counter() + timeout
    create = get_client().with_options(max_retries=0).chat.completions.create
    if operation == "feedback" and on_prefix is not None:
        try:
            stream = create(model=MODEL, messages=messages, stream=True, timeout=timeout)
        except Exception as exc:
            timeout = deadline - time.perf_counter()
            if timeout <= 0 or not _stream_unsupported(exc):
                raise
            logger.info("Feedback streaming unsupported, using standard completion")
        else:
            return _read_feedback(stream, on_prefix, deadline)
    return create(model=MODEL, messages=messages, timeout=timeout).choices[0].message.content.strip()
