"""Offline domain-shift probes. Accept only pinned public files, never call the provider."""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from . import meaning_model
from .natural_version import rewrite_guard_reason, select_natural


# keisks/jfleg @ ee06ff806a208aba815ac45313f4e750a48330a5, test/
JFLEG = {
    "test.src": "893db119162487aa7f956b65978453576919e6797cd6c1955f93b7a8b9f4bbd8",
    "test.ref0": "875953280a3ea1dea2827337b1778c0105f0c0aa79f2517a6e0e42db5e5e170c",
    "test.ref1": "190d3398f2765f54a39b5489d1e96c483412a656086c731f8712ad0591087d80",
    "test.ref2": "0e3c6abe934ccd16c9dffb2fd889d6f55afc3ad13a63c1e148c720bb4e99046b",
    "test.ref3": "19f49de6eff813b26505ecf756c20dc301aeb80696696b01ca950298f6e58441",
}
# google-research-datasets/paws @ 161ece9501cf0a11f3e48bd356eaa82de46d6a09, labeled_final/test
PAWS = "ae342ff12bb84b84b95f468abf5db6cb7c7bd578271299fe9c99be75b8132f4d"


def verified(path, digest):
    content = path.read_bytes()
    if sha256(content).hexdigest() != digest:
        raise ValueError(f"Unexpected input hash for {path.name}. Check the pinned revision and line endings.")
    return content


def jfleg_data(directory):
    columns = [verified(directory / file, digest).decode("utf-8").splitlines()
               for file, digest in JFLEG.items()]
    if any(len(column) != 747 for column in columns):
        raise ValueError("Expected 747 lines in each JFLEG file")
    return zip(*columns)


def paws_data(path):
    verified(path, PAWS)
    try:
        import duckdb  # Optional local reader only for PAWS
    except ImportError as exc:
        raise RuntimeError("This probe requires DuckDB in the evaluation environment") from exc
    rows = duckdb.read_parquet(str(path)).order("id").fetchall()
    if len({row[0] for row in rows}) != 8000 or Counter(r[-1] for r in rows) != {1: 3536, 0: 4464}:
        raise ValueError("Unexpected PAWS test split")
    return rows


def probe(answer, suggestion):
    reason = rewrite_guard_reason(answer, suggestion)
    displayed, _, _ = select_natural(answer, suggestion, None, "text", allow_original_sentences=True)
    return reason is None, "exact" if displayed == suggestion else "rebuilt" if displayed else "abstained"


def spelling(text):
    return re.findall(r"\w+", text.casefold())


def jfleg_report(data):
    """Keep the four slots for pair counts, then count each source at most once."""
    stats = Counter()
    for original, *refs in data:
        stats["sources"] += 1
        different = set()
        hits = set()
        for ref in refs:
            stats["slots"] += 1
            if original == ref:
                stats["identical"] += 1
                continue
            if spelling(original) == spelling(ref):
                stats["case_spacing_or_punctuation"] += 1
                continue
            accepted, status = probe(original, ref)
            stats["changed"] += 1
            stats["direct"] += int(accepted)
            stats[status] += 1
            different.add(ref)
            if status == "exact":
                hits.add(ref)
        stats["eligible_sources"] += int(bool(different))
        stats["sources_with_exact"] += int(bool(hits))
        stats["distinct_changed"] += len(different)
        stats["distinct_exact"] += len(hits)
    return stats


def paws_report(data):
    """A rebuilt sentence has no benchmark label and is never counted as an exact pass."""
    by_label = {"equivalent": Counter(), "different": Counter()}
    for _, original, suggestion, label in data:
        counts = by_label["equivalent" if label else "different"]
        accepted, status = probe(original, suggestion)
        counts["pairs"] += 1
        counts["direct"] += int(accepted)
        counts[status] += 1
    return by_label


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jfleg", type=Path, help="Local directory containing the five JFLEG test files")
    parser.add_argument("--paws", type=Path, help="Local PAWS-Wiki labeled_final test parquet")
    args = parser.parse_args()
    if not args.jfleg and not args.paws:
        parser.error("Supply at least one test source")
    meaning_model.warmup()
    result = {"meaning": meaning_model.model_status()}
    if args.jfleg:
        result["jfleg"] = jfleg_report(jfleg_data(args.jfleg))
    if args.paws:
        result["paws"] = paws_report(paws_data(args.paws))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
