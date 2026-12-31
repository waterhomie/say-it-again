"""One-time setup for local Natural Version checks. Run with python -m scripts.prepare_meaning."""

import argparse
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from backend import meaning_model
from backend.meaning_model import FILES, REPOSITORY, REVISION, entailment, verified


def install(name: str, expected: str, source_dir: Path | None):
    path = meaning_model.MODEL_DIR / name
    if verified(path, expected):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}"
    print(f"Installing {name}")
    with NamedTemporaryFile(dir=path.parent, delete=False) as target:
        temporary = Path(target.name)
    try:
        source_file = (source_dir / name).open("rb") if source_dir else urlopen(url, timeout=60)
        with source_file as source, temporary.open("wb") as target:
            shutil.copyfileobj(source, target)
        if not verified(temporary, expected):
            raise SystemExit(f"Checksum mismatch for {name}. No file installed.")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Test existing files without downloading anything.")
    mode.add_argument("--from-dir", type=Path, help="Reuse verified files from a local installation, offline.")
    args = parser.parse_args()
    if not args.check:
        if not os.environ.get("LOCAL_MEANING_DIR", "").strip():
            meaning_model.MODEL_DIR = meaning_model.SHARED_DIR
        if args.from_dir and not all(verified(args.from_dir / name, digest) for name, digest in FILES.items()):
            raise SystemExit("Source incomplete or checksum mismatch. No files installed.")
        for name, digest in FILES.items():
            install(name, digest, args.from_dir)
    example = "I always find it difficult to concentrate in a café."
    equivalent = entailment(example, "I always have trouble focusing in a café.")
    opposite = entailment("I work at the library.", "I do not work at the library.")
    if not equivalent or not opposite or min(equivalent) < 0.95 or max(opposite) > 0.5:
        raise SystemExit("Local checks unavailable. Check the model files and backend/requirements-meaning.txt.")
    print("Local Natural Version checks ready.")


if __name__ == "__main__":
    main()
