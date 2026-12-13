from __future__ import annotations

import logging
import time
from concurrent.futures import Future
from hashlib import sha256
from threading import Lock

from fastapi import APIRouter, HTTPException, Request

from ..core.payload_limits import enforce_payload_limits
from ..core.rate_limit import enforce_rate_limit
from ..engine import process_answer_detailed
from ..retake_service import compare_attempts
from ..schemas import AnswerRequest, AnswerResponse, RetakeComparison, RetakeRequest


router = APIRouter(prefix="/api", tags=["answer"])
logger = logging.getLogger("uvicorn.error")
INVALID_ANSWER_MESSAGE = "No clear answer was detected. Please answer in words or try recording again."

# A refresh can resend the exact same session while its first request is still
# running. Share only in-flight work in this worker, never cache answer history.
_inflight: dict[bytes, Future[AnswerResponse]] = {}
_inflight_lock = Lock()


def answer_has_language_content(answer: str) -> bool:
    return any(character.isalpha() for character in answer)


@router.post("/retake", response_model=RetakeComparison)
def compare_retake(body: RetakeRequest, request: Request) -> RetakeComparison:
    enforce_rate_limit(request)
    for text in (body.first_answer, body.latest_answer):
        enforce_payload_limits(text, 0)
        if not answer_has_language_content(text):
            raise HTTPException(status_code=422, detail=INVALID_ANSWER_MESSAGE)
    if not body.question.strip() or body.first_answer.strip() == body.latest_answer.strip():
        raise HTTPException(status_code=422, detail="Provide a question and two different answers.")
    result = compare_attempts(body)
    if result is None:
        raise HTTPException(status_code=503, detail="Clara couldn't compare these answers.")
    return result


@router.post("/answer", response_model=AnswerResponse)
def answer_question(request_body: AnswerRequest, request: Request) -> AnswerResponse:
    enforce_rate_limit(request)
    answer = request_body.answer.strip()
    enforce_payload_limits(answer, len(request_body.session.messages))
    if not answer:
        raise HTTPException(status_code=400, detail="Answer cannot be empty.")
    if not answer_has_language_content(answer):
        raise HTTPException(status_code=422, detail=INVALID_ANSWER_MESSAGE)
    key = sha256(request_body.model_dump_json().encode()).digest()
    with _inflight_lock:
        pending = _inflight.get(key)
        if pending is None:
            future = _inflight[key] = Future()
    if pending is not None:
        return pending.result()
    try:
        result = _process_answer(request_body, answer)
        future.set_result(result)
        return result
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _inflight_lock:
            _inflight.pop(key, None)


def _process_answer(request_body: AnswerRequest, answer: str) -> AnswerResponse:
    started_at = time.perf_counter()
    result = process_answer_detailed(
        request_body.session,
        answer,
        source=request_body.source,
        duration=request_body.duration,
    )
    session = result.session
    elapsed_ms = int((time.perf_counter() - started_at) * 1000)
    logger.info(
        "Answer processed: phase=%s source=%s answer_stage_duration_ms=%s messages=%s",
        request_body.session.phase,
        request_body.source,
        elapsed_ms,
        len(session.messages),
    )
    return AnswerResponse(
        session=session,
        assistant_message=result.assistant_message,
        spoken_text=result.spoken_text,
        start_prep_timer=result.start_prep_timer,
        feedback=result.feedback,
        answered_question=result.answered_question,
        answered_phase=result.answered_phase,
        llm_duration_ms=elapsed_ms,
        total_duration_ms=elapsed_ms,
    )
