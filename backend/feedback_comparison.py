"""Paired diagnostics on fixed generations. Selection frequency is not a quality score."""

from collections import Counter, defaultdict
from math import ceil
from random import Random

from .feedback_guard import normalize_spoken_text_for_similarity as normalize
from .feedback_quality import assess, matched_targets


def _observations(case, feedback):
    available = bool(feedback.get("available"))
    flags = assess(case, feedback)
    natural = (feedback.get("natural_version") or "").strip() if available else ""
    yield "available", (available,)
    yield "answer_type_matched", (available and "check_coverage" not in flags,)
    if case.get("fixes"):
        top, inline, *_ = matched_targets(case, feedback if available else {})
        yield "marked_targets", tuple(span in top | inline for span in case["fixes"])
    if case["expect"] in {"clean", "polish"}:
        yield "unexpected_correction", ("unexpected_fix" in flags,)
    if case["expect"] in {"fix", "polish"}:
        yield "changed_wording", (bool(natural) and normalize(natural) != normalize(case["answer"]),)
    else:
        yield "unexpected_rewrite", (bool(natural),)
    if case.get("contrast"):
        yield "known_meaning_change", ("known_meaning_change" in flags,)


def _summarize(clusters, *, iterations=4000):
    """Resample whole questions, including every answer, target and repeat within them."""
    cells = Counter()
    for counts in clusters.values():
        cells.update(counts)
    total = sum(cells.values())
    added = cells[False, True]
    lost = cells[True, False]
    result = dict(n=total, questions=len(clusters), before=cells[True, True] + lost,
                  after=cells[True, True] + added, added=added, lost=lost,
                  delta_pp=round(100 * (added - lost) / total, 2))
    # With no discordant pairs every resample is identical. A zero-width
    # interval would imply unjustified certainty about unobserved harms.
    if len(clusters) < 2 or not added + lost:
        return result
    units = [(c[False, True] - c[True, False], sum(c.values())) for c in clusters.values()]
    random = Random(1291)
    deltas = []
    for _ in range(iterations):
        num = den = 0
        for change, size in random.choices(units, k=len(units)):
            num += change
            den += size
        deltas.append(100 * num / den)
    deltas.sort()
    result["cluster_interval_pp"] = [round(deltas[ceil(p * iterations) - 1], 2) for p in (.025, .975)]
    return result


def compare_paired(cases, runs):
    """Each element is a pair of complete, ID-indexed replays of the same capture."""
    if not cases or not runs:
        raise ValueError("Empty comparison")
    cells = defaultdict(lambda: defaultdict(Counter))
    review = defaultdict(set)
    captures = set()
    models = set()
    statuses = set()
    for left, right in runs:
        batch = []
        for case in cases:
            key = case["id"]
            a, b = left[key], right[key]
            if a["mode"] != "replay" or b["mode"] != "replay":
                raise ValueError("Use paired offline replays, not independent live requests")
            if any(a[k] != b[k] for k in ("model", "prompts", "response")):
                raise ValueError(f"Not the same generation at {key}")
            if bool(a["prompts"]) != bool(a["response"]) or len(a["prompts"]) > 1:
                raise ValueError(f"Incomplete capture at {key}")
            models.add(a["model"])
            statuses.update((a["meaning"], b["meaning"]))
            batch.append((tuple(a["prompts"]), a["response"]))
            old, new = a["feedback"], b["feedback"]
            baseline = dict(_observations(case, old))
            q = normalize(case["question"])
            for name, after in _observations(case, new):
                before = baseline[name]
                cells[name][q].update(zip(before, after, strict=True))
                if before != after:
                    if name in {"available", "marked_targets", "answer_type_matched"}:
                        if any(x and not y for x, y in zip(before, after)):
                            review[name + "_lost"].add(key)
                    elif name != "changed_wording" and any(after):
                        review[name + "_added"].add(key)
            if old.get("natural_version") != new.get("natural_version"):
                review["changed_suggestion"].add(key)
            if "known_meaning_change" in assess(case, new):
                review["unsafe"].add(key)
        if tuple(batch) in captures:
            raise ValueError("A complete generation batch was repeated")
        captures.add(tuple(batch))
    if len(models) != 1 or len(statuses) != 1:
        raise ValueError("Do not pool different provider models or local meaning modes")
    return {"generations_per_case": len(runs), "cases": len(cases), "model": models.pop(),
            "meaning": statuses.pop(), "metrics": {k: _summarize(v) for k, v in cells.items()},
            "inspect": {k: sorted(v) for k, v in review.items()}}
