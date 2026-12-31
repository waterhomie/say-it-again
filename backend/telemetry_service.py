"""Bounded, process-local diagnostics. Accept metrics and known categories only."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from math import ceil
from statistics import mean, median
from threading import Lock
import time
from typing import Any

from .core import config

MAX_TELEMETRY_EVENTS = config.TELEMETRY_MAX_EVENTS
MAX_RECENT_EVENTS = 40
TELEMETRY_EVENTS: deque[dict[str, Any]] = deque(maxlen=MAX_TELEMETRY_EVENTS)
_lock = Lock()

_EVENTS = {"answer", "answer-error", "answer_flow", "transcription", "tts", "tts-error",
           "frontend-error", "report", "coach-turn", "coach-help", "coach-note", "retake"}
_TOTALS = ("total_duration_ms", "durationMs", "totalMs", "serverTotalMs", "serverElapsedMs",
           "elapsedMs", "server_total_ms", "stt_duration_ms", "tts_duration_ms", "llm_duration_ms")
_TIMINGS = (*_TOTALS, "queue_ms", "first_feedback_ms", "complete_feedback_ms")
_NUMBERS = {*_TIMINGS, "answerDuration", "duration", "model_calls", "chars", "bytes", "blobSize",
            "line", "column", "status"}
_FLAGS = {"online", "retry", "replayed", "correction_proposed", "correction_shown"}
_CATEGORIES = {
    "surface": {"desktop", "mobile"},
    "source": {"text", "audio", "start", "browser", "server", "server-retry", "cache"},
    "phase": {"identity", "part1", "part2_long", "part2_followup", "part3"},
    "outcome": {"success", "failed", "cancelled"},
    "kind": {"window-error", "unhandled-rejection", "http", "network", "mic", "silent", "offline",
             "incomplete_transcript", "timeout", "connection", "submission_interrupted", "rate_limit",
             "cancelled", "generic", "queue_full", "queue_timeout", "upstream_busy", "upstream_timeout",
             "feedback_unavailable"},
    "stage": {"recording-started", "recorder-fallback", "recording-clearly-silent", "browser-transcript-rejected",
              "transcription-completed", "transcription-failed", "transcription-cancelled"},
    "recorderType": {"media", "wav", "unknown"},
    "recognition": {"local", "remote", "browser"},
    "natural_proposal": {"provided", "unchanged", "missing", "minimal_only", "already_natural"},
    "natural_selection": {"shown", "not_provided", "unchanged", "answer_kind", "model_not_grounded",
                          "disabled", "grounding_guard", "style_recovery", "repair_paraphrase",
                          "sentence_fallback", "minimal_fallback", "frequency_fallback", "phrase_fallback"},
    "natural_guard": {"missing", "unchanged", "internal_marker", "length", "predicate", "numbers",
                      "qualifiers", "empty", "content_order", "content_roots", "stance_boundary",
                      "repeated_connector", "unverified_name", "residual_error"},
    "natural_status": {"shown", "already_natural", "not_provided", "withheld", "disabled", "unavailable"},
    "natural_display": {"available", "absent"},
    "natural_form": {"primary", "adapted", "absent"},
}


def _safe_details(details: dict[str, Any]) -> dict[str, Any]:
    safe = {}
    for key, value in details.items():
        if key in _FLAGS and isinstance(value, bool):
            safe[key] = value
        elif key in _NUMBERS and type(value) in (int, float) and 0 <= value <= 100_000_000:
            safe[key] = value
        elif key in _CATEGORIES and isinstance(value, str) and value in _CATEGORIES[key]:
            safe[key] = value
    return safe


def record_telemetry_event(event: str, details: dict[str, Any]) -> None:
    if event in _EVENTS:
        _append(event, details)


def _append(event, details):
    item = {"at": int(time.time()), "event": event, "details": _safe_details(details)}
    with _lock:
        TELEMETRY_EVENTS.append(item)


def record_answer_processing(timing, phase, source, elapsed_ms, *, feedback=None, error=None):
    # Server decisions still count when the browser disconnects. A client
    # cannot inject events into this group via the public telemetry endpoint.
    if feedback and feedback.coaching and not feedback.available:
        error = "feedback_unavailable"
    _append("answer-server", {
        "phase": phase, "source": source, "total_duration_ms": elapsed_ms,
        "outcome": "failed" if error else "success", "kind": error,
        "queue_ms": round(timing.queue_seconds * 1000), "model_calls": timing.model_calls,
        "llm_duration_ms": round(timing.model_seconds * 1000) if timing.model_calls else None,
        "natural_proposal": timing.proposal, "natural_selection": timing.selection,
        "natural_guard": timing.guard, "natural_form": timing.natural_form,
        "natural_status": feedback.natural_status if feedback else None,
        "correction_proposed": timing.correction_proposed,
        "correction_shown": bool(feedback.correction or any(edit.category == "correction" for edit in feedback.edits))
        if feedback and feedback.available and feedback.coaching else None,
    })


def _stats(values):
    ordered = sorted(values)
    if not ordered:
        return {}
    return {"count": len(ordered), "avg_ms": round(mean(ordered)),
            "median_ms": round(median(ordered)), "p95_ms": round(ordered[ceil(len(ordered) * 0.95) - 1])}


def _summarize(rows):
    # Keep the original duration fields for older clients. Stage percentiles
    # never mix fresh inference with replay, failures or cancelled requests.
    totals = [next(row[k] for k in _TOTALS if k in row) for row in rows if any(k in row for k in _TOTALS)]
    fresh = [row for row in rows if not row.get("replayed") and row.get("outcome", "success") == "success"]
    timings = {key: stats for key in _TIMINGS if (stats := _stats(row[key] for row in fresh if key in row))}
    counts = {}
    for key in (*_CATEGORIES, "status", "retry", "replayed", "correction_proposed", "correction_shown"):
        items = fresh if key.startswith("natural_") else rows
        counter = Counter(str(row[key]) for row in items if key in row)
        if counter:
            counts[key] = dict(counter)
    return {**_stats(totals), "count": len(rows), "timings": timings, "counts": counts}


def get_telemetry_summary() -> dict[str, Any]:
    with _lock:
        events = list(TELEMETRY_EVENTS)
    grouped = defaultdict(list)
    for event in events:
        grouped[event["event"]].append(event["details"])
    return {
        "total_events": len(events),
        "max_events": MAX_TELEMETRY_EVENTS,
        "by_event": {name: _summarize(rows) for name, rows in sorted(grouped.items())},
        "recent": events[-MAX_RECENT_EVENTS:],
    }
