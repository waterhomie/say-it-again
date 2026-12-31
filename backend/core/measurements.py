"""Request-local timings and categorical outcomes. Never collect model or learner text."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from time import monotonic


@dataclass
class Measurements:
    queue_seconds: float = 0.0
    model_seconds: float = 0.0
    model_calls: int = 0
    recognition: str | None = None
    proposal: str | None = None
    selection: str | None = None
    guard: str | None = None
    natural_form: str | None = None
    correction_proposed: bool | None = None


current: ContextVar[Measurements | None] = ContextVar("measurements", default=None)


@contextmanager
def measure():
    values = Measurements()
    token = current.set(values)
    try:
        yield values
    finally:
        current.reset(token)


def timed_model_call(work, values):
    """Pass the originating measurements explicitly into the scheduler's worker."""
    def run(remaining):
        started = monotonic()
        values.model_calls += 1
        try:
            return work(remaining)
        finally:
            values.model_seconds += monotonic() - started
    return run


def recognition_source(name: str):
    values = current.get()
    if values is not None:
        values.recognition = name


def natural_selection(state, guard, *, primary, final, correction_proposed):
    values = current.get()
    if values is not None:
        values.selection, values.guard = state, guard
        values.correction_proposed = bool(correction_proposed)
        # Never retain either string in the trace.
        if final:
            values.natural_form = "primary" if final == primary else "adapted"
        else:
            values.natural_form = "absent"
