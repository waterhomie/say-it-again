"""Optional, local cross-encoder for disputed style changes. No network I/O."""

from functools import lru_cache
from hashlib import sha256
import logging
import os
from pathlib import Path
from threading import Lock


REPOSITORY = "MoritzLaurer/DeBERTa-v3-xsmall-mnli-fever-anli-ling-binary"
REVISION = "b80e2b3219194b8685948dedfb73d594ed088732"
MODEL = "onnx/model_quantized.onnx"
FILES = {
    "tokenizer.json": "05402ffae6dd382a8491b1d29bfc139bec5d332662e86a026f433ce54c25c202",
    MODEL: "7a2d2f5608a8ee0a8a098d6efe4f9f14a14e210c4994cf7ec45110b423287ef9",
}
_lock = Lock()
logger = logging.getLogger(__name__)
LEGACY_DIR = Path(__file__).resolve().parents[1] / "tmp" / "meaning" / "deberta-xsmall"
SHARED_DIR = Path.home() / ".cache" / "say-it-again" / "meaning" / REVISION


def model_directory() -> Path:
    if custom := os.environ.get("LOCAL_MEANING_DIR", "").strip():
        return Path(custom).expanduser()
    if not SHARED_DIR.exists() and all((LEGACY_DIR / name).is_file() for name in FILES):
        return LEGACY_DIR
    return SHARED_DIR


MODEL_DIR = model_directory()


def model_status() -> str:
    """Report what this process has loaded without triggering inference or a download."""
    if _load.cache_info().currsize:
        return "ready" if _load() else "unavailable"
    return "loading" if all((MODEL_DIR / name).is_file() for name in FILES) else "missing"


def warmup():
    if model_status() == "loading":
        with _lock:
            _load()


def verified(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    digest = sha256()
    with path.open("rb") as data:
        for chunk in iter(lambda: data.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest() == expected


@lru_cache(maxsize=1)
def _load():
    """Cache the model only. Never retain a student's text or scores."""
    try:
        if not all(verified(MODEL_DIR / name, expected) for name, expected in FILES.items()):
            return None
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        session = ort.InferenceSession(str(MODEL_DIR / MODEL), options, providers=["CPUExecutionProvider"])
        tokenizer = Tokenizer.from_file(str(MODEL_DIR / "tokenizer.json"))
        tokenizer.no_truncation()
        tokenizer.no_padding()

        def score(left, right):
            pairs = [tokenizer.encode(x, y).ids for x, y in ((left, right), (right, left))]
            if max(map(len, pairs)) > 256:
                return None  # Never truncate a condition or an exception.
            ids = np.array(pairs, dtype=np.int64)
            logits = session.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids)})[0]
            if logits.shape != (2, 2) or not np.isfinite(logits).all():
                return None
            weights = np.exp(logits - logits.max(axis=1, keepdims=True))
            # Pinned labels: entailment, not_entailment.
            return tuple(float(p) for p in weights[:, 0] / weights.sum(axis=1))

        return score
    except Exception:
        logger.warning("Optional Natural Version model unavailable. Using deterministic checks.")
        return None


def entailment(left: str, right: str) -> tuple[float, float] | None:
    """Check support in both directions. No recovery if the optional runtime fails."""
    if not _lock.acquire(blocking=False):
        return None
    try:
        score = _load()
        return score(left, right) if score else None
    except Exception:
        logger.warning("Local meaning check unavailable for this pair.")
        return None
    finally:
        _lock.release()
