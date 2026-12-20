"""Optional CPU transcription for a locally installed English Whisper model."""

from __future__ import annotations

from functools import lru_cache
import io
from pathlib import Path
from threading import Lock


_inference = Lock()
_SAMPLE_RATE = 16000


class RecordingTooLong(ValueError):
    pass


@lru_cache(maxsize=1)
def _load_model(directory: str):
    # Keep the web deployment free of local model dependencies and downloads.
    path = Path(directory)
    if not all((path / name).is_file() for name in ("model.bin", "config.json", "tokenizer.json")):
        raise FileNotFoundError("Local transcription model incomplete")
    from faster_whisper import WhisperModel

    return WhisperModel(str(path.resolve()), device="cpu", compute_type="int8",
                        cpu_threads=4, local_files_only=True)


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
    if not _inference.acquire(timeout=8):
        raise TimeoutError("Local transcription busy")
    try:
        samples = _decode(data)
        # Skip only digital silence. Quiet speech still reaches the model.
        if not samples.size or not samples.any():
            return ""
        model = _load_model(directory)
        segments, _ = model.transcribe(samples, language="en", beam_size=3,
                                       vad_filter=True, condition_on_previous_text=False)
        return " ".join(segment.text.strip() for segment in segments).strip()
    finally:
        _inference.release()
