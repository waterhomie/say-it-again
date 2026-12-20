from __future__ import annotations

from collections.abc import Callable
import logging
import re
import threading
import time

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
_CLIENT_LOCK = threading.Lock()


def get_client():
    """Return a process-wide OpenAI-compatible client.

    V4: the client is created once and reused so HTTP connections are pooled
    (previously a new client was built for every call). Configuration, model and
    retry policy can be scoped to a call without modifying the shared client.
    """
    global _CLIENT
    if not API_KEY:
        raise RuntimeError("Missing API_KEY environment variable.")
    if _CLIENT is None:
        with _CLIENT_LOCK:
            if _CLIENT is None:
                from openai import OpenAI

                _CLIENT = OpenAI(api_key=API_KEY, base_url=BASE_URL)
    return _CLIENT


# Leave time for the local fallback before the 60 s recap or 90 s answer deadline.
OPERATION_TIMEOUTS = {
    "feedback": 60, "part3_followup": 20, "question_rephrase": 20, "retake": 45,
    "report": 50,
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
        client = get_client()
        timeout = LLM_TIMEOUT_SECONDS
        if operation in OPERATION_TIMEOUTS:
            limit = OPERATION_TIMEOUTS[operation]
            timeout = min(timeout, limit) if timeout > 0 else limit
            # Retrying here can outlive the user's request. Use a per-call
            # client view so speech and transcription are unchanged.
            client = client.with_options(max_retries=0)
        options = {"timeout": timeout} if timeout > 0 else {}
        create = client.chat.completions.create
        if operation == "feedback" and on_prefix is not None:
            deadline = started_at + timeout
            try:
                stream = create(model=MODEL, messages=messages, stream=True, **options)
            except Exception as exc:
                remaining = deadline - time.perf_counter()
                if remaining <= 0 or not _stream_unsupported(exc):
                    raise
                logger.info("Feedback streaming unsupported, using standard completion")
                result = create(model=MODEL, messages=messages, timeout=remaining).choices[0].message.content.strip()
            else:
                result = _read_feedback(stream, on_prefix, deadline)
        else:
            result = create(model=MODEL, messages=messages, **options).choices[0].message.content.strip()
    except Exception as exc:
        duration_ms = int((time.perf_counter() - started_at) * 1000)
        logger.warning(
            "LLM call failed: operation=%s duration_ms=%s error_type=%s",
            operation,
            duration_ms,
            type(exc).__name__,
        )
        raise
    duration_ms = int((time.perf_counter() - started_at) * 1000)
    logger.info("LLM call completed: operation=%s duration_ms=%s", operation, duration_ms)
    return result
