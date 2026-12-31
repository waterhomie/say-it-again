"""Optional CPU transcription for a locally installed English Whisper model."""

from __future__ import annotations

from functools import lru_cache
import io
from pathlib import Path
from threading import BoundedSemaphore, Lock
from time import monotonic

from .core import config
from .core.measurements import current


_inference = BoundedSemaphore(config.LOCAL_WHISPER_WORKERS)
_load_lock = Lock()
_model_status = "loading"
_SAMPLE_RATE = 16000


class RecordingTooLong(ValueError):
    pass


class LocalModelUnavailable(RuntimeError):
    """The local installation failed, independently of the recording."""


@lru_cache(maxsize=1)
def _load_model(directory: str):
    # Keep the web deployment free of local model dependencies and downloads.
    path = Path(directory)
    if not all((path / name).is_file() for name in ("model.bin", "config.json", "tokenizer.json")):
        raise FileNotFoundError("Local transcription model incomplete")
    from faster_whisper import WhisperModel

    return WhisperModel(str(path.resolve()), device="cpu", compute_type="int8",
                        cpu_threads=4, num_workers=config.LOCAL_WHISPER_WORKERS, local_files_only=True)


def local_model(directory: str):
    # lru_cache can run its initializer twice on simultaneous misses. Only
    # serialize loading, then let Whisper schedule independent recordings.
    global _model_status
    with _load_lock:
        try:
            model = _load_model(directory)
        except Exception:
            _model_status = "unavailable"
            raise
        _model_status = "ready"
        return model


def model_status() -> str:
    return _model_status if config.LOCAL_WHISPER_DIR else "disabled"


def _decode(data: bytes):
    import av
    import numpy as np

    # Bound decoded audio as well as the upload size. Accept in-memory audio
    # containers only, never playlists or additional file/network sources.
    samples = 0
    chunks = []
    resampler = av.AudioResampler(format="flt", layout="mono", rate=_SAMPLE_RATE)

    def collect(frame):
        nonlocal samples
        for output in resampler.resample(frame):
            samples += output.samples
            if samples > 360 * _SAMPLE_RATE:
                raise RecordingTooLong()
            chunks.append(output.to_ndarray().ravel())

    with av.open(io.BytesIO(data), options={"protocol_whitelist": ""}) as stream:
        if not set(stream.format.name.split(",")) & {"wav", "mp3", "webm", "ogg", "mp4", "mov", "flac"}:
            raise ValueError("Unsupported recording format")
        for frame in stream.decode(audio=0):
            collect(frame)
        collect(None)  # Flush the resampler under the same duration limit.
    return np.concatenate(chunks) if chunks else np.empty(0, dtype=np.float32)


def transcribe_locally(data: bytes, directory: str) -> str:
    started = monotonic()
    acquired = _inference.acquire(timeout=8)
    timing = current.get()
    if timing is not None:
        timing.queue_seconds += monotonic() - started
    if not acquired:
        raise TimeoutError("Local transcription busy")
    try:
        try:
            samples = _decode(data)
        except ImportError as exc:
            raise LocalModelUnavailable() from exc
        # Skip only digital silence. Quiet speech still reaches the model.
        if not samples.size or not samples.any():
            return ""
        try:
            model = local_model(directory)
        except Exception as exc:
            raise LocalModelUnavailable() from exc
        segments, _ = model.transcribe(samples, language="en", beam_size=3,
                                       vad_filter=True, condition_on_previous_text=False)
        return " ".join(segment.text.strip() for segment in segments).strip()
    finally:
        _inference.release()
