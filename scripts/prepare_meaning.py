"""One-time setup for local Natural Version checks. Run with python -m scripts.prepare_meaning."""

import argparse
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from backend.meaning_model import FILES, MODEL_DIR, REPOSITORY, REVISION, entailment, verified


def download(name: str, expected: str):
    path = MODEL_DIR / name
    if verified(path, expected):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}"
    print(f"Downloading {name}")
    with NamedTemporaryFile(dir=path.parent, delete=False) as target:
        temporary = Path(target.name)
    try:
        with urlopen(url, timeout=60) as source, temporary.open("wb") as target:
            shutil.copyfileobj(source, target)
        if not verified(temporary, expected):
            raise SystemExit(f"Checksum mismatch for {name}. No file installed.")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Test existing files without downloading anything.")
    args = parser.parse_args()
    if not args.check:
        for name, digest in FILES.items():
            download(name, digest)
    example = "I always find it difficult to concentrate in a café."
    equivalent = entailment(example, "I always have trouble focusing in a café.")
    opposite = entailment("I work at the library.", "I do not work at the library.")
    if not equivalent or not opposite or min(equivalent) < 0.95 or max(opposite) > 0.5:
        raise SystemExit("Local checks unavailable. Check the model files and backend/requirements-meaning.txt.")
    print("Local Natural Version checks ready.")


if __name__ == "__main__":
    main()
