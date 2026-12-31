"""Short, worker-local delivery window for exact answer retries.

The browser owns the random key while a submission is pending. Only a digest
and encrypted bytes survive the request. No endpoint can fetch by ID alone.
"""

from collections import OrderedDict
from hashlib import sha256
import os
from threading import Lock
from time import monotonic

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..schemas import AnswerRequest, AnswerResponse
from .inflight import share_work


WINDOW_SECONDS = 90
MAX_ENTRIES = 32
MAX_RESPONSE_BYTES = 128 * 1024
_packets: OrderedDict[bytes, tuple[float, bytes]] = OrderedDict()
_lock = Lock()


def purge(*, all_packets=False):
    with _lock:
        now = monotonic()
        while _packets:
            deadline, _ = next(iter(_packets.values()))
            if not all_packets and deadline > now:
                break
            _packets.popitem(last=False)


def _replayed(response: AnswerResponse, started: float) -> AnswerResponse:
    return response.model_copy(update=dict(replayed=True, model_calls=0, queue_ms=0,
                                           llm_duration_ms=0, total_duration_ms=round((monotonic() - started) * 1000)))


def deliver_once(body: AnswerRequest, key: bytes, work) -> AnswerResponse:
    if not body.session.session_id.strip():
        return work()
    started = monotonic()
    # Fingerprint the full original session and input before processing mutates it.
    fingerprint = sha256(key + body.model_dump_json().encode()).digest()
    owner = False

    def deliver():
        nonlocal owner
        owner = True
        purge()
        with _lock:
            packet = _packets.get(fingerprint)
        cipher = AESGCM(key)
        if packet and packet[0] > monotonic():
            payload = packet[1]
            response = AnswerResponse.model_validate_json(cipher.decrypt(payload[:12], payload[12:], fingerprint))
            # A replay has no new inference, queue time or model decision.
            return _replayed(response, started)

        response = work()
        if response.feedback and response.feedback.coaching and not response.feedback.available:
            return response
        payload = response.model_dump_json().encode()
        if len(payload) <= MAX_RESPONSE_BYTES:
            nonce = os.urandom(12)
            sealed = nonce + cipher.encrypt(nonce, payload, fingerprint)
            with _lock:
                _packets[fingerprint] = (monotonic() + WINDOW_SECONDS, sealed)
                while len(_packets) > MAX_ENTRIES:
                    _packets.popitem(last=False)
        return response

    response = share_work(("answer_delivery", fingerprint), deliver)
    return response if owner else _replayed(response, started)
