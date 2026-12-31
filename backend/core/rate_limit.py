from __future__ import annotations

import math
import time
from collections import OrderedDict, deque
from threading import Lock

from fastapi import HTTPException, Request

from . import config


RATE_LIMIT_WINDOW_SECONDS = 60
REQUEST_LOG: OrderedDict[str, deque[float]] = OrderedDict()
_request_lock = Lock()


def record_hit(events: OrderedDict[str, deque[float]], key: str, limit: int, *, reserve: int = 0) -> int:
    """Return retry seconds, or record an allowed hit. Caller holds the log's lock."""
    if limit <= 0:
        return 0
    if limit <= reserve:
        return RATE_LIMIT_WINDOW_SECONDS
    now = time.monotonic()
    cutoff = now - RATE_LIMIT_WINDOW_SECONDS
    # Most recent accepted hit determines order. Retire idle IPs and sessions.
    while events and next(iter(events.values()))[-1] <= cutoff:
        events.popitem(last=False)
    timestamps = events.setdefault(key, deque())
    while timestamps and timestamps[0] <= cutoff:
        timestamps.popleft()
    if len(timestamps) >= limit - reserve:
        return max(1, math.ceil(timestamps[0] - cutoff))
    timestamps.append(now)
    events.move_to_end(key)
    return 0


def client_key(request: Request) -> str:
    """Identify the caller for rate limiting.

    Behind CloudBase Run every request arrives from the gateway, so
    ``request.client.host`` is shared by all users. When TRUST_PROXY_HEADERS is
    enabled the first X-Forwarded-For hop is used instead. Disabled by default
    because the header is client-controlled when no trusted proxy is in front.
    """
    if config.TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for", "")
        first_hop = forwarded.split(",")[0].strip()
        if first_hop:
            return first_hop[:64]
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip[:64]
    return request.client.host if request.client else "unknown"


def enforce_rate_limit(request: Request) -> None:
    if config.RATE_LIMIT_PER_MINUTE <= 0:
        return

    client_host = client_key(request)
    with _request_lock:
        retry_after = record_hit(REQUEST_LOG, client_host, config.RATE_LIMIT_PER_MINUTE)
    if retry_after:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please wait a moment before trying again.",
            headers={"Retry-After": str(retry_after)},
        )


def clear_rate_limit_log() -> None:
    with _request_lock:
        REQUEST_LOG.clear()
