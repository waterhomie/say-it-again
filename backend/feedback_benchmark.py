"""Optional live evaluation of synthetic examples with the existing coaching services."""

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from .answer_feedback_service import build_answer_feedback
from .feedback_quality import assess, load_cases
from .feedback_service import coach_spoken_answer_detailed
from .part1_feedback_service import coach_part1_answer


def review(case, *, stream=False):
    """Exercise the normal parser and review payload without running an exam or generating questions."""
    question, answer, phase, source = (case[key] for key in ("question", "answer", "phase", "source"))
    kind = None
    # Measure final feedback, including all grounding checks. A complete
    # line from the API isn't necessarily a safe or useful UI preview.
    received_prefix = False

    def observe(_prefix):
        nonlocal received_prefix
        received_prefix = True
        return True

    callback = observe if stream else None
    started = perf_counter()
    if phase == "part1":
        result = coach_part1_answer(question, answer, True, source=source, on_prefix=callback)
        fields, notes, kind = result.feedback, result.notes, result.kind
    else:
        fields, notes = coach_spoken_answer_detailed(question, answer, True, phase, source, on_prefix=callback)
    correction, tip, natural, available = fields
    feedback = build_answer_feedback(
        answer=answer, phase=phase, source=source, word_count=len(answer.split()),
        practice_mode=True, duration=None, words_per_minute=None, correction=correction,
        tip=tip, natural_version=natural, feedback_available=available, kind=kind, notes=notes,
    ).model_dump(mode="json")
    return {"id": case["id"], "s": round(perf_counter() - started, 4),
            "variant": "stream" if stream else "plain", "received_prefix": received_prefix,
            "feedback": feedback, "flags": assess(case, feedback)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True,
                        help="Send synthetic questions and answers to the configured API. May incur charges.")
    parser.add_argument("--compare-stream", action="store_true",
                        help="Request both plain and streaming feedback for each example. Doubles paid calls.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--cases", nargs="+", help="One or more fixture IDs")
    group.add_argument("--all", action="store_true", help="Run every fixture once")
    args = parser.parse_args()
    cases = {case["id"]: case for case in load_cases()}
    selected = list(cases) if args.all else list(dict.fromkeys(args.cases))
    if any(key not in cases for key in selected):
        parser.error("Unknown fixture ID")
    directory = Path(__file__).resolve().parents[1] / "tmp"
    directory.mkdir(exist_ok=True)
    path = directory / datetime.now(timezone.utc).strftime("feedback-%Y%m%dT%H%M%S%fZ.jsonl")
    times = {}
    flags = {}
    print(f"Testing {len(selected)} synthetic examples. Writing {path.name} in tmp/")
    with path.open("x", encoding="utf-8") as output:
        for index, key in enumerate(selected):
            modes = (False, True) if args.compare_stream else (False,)
            for stream in (modes[::-1] if index % 2 else modes):
                row = review(cases[key], stream=stream)
                print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
                if not row["feedback"]["available"]:
                    raise SystemExit(f"Stopped at {key}. Feedback unavailable. Previous rows were kept.")
                variant = row["variant"]
                times.setdefault(variant, []).append(row["s"])
                flags.setdefault(variant, Counter()).update(row["flags"])
                print(key, variant, row["s"], *row["flags"], flush=True)
    for variant, seconds in times.items():
        print(f"{variant} median {median(seconds):.2f}s across {len(seconds)} examples, including local decisions.")
        print("Review flags", dict(flags[variant]))


if __name__ == "__main__":
    main()
