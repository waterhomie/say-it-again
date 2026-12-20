"""Share identical pending work in this worker. Never cache a completed answer."""

from concurrent.futures import Future
from hashlib import sha256
from threading import Lock
from typing import Callable, TypeVar

from pydantic import BaseModel


T = TypeVar("T")
_pending: dict[tuple[type | str, bytes], Future] = {}
_lock = Lock()


def share_pending(body: BaseModel, work: Callable[[], T], *, scope: str = "") -> T:
    # Fingerprint before work starts. Answer processing mutates the session.
    key = (type(body), sha256((scope + "\0" + body.model_dump_json()).encode()).digest())
    return share_work(key, work)


def share_work(key: tuple[type | str, bytes], work: Callable[[], T]) -> T:
    """Join outstanding work only. Never retain a completed result or failure."""
    with _lock:
        pending = _pending.get(key)
        if pending is None:
            job = _pending[key] = Future()
    if pending is not None:
        return pending.result()
    try:
        result = work()
        job.set_result(result)
        return result
    except BaseException as exc:
        job.set_exception(exc)
        raise
    finally:
        with _lock:
            _pending.pop(key, None)
