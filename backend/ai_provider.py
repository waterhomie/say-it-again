from __future__ import annotations

import logging
import time

import threading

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


# Interactive answers have a 90 s client deadline. Allow a slower correction
# but fall back to the question bank sooner for optional follow-ups.
ANSWER_TIMEOUTS = {"feedback": 60, "part3_followup": 20, "question_rephrase": 20, "retake": 45}


def call_model(messages: list[dict[str, str]], *, operation: str = "unspecified") -> str:
    started_at = time.perf_counter()
    try:
        client = get_client()
        timeout = LLM_TIMEOUT_SECONDS
        if operation in ANSWER_TIMEOUTS:
            limit = ANSWER_TIMEOUTS[operation]
            timeout = min(timeout, limit) if timeout > 0 else limit
            # Retrying here can outlive the user's request. Use a per-call
            # client view so reports, speech and transcription are unchanged.
            client = client.with_options(max_retries=0)
        options = {"timeout": timeout} if timeout > 0 else {}
        response = client.chat.completions.create(model=MODEL, messages=messages, **options)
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
    return response.choices[0].message.content.strip()
