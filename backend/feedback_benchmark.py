"""Optional live evaluation of synthetic examples with the existing coaching services."""

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from random import SystemRandom
from statistics import median
from time import perf_counter
from unittest.mock import patch

from . import feedback_service
from .answer_feedback_service import build_answer_feedback
from .core.measurements import measure
from .feedback_quality import assess, load_cases, load_holdout
from .feedback_service import coach_spoken_answer_detailed
from .part1_feedback_service import coach_part1_answer


def review(case, *, stream=False):
    with measure() as timing:
        row = _review(case, stream=stream)
    return {**row, "proposal": timing.proposal, "selection": timing.selection, "guard": timing.guard,
            "natural_form": timing.natural_form, "correction_proposed": timing.correction_proposed,
            "model_calls": timing.model_calls, "llm_ms": round(1000 * timing.model_seconds),
            "queue_ms": round(1000 * timing.queue_seconds)}


def _review(case, *, stream):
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


def _review_holdout(case, *, stream):
    """Observe a synthetic draft in this CLI process only, outside production diagnostics."""
    request = feedback_service.request_feedback
    draft = None

    def observe(*args, **kwargs):
        nonlocal draft
        result = request(*args, **kwargs)
        draft = feedback_service.extract_feedback_field(result, "UPGRADED[_ ]ANSWER")
        return result

    with patch.object(feedback_service, "request_feedback", observe):
        row = review(case, stream=stream)
    if row["proposal"] == "provided":
        row["candidate"] = draft
    return row


def blind_pairs(rows, cases=None):
    """Shuffle synthetic controls, candidates and final versions, hiding duplicates and sources."""
    if cases is None:
        cases = {case["id"]: case for case in load_holdout()}
    origins = {}
    for row in rows:
        case = cases[row["id"]]
        controls = [("contrast", s) for s in (case.get("risks") or {}).values()]
        repair = case.get("corrected") if case.get("fixes") else None
        for label, text in (("reference", case.get("reference")), ("alternative", case.get("alternative")),
                            ("repair_control", repair),
                            ("contrast", case.get("contrast")), *controls,
                            ("candidate", row.get("candidate")), ("final", row["feedback"].get("natural_version"))):
            if text:
                tag = row["variant"] + "-" + label if label in ("candidate", "final") else label
                origins.setdefault((case["id"], text), set()).add(tag)
    pairs = list(origins)
    SystemRandom().shuffle(pairs)
    for index, (key, text) in enumerate(pairs, 1):
        pair = dict(n=index, question=cases[key].get("question", ""), original=cases[key]["answer"], suggestion=text)
        if "corrected" in cases[key]:
            pair["corrected"] = cases[key]["corrected"]
        yield pair, dict(n=index, id=key, sources=sorted(origins[key, text]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True,
                        help="Send synthetic questions and answers to the configured API. May incur charges.")
    modes_group = parser.add_mutually_exclusive_group()
    modes_group.add_argument("--compare-stream", action="store_true",
                             help="Request both plain and streaming feedback for each example. Doubles paid calls.")
    modes_group.add_argument("--stream", action="store_true", help="Run only the streaming variant.")
    parser.add_argument("--review", action="store_true", help="Create a blinded synthetic holdout review and key.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--cases", nargs="+", help="One or more fixture IDs")
    group.add_argument("--all", action="store_true", help="Run the development fixtures once")
    group.add_argument("--holdout", action="store_true", help="Only run the original 12-case regression split")
    args = parser.parse_args()
    if args.review and not args.holdout:
        parser.error("--review requires --holdout")
    cases = {case["id"]: case for case in (load_holdout() if args.holdout else load_cases())}
    selected = list(cases) if args.all or args.holdout else list(dict.fromkeys(args.cases))
    if any(key not in cases for key in selected):
        parser.error("Unknown fixture ID")
    directory = Path(__file__).resolve().parents[1] / "tmp"
    directory.mkdir(exist_ok=True)
    path = directory / datetime.now(timezone.utc).strftime("feedback-%Y%m%dT%H%M%S%fZ.jsonl")
    times = {}
    flags = {}
    review_rows = []
    print(f"Testing {len(selected)} synthetic examples. Writing {path.name} in tmp/")
    with path.open("x", encoding="utf-8") as output:
        for index, key in enumerate(selected):
            modes = (False, True) if args.compare_stream else (args.stream,)
            for stream in (modes[::-1] if index % 2 else modes):
                if args.review:
                    row = _review_holdout(cases[key], stream=stream)
                    review_rows.append(row)
                else:
                    row = review(cases[key], stream=stream)
                print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
                if not row["feedback"]["available"]:
                    raise SystemExit(f"Stopped at {key}. Feedback unavailable. Previous rows were kept.")
                variant = row["variant"]
                times.setdefault(variant, []).append(row["s"])
                flags.setdefault(variant, Counter()).update(row["flags"])
                print(key, variant, row["s"], *row["flags"], flush=True)
    if review_rows:
        blinded = path.with_suffix(".review.jsonl")
        with blinded.open("x", encoding="utf-8") as output, path.with_suffix(".key.jsonl").open("x", encoding="utf-8") as key_file:
            for pair, key_row in blind_pairs(review_rows):
                print(json.dumps(pair, ensure_ascii=False), file=output)
                print(json.dumps(key_row), file=key_file)
        print(f"Assess meaning, then spoken style in tmp/{blinded.name} before consulting the key.")
    for variant, seconds in times.items():
        print(f"{variant} median {median(seconds):.2f}s across {len(seconds)} examples, including local decisions.")
        print("Review flags", dict(flags[variant]))


if __name__ == "__main__":
    main()
