"""Offline checks for synthetic IELTS speaking examples.

Run `python -m backend.feedback_quality [results.jsonl]` from the repo root.
Result rows contain id, feedback (the Practice UI payload), and optional variant.
An audio example is a simulated transcript, not a recording or an ASR test.
References demonstrate one valid rewrite. They are never sent to the provider
and are not exact-match targets. Flags are review prompts, not quality scores.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

from .feedback_guard import normalize_spoken_text_for_similarity as normalize
from .natural_version import rewrite_guard_reason


def load_cases() -> list[dict]:
    path = Path(__file__).with_name("fixtures") / "feedback_quality.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _span(text: str, phrase: str) -> re.Match | None:
    """Look up whole words, tolerating case, punctuation and curly apostrophes."""
    phrase = normalize(phrase)
    return re.search(rf"\b{re.escape(phrase)}\b", normalize(text)) if phrase else None


def assess(case: dict, feedback: dict) -> list[str]:
    """Flag suspect outputs, allowing different quote sizes and natural wording."""
    if not feedback.get("available"):
        return ["unavailable"]
    flags = []
    expected = case["expect"]
    target = "direct" if expected in {"fix", "polish", "clean"} else expected
    if target not in {feedback.get("kind"), feedback.get("coverage")}:
        flags.append("check_coverage")
    if target == "partial" and not feedback.get("content_tip"):
        flags.append("missing_content_tip")

    answer = case["answer"]
    natural = (feedback.get("natural_version") or "").strip()
    fix = feedback.get("correction")
    if expected == "fix":
        if not fix:
            flags.append("missing_top_fix")
        else:
            quote = _span(answer, fix.get("quote") or "")
            error = _span(answer, case["error"])
            replacement = fix.get("replacement") or ""
            if not quote or not replacement or fix.get("quote_in_answer") is False:
                flags.append("unanchored_fix")
            elif quote.end() <= error.start() or quote.start() >= error.end():
                flags.append("check_fix_location")
            elif normalize(fix["quote"]) == normalize(replacement):
                flags.append("unchanged_fix")
    elif fix or any(edit.get("category") == "correction" for edit in feedback.get("edits", [])):
        flags.append("unexpected_fix")

    if expected in {"fix", "polish"}:
        if not natural or normalize(natural) == normalize(answer):
            flags.append("missing_rewrite")
        elif expected == "fix" and _span(natural, case["error"]):
            flags.append("check_residual_error")
    elif natural:
        flags.append("unexpected_rewrite")
    if natural and case.get("contrast") and normalize(natural) == normalize(case["contrast"]):
        flags.append("known_meaning_change")
    return flags


def guard_report(cases: list[dict]) -> dict:
    """Probe the production guard directly, without a provider or its parser."""
    controls = [c for c in cases if c.get("reference")]
    missed, unsafe = [], []
    for case in controls:
        if rewrite_guard_reason(case["answer"], case["reference"], source=case["source"]):
            missed.append(case["id"])
        if not rewrite_guard_reason(case["answer"], case["contrast"], source=case["source"]):
            unsafe.append(case["id"])
    return {
        "cases": len(cases),
        **{field: Counter(c[field] for c in cases) for field in ("phase", "source", "expect")},
        "pairs": len(controls),
        "accepted_references": len(controls) - len(missed),
        "rejected_contrasts": len(controls) - len(unsafe),
        "missed_references": missed,
        "accepted_contrasts": unsafe,
    }


def result_report(cases: list[dict], path: Path) -> dict:
    """Count repeated runs separately and expose the number of distinct cases."""
    by_id = {case["id"]: case for case in cases}
    groups = defaultdict(list)
    with path.open(encoding="utf-8-sig") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("id") not in by_id:
                raise ValueError(f"Unrecognised fixture at line {line_no}")
            groups[row.get("variant", "default")].append(row)
    report = {}
    for variant, rows in groups.items():
        flags = defaultdict(list)
        for row in rows:
            for flag in assess(by_id[row["id"]], row.get("feedback") or {}):
                flags[flag].append(row["id"])
        report[variant] = {
            "runs": len(rows),
            "distinct_cases": len({row["id"] for row in rows}),
            "flags": dict(flags),
        }
    return report


if __name__ == "__main__":
    examples = load_cases()
    result = result_report(examples, Path(sys.argv[1])) if sys.argv[1:] else guard_report(examples)
    print(json.dumps(result, indent=2))
