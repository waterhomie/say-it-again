from __future__ import annotations

import asyncio
import logging
import re
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from ..core import config
from ..core.answer_retry import deliver_once
from ..core.inflight import share_pending
from ..core.measurements import measure
from ..core.payload_limits import enforce_payload_limits
from ..core.rate_limit import client_key, enforce_rate_limit
from ..core.scheduler import Busy
from ..engine import process_answer_detailed
from ..feedback_preview import preview_observer
from ..quick_check import quick_check
from ..retake_service import compare_attempts
from ..telemetry_service import record_answer_processing
from ..schemas import AnswerFeedback, AnswerRequest, AnswerResponse, RetakeComparison, RetakeRequest


router = APIRouter(prefix="/api", tags=["answer"])
logger = logging.getLogger("uvicorn.error")
INVALID_ANSWER_MESSAGE = "No clear answer was detected. Please answer in words or try recording again."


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
    # Unlike an answer or report, a comparison has no session ID.
    result = share_pending(body, lambda: compare_attempts(body), scope=client_key(request))
    if result is None:
        raise HTTPException(status_code=503, detail="Clara couldn't compare these answers.")
    return result


@router.post("/answer", response_model=AnswerResponse)
def answer_question(request_body: AnswerRequest, request: Request) -> AnswerResponse | StreamingResponse:
    enforce_rate_limit(request)
    answer = request_body.answer.strip()
    enforce_payload_limits(answer, len(request_body.session.messages))
    if not answer:
        raise HTTPException(status_code=400, detail="Answer cannot be empty.")
    if not answer_has_language_content(answer):
        raise HTTPException(status_code=422, detail=INVALID_ANSWER_MESSAGE)
    session = request_body.session
    token = request.headers.get("x-submission-id", "") if request is not None else ""
    if token and not re.fullmatch(r"[0-9a-f]{64}", token):
        raise HTTPException(status_code=400, detail="Invalid submission ID.")
    key = bytes.fromhex(token) if token else None
    if (session.practice_mode and session.phase in {"part1", "part2_long", "part2_followup", "part3"}
            and request is not None
            and request.headers.get("accept") == "application/x-ndjson"):
        return StreamingResponse(
            _stream_answer(request_body, answer, key), media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
        )
    return _shared_answer(request_body, answer, key=key)


async def _stream_answer(body: AnswerRequest, answer: str, key=None):
    """Only the final line can advance the session. Old clients still get ordinary JSON."""
    loop = asyncio.get_running_loop()
    events = asyncio.Queue()
    started = time.perf_counter()

    def publish(review: AnswerFeedback, partial: bool = False):
        loop.call_soon_threadsafe(events.put_nowait, (partial, review))

    hint = quick_check(body, answer)
    observer = None
    if config.FEEDBACK_STREAMING and not hint:
        observer = preview_observer(body, answer, lambda review: publish(review, partial=True))

    async def finish():
        try:
            result = await run_in_threadpool(_shared_answer, body, answer, publish, observer, key)
        except Busy as exc:
            result = exc
        except Exception:
            logger.error("Practice answer could not finish")
            result = None
        events.put_nowait((False, result))

    work = asyncio.create_task(finish())
    try:
        if hint:
            yield '{"partial":true,"review":' + hint.model_dump_json() + '}\n'
        while True:
            partial, event = await events.get()
            if not isinstance(event, AnswerFeedback):
                break
            if work.done():
                continue  # The final result is already queued.
            logger.info("Practice review ready: partial=%s duration_ms=%d",
                        partial, (time.perf_counter() - started) * 1000)
            label = '{"partial":true,"review":' if partial else '{"review":'
            yield label + event.model_dump_json() + '}\n'
        # A transport failure is retryable even when the first chunk never
        # arrived. A clarification has no coaching and remains a valid turn.
        if isinstance(event, Busy):
            # Headers are already sent. A busy response is never a final turn.
            yield '{"error":"busy","retry_after":%d}\n' % event.retry_after
        elif event is None or (event.feedback and event.feedback.coaching and not event.feedback.available):
            yield '{"error":"answer_failed"}\n'
        else:
            yield '{"answer":' + event.model_dump_json() + '}\n'
    finally:
        await work


def _shared_answer(request_body: AnswerRequest, answer: str, on_review=None, on_prefix=None, key=None) -> AnswerResponse:
    def process():
        return _process_answer(request_body, answer, on_review, on_prefix)

    if key is not None:
        return deliver_once(request_body, key, process)
    return share_pending(request_body, process)


def _process_answer(request_body: AnswerRequest, answer: str, on_review=None, on_prefix=None) -> AnswerResponse:
    started_at = time.perf_counter()
    phase = request_body.session.phase
    with measure() as timing:
        try:
            result = process_answer_detailed(
                request_body.session,
                answer,
                source=request_body.source,
                duration=request_body.duration,
                on_review=on_review,
                on_prefix=on_prefix,
            )
        except Exception as exc:
            record_answer_processing(timing, phase, request_body.source,
                                     round((time.perf_counter() - started_at) * 1000),
                                     error=exc.reason if isinstance(exc, Busy) else "generic")
            raise
    session = result.session
    elapsed_ms = int((time.perf_counter() - started_at) * 1000)
    record_answer_processing(timing, phase, request_body.source, elapsed_ms, feedback=result.feedback)
    logger.info(
        "Answer processed: phase=%s source=%s answer_stage_duration_ms=%s messages=%s",
        result.answered_phase,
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
        llm_duration_ms=round(timing.model_seconds * 1000),
        queue_ms=round(timing.queue_seconds * 1000),
        model_calls=timing.model_calls,
        natural_proposal=timing.proposal,
        natural_selection=timing.selection,
        natural_guard=timing.guard,
        total_duration_ms=elapsed_ms,
    )
