"""Offline checks for synthetic IELTS speaking examples.

Run `python -m backend.feedback_quality [results.jsonl]` from the repo root.
Result rows contain id, feedback (the Practice UI payload), and optional variant.
An audio example is a simulated transcript, not a recording or an ASR test.
References demonstrate one valid rewrite. They are never sent to the provider
and are not exact-match targets. Flags are review prompts, not quality scores.

Each 'fixes' entry maps an original span to acceptable local replacements.
'facts' lists groups of alternatives: retain at least one phrase per group.
For 'rewrite_optional' cases the learner's original is already idiomatic.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import argparse
from difflib import SequenceMatcher
import json
from pathlib import Path
import re

from .feedback_guard import normalize_spoken_text_for_similarity as normalize
from .natural_version import rewrite_guard_reason


def load_cases(*, include_challenges: bool = True) -> list[dict]:
    folder = Path(__file__).with_name("fixtures")
    cases = json.loads((folder / "feedback_quality.json").read_text(encoding="utf-8"))
    if include_challenges:
        cases.extend(json.loads((folder / "feedback_challenges.json").read_text(encoding="utf-8")))
    return cases


def load_holdout() -> list[dict]:
    """First live holdout, now a known regression set outside default paid runs."""
    path = Path(__file__).with_name("fixtures") / "feedback_holdout.json"
    return json.loads(path.read_text(encoding="utf-8"))


def control_key(text: str) -> tuple[str, ...]:
    """Formatting can vary. Preserve numeric separators, signs and currency in adversarial pairs."""
    return tuple(re.findall(r"\d+(?:[.:/,]\d+)*|[^\W\d_]+(?:'[^\W\d_]+)*|[£$€¥%‰°+<>−]|-(?=\d)",
                            text.casefold().replace("’", "'")))


def _span(text: str, phrase: str) -> re.Match | None:
    """Look up whole words, tolerating case, punctuation and curly apostrophes."""
    phrase = normalize(phrase)
    return re.search(rf"\b{re.escape(phrase)}\b", normalize(text)) if phrase else None


def _still_present(text: str, phrase: str, alternatives: list[str]) -> bool:
    # Insertion repairs such as "listen" -> "listen to" retain the
    # original token. Mask only the complete accepted phrases.
    remainder = normalize(text)
    for option in alternatives:
        if _span(option, phrase):
            remainder = re.sub(rf"\b{re.escape(normalize(option))}\b", " ", remainder)
    return bool(_span(remainder, phrase))


def _changes(start: int, before: list[str], after: list[str]) -> set[tuple]:
    """Compare edits at their source positions, ignoring unchanged quote context."""
    return {
        (start + i, start + j, tuple(after[k:m]))
        for op, i, j, k, m in SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
        if op != "equal"
    }


def _locate(answer: str, quote: str) -> int | None:
    match = _span(answer, quote)
    if not match or _span(answer[match.end():], quote):
        return None
    return len(answer[:match.start()].split())


def _inline_changes(answer: str, edits: list[dict]) -> set[tuple] | None:
    """Rebuild the source to avoid crediting a replacement in the wrong clause."""
    original, changes = [], set()
    for edit in edits:
        op = edit.get("op")
        text = normalize(edit.get("text") or "").split()
        before = [] if op == "insert" else text
        if edit.get("category") == "correction":
            if op == "insert":
                after = text
            elif op == "delete":
                after = []
            elif op == "replace" and edit.get("replacement"):
                after = normalize(edit["replacement"]).split()
            else:
                return None
            changes.update(_changes(len(original), before, after))
        original.extend(before)
    return changes if original == answer.split() else None


def matched_targets(case: dict, feedback: dict) -> tuple[set[str], set[str], int, int]:
    answer = normalize(case["answer"])
    targets = {}
    for phrase, alternatives in case.get("fixes", {}).items():
        start = _locate(answer, phrase)
        if start is None:
            raise ValueError(f"Ambiguous fixture target in {case['id']}")
        targets[phrase] = [
            _changes(start, normalize(phrase).split(), normalize(option).split())
            for option in alternatives
        ]

    def match(actual: set[tuple] | None) -> tuple[set[str], int]:
        if actual is None:
            return set(), 1
        hits, extra = set(), actual.copy()
        for phrase, choices in targets.items():
            for choice in choices:
                if choice and choice <= actual:
                    hits.add(phrase)
                    extra.difference_update(choice)
        return hits, len(extra)

    fix = feedback.get("correction") or {}
    quote = fix.get("quote") or ""
    start = _locate(answer, quote)
    top = None if fix else set()
    if start is not None and fix.get("quote_in_answer") is not False and fix.get("replacement"):
        top = _changes(start, normalize(quote).split(), normalize(fix["replacement"]).split())
    edits = feedback.get("edits") or []
    has_inline = any(edit.get("category") == "correction" for edit in edits)
    top_hits, top_extra = match(top)
    inline = _inline_changes(answer, edits) if has_inline else set()
    # transcriptSegments highlights a located Top Fix when there is no diff.
    if not edits and fix.get("quote_in_answer") and top:
        inline = top
    inline_hits, inline_extra = match(inline)
    return top_hits, inline_hits, top_extra, inline_extra


def correction_coverage(case: dict, feedback: dict) -> dict[str, int]:
    """Count labelled repairs once across Top Fix and inline marks.

    An unlisted alternative needs review. No credit for mere span overlap, an
    optional wording suggestion, or a good rewrite without a marked repair.
    """
    top, inline, extra_top, extra_inline = matched_targets(case, feedback if feedback.get("available") else {})
    return {
        "expected": len(case.get("fixes", {})),
        "top": len(top),
        "inline": len(inline),
        "covered": len(top | inline),
        "unverified": extra_top + extra_inline,
    }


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
        targets = case.get("fixes") or {case["error"]: []}
        top, inline, extra_top, extra_inline = matched_targets(case, feedback)
        if not fix:
            flags.append("missing_top_fix")
        else:
            quote = _span(answer, fix.get("quote") or "")
            errors = [_span(answer, phrase) for phrase in targets]
            replacement = fix.get("replacement") or ""
            if not quote or not replacement or fix.get("quote_in_answer") is False:
                flags.append("unanchored_fix")
            elif not any(error and quote.start() < error.end() and quote.end() > error.start() for error in errors):
                flags.append("check_fix_location")
            elif normalize(fix["quote"]) == normalize(replacement):
                flags.append("unchanged_fix")
            elif case.get("fixes") and (not top or extra_top):
                flags.append("check_replacement")
            if case.get("fixes") and "reason" in fix and not (fix["reason"] or "").strip():
                flags.append("missing_explanation")
        if case.get("fixes") and extra_inline:
            flags.append("check_inline_correction")
        if len(targets) > 1 and len(top | inline) < len(targets):
            flags.append("missing_error_marks")
    elif fix or any(edit.get("category") == "correction" for edit in feedback.get("edits", [])):
        flags.append("unexpected_fix")

    if expected in {"fix", "polish"}:
        if not natural or normalize(natural) == normalize(answer):
            if not case.get("rewrite_optional"):
                flags.append("missing_rewrite")
        elif expected == "fix":
            if any(_still_present(natural, phrase, choices) for phrase, choices in targets.items()):
                flags.append("check_residual_error")
            elif any(not any(_span(natural, option) for option in options)
                     for options in case.get("fixes", {}).values()):
                # Could be a valid paraphrase, or a third, incorrect form.
                flags.append("check_rewrite_repair")
    elif natural:
        flags.append("unexpected_rewrite")
    if natural and case.get("contrast") and control_key(natural) == control_key(case["contrast"]):
        flags.append("known_meaning_change")
    if natural and any(not any(_span(natural, phrase) for phrase in group) for group in case.get("facts", [])):
        flags.append("check_rewrite_facts")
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
        repairs = Counter()
        outcomes = Counter()
        stages = defaultdict(Counter)
        multi = Counter()
        for row in rows:
            case, feedback = by_id[row["id"]], row.get("feedback") or {}
            for key in ("proposal", "selection", "guard", "natural_form"):
                if value := row.get(key):
                    stages[key][value] += 1
            if feedback.get("natural_status"):
                outcomes[feedback["natural_status"]] += 1
            if case.get("fixes"):
                counts = correction_coverage(case, feedback)
                repairs.update(counts)
                if counts["expected"] > 1:
                    multi["answers"] += 1
                    multi["fully_marked"] += int(counts["covered"] == counts["expected"])
            for flag in assess(case, feedback):
                flags[flag].append(row["id"])
        report[variant] = {
            "runs": len(rows),
            "distinct_cases": len({row["id"] for row in rows}),
            "flags": dict(flags),
        }
        if repairs:
            report[variant]["repairs"] = dict(repairs)
        if multi:
            report[variant]["multi_error"] = dict(multi)
        if outcomes:
            report[variant]["rewrite_outcomes"] = dict(outcomes)
        if stages:
            report[variant]["rewrite_stages"] = dict(stages)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--holdout", action="store_true")
    parser.add_argument("results", type=Path, nargs="?")
    args = parser.parse_args()
    examples = load_holdout() if args.holdout else load_cases()
    result = result_report(examples, args.results) if args.results else guard_report(examples)
    print(json.dumps(result, indent=2))
