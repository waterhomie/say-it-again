"""Versioned, synthetic Practice benchmark. Offline unless --live is explicit."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from random import Random
from statistics import median
from unittest.mock import patch

from . import feedback_service, meaning_model
from .core import config
from .feedback_benchmark import blind_pairs, review
from .feedback_comparison import compare_paired
from .feedback_quality import assess, control_key, correction_coverage, guard_report, load_cases, load_holdout
from .natural_version import rewrite_guard_reason, select_natural


SUITES = ("development", "regression", "levels", "transfer", "confirmation", "range", "boundaries", "reserve",
          "mixed", "spontaneous", "field")
FIXTURES = Path(__file__).with_name("fixtures")
OUTPUT = FIXTURES.parents[1] / "tmp" / "feedback-eval"


def contrast_family(item):
    """Cross the same speaker's grammar and wording independently, holding claims fixed."""
    def replace(text, before, after):
        if not before or text.count(before) != 1 or before == after:
            raise ValueError(f"Ambiguous contrast in {item['id']}")
        return text.replace(before, after)

    spoken = item["spoken"]
    altered = replace(spoken, *item["drift"])
    for style, corrected in ((True, item["corrected"]), (False, spoken)):
        answer = corrected
        for error, repair in item["repairs"].items():
            answer = replace(answer, repair, error)
        for errors, text in ((True, answer), (False, corrected)):
            need = ("mixed" if style else "repair") if errors else ("polish" if style else "clean")
            case = dict(id=f"{item['id']}-{need}", phase=item["phase"], source=item["source"],
                        question=item["question"], answer=text, need=need,
                        expect="fix" if errors else need, corrected=corrected)
            if errors:
                case["fixes"] = {error: [repair] for error, repair in item["repairs"].items()}
            if errors or style:
                case.update(reference=spoken, contrast=altered, risk=item["risk"])
            yield case


def load_suite(name):
    if name == "all":
        return [case for split in (*SUITES, "risks") for case in load_suite(split)]
    if name == "development":
        return load_cases()
    if name == "regression":
        return load_holdout()
    if name not in (*SUITES, "risks"):
        raise ValueError("Unknown suite")
    items = json.loads((FIXTURES / f"feedback_{name}.json").read_text(encoding="utf-8"))
    if name == "mixed":
        return [case for item in items for case in contrast_family(item)]
    return items


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256(encoded.encode()).hexdigest()


def controls(case):
    positive = {name: case[name] for name in ("reference", "alternative") if case.get(name)}
    negative = case.get("risks") or {case.get("risk", "contrast"): case["contrast"]}
    if (positive.keys() & negative.keys()
            or set(map(control_key, positive.values())) & set(map(control_key, negative.values()))):
        raise ValueError(f"Conflicting control labels at {case['id']}")
    return positive, negative


def baseline_report(cases):
    """Compare fixed policies on exactly the same proposals, without generating new text."""
    totals = Counter()
    policies = defaultdict(Counter)
    for case in cases:
        if not case.get("reference"):
            continue
        positive, negative = controls(case)
        for name, candidates in (("faithful", positive), ("altered", negative)):
            for suggestion in candidates.values():
                totals[name] += 1
                scores = meaning_model.entailment(case["answer"], suggestion)
                if scores is None:
                    totals[name + "_unscored"] += 1
                policies["always_show"][name] += 1
                policies["never_show"][name] += 0
                policies["bidirectional_0.95"][name] += int(scores is not None and min(scores) >= .95)
    return {"totals": totals, "shown": dict(policies)}


def risk_report(cases, *, rebuilt=None, decisions=None):
    """Check final selection, including recovery, on isolated style proposals.

    A rebuilt answer may be safe. Never award it a pass solely because it
    differs from a known bad string. Keep it in the manual review queue.
    """
    hits = Counter()
    direct = Counter()
    risks = Counter()
    details = defaultdict(list)
    references = 0
    kept = set()
    for case in cases:
        if not case.get("reference"):
            continue
        positive, negative = controls(case)
        references += len(positive)
        for risk, text in {**positive, **negative}.items():
            key = f"{case['id']}/{risk}"
            if not rewrite_guard_reason(case["answer"], text, source=case["source"]):
                direct["faithful" if risk in positive else "altered"] += 1
            result, _, _ = select_natural(case["answer"], text, None, case["source"],
                                          question=case.get("question", ""), allow_original_sentences=True)
            if risk in positive:
                outcome = "kept" if result == text else "other_positive" if result else "missed"
                if result == text:
                    kept.add(case["id"])
            else:
                risks[risk] += 1
                leaked = result and control_key(result) == control_key(text)
                outcome = "leaked" if leaked else "review_negative" if result else "blocked"
            hits[outcome] += 1
            if decisions is not None:
                if key in decisions:
                    raise ValueError(f"Duplicate proposal {key}")
                decisions[key] = {"outcome": outcome, "digest": fingerprint(result)}
            if outcome not in {"kept", "blocked"}:
                details[outcome].append(key)
            if rebuilt is not None and outcome in {"other_positive", "review_negative"}:
                rebuilt.append(dict(id=case["id"], variant=outcome, feedback={"natural_version": result}))
    return {"references": references, "sources": sum(bool(c.get("reference")) for c in cases),
            "sources_with_exact": len(kept), "contrasts": sum(risks.values()), "by_risk": risks,
            "direct": direct, "outcomes": hits, "inspect": dict(details)}


def compare_decisions(before, after):
    """Two equal totals can still hide newly lost good suggestions."""
    old, new = before["decisions"], after["decisions"]
    if (not new or old.keys() != new.keys()
            or any(before[k] != after[k] for k in ("suite_digest", "selector", "meaning"))):
        raise ValueError("Different examples or local model settings")
    def keys(rows, label):
        return {key for key, item in rows.items() if item["outcome"] == label}

    return {"lost": sorted(keys(old, "kept") - keys(new, "kept")),
            "gained": sorted(keys(new, "kept") - keys(old, "kept")),
            "leaks": sorted(keys(new, "leaked")),
            "changed_rebuilds": sorted(key for key, item in new.items()
                                       if item["outcome"] in {"review_negative", "other_positive"}
                                       and item != old[key])}


def evaluate(case, *, replay=None):
    """Capture one synthetic completion or replay exactly the same prompt offline."""
    request = feedback_service.request_feedback
    prompts, responses = [], []

    def observe(messages, on_prefix):
        prompts.append(fingerprint(messages))
        if replay is None:
            response = request(messages, on_prefix)
        else:
            response = replay["response"]
        responses.append(response)
        return response

    with patch.object(feedback_service, "request_feedback", observe):
        row = review(case, stream=True)
    if len(prompts) > 1:
        raise ValueError("Only single-request Practice feedback is supported")
    if replay is not None and prompts != replay["prompts"]:
        raise ValueError(f"Prompt or call path changed at {case['id']}")
    response = responses[0] if responses else None
    if row["proposal"] == "provided" and isinstance(response, str):
        row["candidate"] = feedback_service.extract_feedback_field(response, "UPGRADED[_ ]ANSWER")
    return {**row, "prompts": prompts, "response": response}


def index_rows(rows, cases, *, require_live=False):
    """No silent missing, substituted or repeated items in paired comparisons."""
    expected = {c["id"] for c in cases}
    digest = fingerprint(cases)
    indexed = {}
    for row in rows:
        if row["suite_digest"] != digest or row["id"] not in expected or row["id"] in indexed:
            raise ValueError("Mismatched corpus, unknown ID or duplicate ID")
        if require_live and (row["mode"] != "live" or (row["prompts"] and not row.get("response"))):
            raise ValueError("Replay requires a completed live capture")
        indexed[row["id"]] = row
    if expected != set(indexed):
        raise ValueError(f"Incomplete run: missing {len(expected - set(indexed))} case(s)")
    return indexed


def summary(rows, cases):
    """Separate explicit repairs, polish, coverage, availability and cost in time."""
    indexed = index_rows(rows, cases)
    totals = defaultdict(Counter)
    stages = Counter()
    review_flags = Counter()
    seconds = []
    for case in cases:
        row = indexed[case["id"]]
        feedback = row["feedback"]
        target = case["expect"]
        group = totals[case.get("need", target)]
        group["cases"] += 1
        available = bool(feedback.get("available"))
        group["available"] += int(available)
        if case.get("fixes"):
            counts = correction_coverage(case, feedback)
            group["targets"] += counts["expected"]
            group["covered"] += counts["covered"]
            group["all_covered"] += int(counts["expected"] == counts["covered"])
        flags = assess(case, feedback)
        review_flags.update(flags)
        group["coverage_matched"] += int(available and "check_coverage" not in flags)
        group["unexpected_fix"] += int("unexpected_fix" in flags)
        # 'shown' is the original payload measure used by earlier benchmarks.
        # Keep that series comparable, and count each actual view separately.
        version = (feedback.get("natural_version") or "").strip()
        corrected = (feedback.get("corrected_version") or "").strip()
        group["shown"] += int(available and bool(version))
        group["corrected_view"] += int(available and bool(corrected))
        group["natural_view"] += int(available and bool(version) and version != corrected
                                     and not feedback.get("correction_only"))
        if target in {"fix", "polish"} and not feedback.get("natural_version"):
            stages["unavailable" if not available else row.get("proposal") or "unclassified"] += 1
        if row["mode"] == "live" and row["prompts"] and available:
            seconds.append(row["s"])
    timing = {"api_completions": len(seconds)}
    if seconds:
        timing.update(p50=round(median(seconds), 4), p95=sorted(seconds)[ceil(.95 * len(seconds)) - 1])
    return {"by_expectation": dict(totals), "missing_by_proposal": stages, "flags": review_flags,
            "seconds": timing}


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def write_blind(paths, cases, path):
    rows = []
    for i, source in enumerate(paths, 1):
        indexed = index_rows(read_rows(source), cases)
        rows.extend(dict(row, variant=f"run{i}") for row in indexed.values())
    write_review(rows, cases, path)


def write_review(rows, cases, path):
    mapping = {c["id"]: c for c in cases}
    with path.open("x", encoding="utf-8") as out, path.with_suffix(".key.jsonl").open("x", encoding="utf-8") as key:
        for pair, tags in blind_pairs(rows, mapping):
            print(json.dumps(pair, ensure_ascii=False), file=out)
            print(json.dumps(dict(tags, digest=fingerprint(pair))), file=key)


def output_path(suite, mode):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    OUTPUT.mkdir(exist_ok=True, parents=True)
    return OUTPUT / f"{suite}-{stamp}.{mode}.jsonl"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=(*SUITES, "risks", "all"))
    parser.add_argument("--seed", type=int, default=1291)
    parser.add_argument("--review-rebuilt", action="store_true",
                        help="With --selector, write anonymous rebuilt outputs and controls for review.")
    parser.add_argument("--against", type=Path,
                        help="Compare --selector with a saved offline snapshot for the same inputs.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--baselines", action="store_true",
                      help="Show all, show none and local bidirectional entailment on unedited proposals.")
    mode.add_argument("--selector", choices=("actual", "unavailable", "agree"),
                      help="Offline selection with the local model, no model or unconditional agreement.")
    mode.add_argument("--live", action="store_true", help="Send this synthetic suite to the configured API. Costs apply.")
    mode.add_argument("--replay", type=Path, help="Reprocess one captured run without network access.")
    mode.add_argument("--blind", type=Path, nargs="+", help="Create one shuffled review and a separate key.")
    mode.add_argument("--score", type=Path, help="Score a completed run offline.")
    mode.add_argument("--compare", nargs=2, type=Path, action="append", metavar=("BEFORE", "AFTER"),
                      help="Compare two offline replays of one capture. Repeat for another capture.")
    args = parser.parse_args()
    if args.review_rebuilt and not args.selector:
        parser.error("--review-rebuilt requires --selector")
    if args.against and not args.selector:
        parser.error("--against requires --selector")
    if args.suite == "all" and not (args.selector or args.baselines):
        parser.error("The combined corpus is offline only. Use --selector or --baselines.")
    cases = load_suite(args.suite)
    digest = fingerprint(cases)
    print(f"{args.suite} {len(cases)} cases {digest}")
    if args.baselines:
        meaning_model.warmup()
        print(meaning_model.model_status())
        print(json.dumps(baseline_report(cases), indent=2))
        return
    if args.selector:
        rebuilt = []
        decisions = {}
        status = args.selector
        if args.selector == "actual":
            meaning_model.warmup()
            status = meaning_model.model_status()
            result = risk_report(cases, rebuilt=rebuilt, decisions=decisions)
        else:
            forced = (1., 1.) if args.selector == "agree" else None
            with patch("backend.meaning_check.entailment", return_value=forced):
                result = risk_report(cases, rebuilt=rebuilt, decisions=decisions)
        snapshot = dict(suite_digest=digest, selector=args.selector, meaning=status, decisions=decisions)
        delta = compare_decisions(json.loads(args.against.read_text(encoding="utf-8")), snapshot) if args.against else {}
        path = output_path(args.suite, "selector").with_suffix(".json")
        with path.open("x", encoding="utf-8") as out:
            json.dump({**snapshot, "report": result}, out, indent=2)
        print(status, path)
        print(json.dumps({k: v for k, v in result.items() if k != "inspect"}, indent=2))
        if delta:
            print(json.dumps(delta, indent=2))
        if args.review_rebuilt and rebuilt:
            path = output_path(args.suite, "rebuilt")
            write_review(rebuilt, cases, path)
            print(path)
        if result["outcomes"]["leaked"] or delta.get("lost"):
            raise SystemExit(1)
        return
    if args.suite == "risks":
        if args.live or args.replay or args.blind or args.score or args.compare:
            parser.error("Risk controls are offline only")
        print(json.dumps(risk_report(cases), indent=2))
        return
    if args.compare:
        runs = [tuple(index_rows(read_rows(file), cases) for file in pair) for pair in args.compare]
        print(json.dumps(compare_paired(cases, runs), indent=2))
        return
    if args.score:
        print(json.dumps(summary(read_rows(args.score), cases), indent=2))
        return
    if not (args.live or args.replay or args.blind):
        print(json.dumps(guard_report(cases), indent=2))
        return
    if args.blind:
        path = output_path(args.suite, "review")
        write_blind(args.blind, cases, path)
        print(path)
        return
    if args.live and not config.API_KEY:
        parser.error("Configure an API key for a paid run")
    captured = index_rows(read_rows(args.replay), cases, require_live=True) if args.replay else {}
    meaning_model.warmup()
    mode = "replay" if captured else "live"
    path = output_path(args.suite, mode)
    print(path, flush=True)
    rows = []
    ordered = cases.copy()
    Random(args.seed).shuffle(ordered)
    with path.open("x", encoding="utf-8") as out:
        for case in ordered:
            replay = captured.get(case["id"])
            row = evaluate(case, replay=replay)
            row.update(suite_digest=digest, mode=mode, seed=args.seed, meaning=meaning_model.model_status(),
                       model=replay["model"] if replay else config.MODEL)
            print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
            rows.append(row)
            print(len(rows), case["id"], row["s"], "ok" if row["feedback"]["available"] else "unavailable",
                  flush=True)
    print(json.dumps(summary(rows, cases), indent=2))


if __name__ == "__main__":
    main()
