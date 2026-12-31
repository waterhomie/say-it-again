"""Score two blinded reviews of synthetic rewrites without printing learner text."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from .feedback_guard import wording_only
from .feedback_suite import fingerprint, index_rows, load_suite, read_rows


PRESERVED = {"improved", "repair", "equal", "worse"}
LABELS = PRESERVED | {"changed", "unclear"}


def _index(records):
    result = {}
    for row in records:
        n = row["n"]
        if type(n) is not int or n in result:
            raise ValueError("Invalid or duplicate review number")
        result[n] = row
    if not result or set(result) != set(range(1, len(result) + 1)):
        raise ValueError("Expected consecutive review numbers starting at 1")
    return result


def template(pairs):
    return [{"n": n, "digest": fingerprint(pair), "label": ""} for n, pair in _index(pairs).items()]


def _meaning(label):
    return "preserved" if label in PRESERVED else label


def _agreement(pairs):
    """Two-rater nominal Cohen's kappa. Undefined for constant agreement."""
    n = len(pairs)
    if not n:
        return {"n": 0, "matched": 0, "kappa": None}
    a, b = map(Counter, zip(*pairs))
    matched = sum(left == right for left, right in pairs)
    chance = sum(count * b[label] for label, count in a.items()) / (n * n)
    kappa = round((matched / n - chance) / (1 - chance), 4) if chance < 1 else None
    return {"n": n, "matched": matched, "kappa": kappa}


def score(pairs, key, first, second):
    """Distinguish faithfulness from style, and control performance from real outputs."""
    examples, sources, a, b = map(_index, (pairs, key, first, second))
    if not (examples.keys() == sources.keys() == a.keys() == b.keys()):
        raise ValueError("A rating or review item is missing")
    by_source = defaultdict(Counter)
    meaning, style = [], []
    adjudicate = []
    failed_controls = []
    for n, item in examples.items():
        digest = fingerprint(item)
        if not digest == a[n]["digest"] == b[n]["digest"] == sources[n]["digest"]:
            raise ValueError(f"Review set mismatch at item {n}")
        tags = sources[n]["sources"]
        if not tags or len(set(tags)) != len(tags):
            raise ValueError(f"Invalid sources at item {n}")
        labels = a[n]["label"], b[n]["label"]
        if not set(labels) <= LABELS:
            raise ValueError(f"Missing or invalid label at item {n}")
        decisions = tuple(map(_meaning, labels))
        meaning.append(decisions)
        if decisions == ("preserved", "preserved"):
            style.append(labels)
        if (("contrast" in tags and decisions != ("changed", "changed"))
                or ("repair_control" in tags and labels != ("repair", "repair"))
                or ({"reference", "alternative"}.intersection(tags) and decisions != ("preserved", "preserved"))):
            failed_controls.append(n)
        if labels[0] != labels[1] or "unclear" in labels:
            adjudicate.append(n)
        label = labels[0] if labels[0] == labels[1] else "disputed"
        for tag in tags:
            by_source[tag][label] += 1
    return {"meaning_agreement": _agreement(meaning), "style_agreement": _agreement(style),
            "by_source": dict(by_source), "control_errors": failed_controls, "adjudicate": adjudicate}


def score_runs(pairs, key, first, second, cases, runs):
    """Count opportunities, not just the suggestions selected for review.

    Bind each final text back to the full run. Missing reviews fail closed,
    missing outputs stay in the denominator, and grammar alone earns no
    spoken-style credit even if both reviewers mistakenly award it.
    """
    result = score(pairs, key, first, second)
    examples, a, b = map(_index, (pairs, first, second))
    graded = {}
    for row in key:
        n = row["n"]
        for tag in row["sources"]:
            if not tag.endswith("-final"):
                continue
            item = (tag, row["id"])
            if item in graded:
                raise ValueError("Duplicate final text for one run and answer")
            graded[item] = (examples[n], (a[n]["label"], b[n]["label"]))
    totals = {}
    for i, rows in enumerate(runs, 1):
        indexed = index_rows(rows, cases)
        name = f"run{i}"
        by_need = defaultdict(Counter)
        for case in cases:
            id_ = case["id"]
            feedback = indexed[id_]["feedback"]
            bucket = by_need[case.get("need", case["expect"])]
            bucket["cases"] += 1
            text = feedback.get("natural_version")
            if not text:
                bucket["missing" if feedback.get("available") else "unavailable"] += 1
                continue
            review = graded.pop((f"{name}-final", id_), None)
            if not review or not feedback.get("available"):
                raise ValueError(f"Missing or invalid displayed review at {id_}")
            pair, labels = review
            if (pair["original"] != case["answer"] or pair["question"] != case.get("question", "")
                    or pair.get("corrected") != case.get("corrected") or pair["suggestion"] != text):
                raise ValueError(f"Wrong run or review at {id_}")
            bucket["shown"] += 1
            bucket["preserved"] += int(set(labels) <= PRESERVED)
            bucket["possible_drift"] += int("changed" in labels)
            label = labels[0] if labels[0] == labels[1] else "disputed"
            if label == "improved" and (feedback.get("correction_only") or text == feedback.get("corrected_version")
                                        or wording_only(case.get("corrected", case["answer"]), text)):
                label = "baseline_only"
            bucket[label] += 1
        totals[name] = dict(by_need)
    if graded or not totals:
        raise ValueError("Supply all runs in the order used to produce the blind review")
    return {**result, "by_need": totals}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--template", type=Path, help="Write a blank, numbered form without the answer key.")
    mode.add_argument("--ratings", type=Path, nargs=2, help="Two completed, separately graded forms")
    parser.add_argument("--suite", help="Original benchmark split for per-need rates")
    parser.add_argument("--runs", type=Path, nargs="+", help="Original runs in --blind order")
    args = parser.parse_args()
    if bool(args.suite) != bool(args.runs) or (args.runs and not args.ratings):
        parser.error("Use --suite and --runs together with --ratings")
    pairs = read_rows(args.review)
    if args.template:
        with args.template.open("x", encoding="utf-8") as out:
            for row in template(pairs):
                print(json.dumps(row), file=out)
        return
    if args.ratings[0].samefile(args.ratings[1]):
        parser.error("Use two separate forms")
    key = read_rows(args.review.with_suffix(".key.jsonl"))
    forms = [read_rows(p) for p in args.ratings]
    result = (score_runs(pairs, key, *forms, load_suite(args.suite), [read_rows(p) for p in args.runs])
              if args.runs else score(pairs, key, *forms))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
