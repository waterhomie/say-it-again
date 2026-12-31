"""Bound actual upstream calls inside one process, after request deduplication.

All callers are synchronous workers. Never wait for a slot on the ASGI event loop.
"""

from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from enum import IntEnum
import logging
from math import ceil
from threading import Condition
from time import monotonic
from typing import TypeVar

from . import config
from .measurements import current, timed_model_call


T = TypeVar("T")
logger = logging.getLogger("uvicorn.error")


class Busy(RuntimeError):
    """A retryable failure. Only internal reason codes, never provider messages."""

    def __init__(self, reason: str, retry_after: int = 2):
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after

    @classmethod
    def from_provider(cls, exc: Exception) -> "Busy | None":
        """Keep only a bounded retry delay. Never pass SDK error details to a client."""
        if getattr(exc, "status_code", None) not in (429, 503):
            return None
        headers = getattr(getattr(exc, "response", None), "headers", None) or {}
        try:
            seconds = int(headers.get("retry-after", 2))
        except (TypeError, ValueError):
            seconds = 2
        return cls("upstream_busy", max(1, min(seconds, 60)))


class Priority(IntEnum):
    LIVE = 0
    PRACTICE = 1
    BACKGROUND = 2


def priority_for(operation: str) -> Priority:
    if operation in {"coach_turn", "coach_help", "transcribe", "tts"}:
        return Priority.LIVE
    if operation in {"report", "coach_note", "prefetch"}:
        return Priority.BACKGROUND
    return Priority.PRACTICE


@dataclass(eq=False)
class _Ticket:
    priority: Priority
    arrived: float
    expires: float
    model: bool


class _ModelWindow:
    """State is protected by the scheduler condition. Speech has its own recovery."""

    def __init__(self, maximum: int):
        self.maximum = self.limit = maximum
        self.pause_until = self.recover_after = 0.0
        self.successes = 0

    def overload(self, now: float, retry_after: int = 0) -> None:
        # One burst of simultaneous failures should cause one reduction.
        if now >= self.recover_after:
            self.limit = max(1, (self.limit + 1) // 2)
        self.pause_until = max(self.pause_until, now + retry_after)
        self.recover_after = max(self.pause_until, now + 10)
        self.successes = 0

    def success(self, started: float) -> None:
        if self.limit == self.maximum or started < self.recover_after:
            return
        self.successes += 1
        if self.successes >= self.limit:
            self.limit += 1
            self.successes = 0


class Scheduler:
    def __init__(self, limit: int, max_queued: int, queue_seconds: float, reserve: int = 1):
        self.limit = max(1, limit)
        self.max_queued = max(0, max_queued)
        self.queue_seconds = queue_seconds
        self.reserve = min(self.limit - 1, max(0, reserve))
        self._pool = ThreadPoolExecutor(max_workers=self.limit, thread_name_prefix="provider")
        self._changed = Condition()
        self._waiting: list[_Ticket] = []
        self._active = Counter()
        self._active_models = Counter()
        self._metrics = Counter()
        self._model = _ModelWindow(self.limit)

    def snapshot(self) -> dict[str, int]:
        with self._changed:
            return dict(self._metrics, active=sum(self._active.values()), waiting=len(self._waiting),
                        model_limit=self._model.limit)

    def _eligible(self, ticket: _Ticket, now: float) -> bool:
        # The global transport cap covers speech too. Only language requests
        # consume the smaller recovery window after model throttling.
        models = sum(self._active_models.values())
        if ticket.model and (now < self._model.pause_until or models >= self._model.limit):
            return False
        priority = ticket.priority
        active = sum(self._active.values())
        if active >= self.limit:
            return False
        if priority == Priority.LIVE:
            return True
        if active - self._active[Priority.LIVE] >= self.limit - self.reserve:
            return False
        if ticket.model and models - self._active_models[Priority.LIVE] >= max(1, self._model.limit - self.reserve):
            return False
        # A long batch of reports cannot fill all the practice slots.
        limit = self._model.limit if ticket.model else self.limit
        return priority != Priority.BACKGROUND or self._active[priority] < min(3, max(1, limit // 2))

    def _next(self, now: float) -> _Ticket | None:
        # FIFO per priority. Limit the advantage of newer, higher-priority
        # work to at most two seconds per level.
        return min(
            (t for t in self._waiting if t.expires > now and self._eligible(t, now)),
            key=lambda t: t.arrived + t.priority * min(2.0, self.queue_seconds / 3),
            default=None,
        )

    def _admit(self, ticket: _Ticket, *, speculative: bool) -> float:
        with self._changed:
            self._waiting.append(ticket)
            queued = False
            try:
                while True:
                    now = monotonic()
                    if ticket.model and now < self._model.pause_until:
                        self._metrics["paused"] += 1
                        raise Busy("upstream_busy", ceil(self._model.pause_until - now))
                    if now >= ticket.expires:
                        self._metrics["expired"] += 1
                        raise Busy("queue_timeout")
                    if self._next(now) is ticket:
                        self._active[ticket.priority] += 1
                        if ticket.model:
                            self._active_models[ticket.priority] += 1
                        self._metrics["started"] += 1
                        self._metrics["peak"] = max(self._metrics["peak"], sum(self._active.values()))
                        delay = now - ticket.arrived if queued else 0.0
                        self._metrics["queue_ms"] += round(delay * 1000)
                        return delay
                    if not queued:
                        if speculative or len(self._waiting) > self.max_queued:
                            self._metrics["rejected"] += 1
                            raise Busy("queue_full")
                        queued = True
                        self._metrics["queued"] += 1
                    self._changed.wait(ticket.expires - now)
            finally:
                self._waiting.remove(ticket)
                self._changed.notify_all()

    def _release(self, ticket: _Ticket) -> None:
        with self._changed:
            self._active[ticket.priority] -= 1
            if ticket.model:
                self._active_models[ticket.priority] -= 1
            self._changed.notify_all()

    def _invoke(self, ticket: _Ticket, work: Callable[[float], T], remaining: float) -> T:
        # Record throttling before freeing the worker. Queued calls cannot
        # stampede an endpoint that has just returned a Retry-After header.
        if not ticket.model:
            return work(remaining)
        started = monotonic()
        try:
            result = work(remaining)
        except Exception as exc:
            busy = Busy.from_provider(exc)
            if busy or isinstance(exc, TimeoutError) or type(exc).__name__ == "APITimeoutError":
                with self._changed:
                    self._model.overload(monotonic(), busy.retry_after if busy else 0)
            raise
        with self._changed:
            self._model.success(started)
        return result

    def run(self, operation: str, work: Callable[[float], T], timeout: float) -> T:
        start = monotonic()
        # Do not spend the entire response budget waiting to start.
        ticket = _Ticket(priority_for(operation), start, start + min(timeout / 2, self.queue_seconds),
                         model=operation not in {"transcribe", "tts", "prefetch"})
        measurements = current.get()
        try:
            waited = self._admit(ticket, speculative=operation == "prefetch")
        except Busy:
            if measurements is not None:
                measurements.queue_seconds += monotonic() - start
            raise
        if measurements is not None:
            measurements.queue_seconds += waited
            if ticket.model:
                work = timed_model_call(work, measurements)
        if waited:
            logger.info("Provider admitted operation=%s queue_ms=%d", operation, waited * 1000)
        try:
            future = self._pool.submit(self._invoke, ticket, work, timeout - waited)
        except BaseException:
            self._release(ticket)
            raise
        # A timed-out SDK call can still be reading bytes. It owns its slot
        # until it really stops, even if its HTTP listener has gone away.
        future.add_done_callback(lambda _: self._release(ticket))
        remaining = max(0.0, start + timeout - monotonic())
        if not wait([future], timeout=remaining).done:
            with self._changed:
                self._metrics["timed_out"] += 1
                if ticket.model:
                    self._model.overload(monotonic())
            raise Busy("upstream_timeout")
        return future.result()

    def close(self) -> None:
        self._pool.shutdown(wait=True)


provider_jobs = Scheduler(
    config.AI_MAX_CONCURRENCY, config.AI_MAX_QUEUED, config.AI_QUEUE_TIMEOUT_SECONDS,
    config.AI_INTERACTIVE_RESERVE,
)
