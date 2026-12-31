"""Offline invariants for the frozen synthetic Practice benchmark."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from . import feedback_suite as suite
from .feedback_edits import build_edits
from .feedback_guard import normalize_spoken_text_for_similarity as normalize
from .feedback_quality import correction_coverage
from .feedback_stream_test import FOCUSED


# A changed evaluation set is a new baseline. Never silently compare its scores.
DIGESTS = {
    "development": "cc4e1e1c35cfe2574b4ff6b6f99a35158d98d2a47b46f1649c6072a66c649df7",
    "regression": "78beabae9e3289bf0e0d5197e08b72607bde3e25268c99cf28b3ebde75fc74b2",
    "levels": "4b84ea8e34fd71a6edd71ea2749618c78c5578641be725c1301b5acc10b0be41",
    "transfer": "a93a01faf98cef45bac424df1b5719608b602cde5bae0c4abf946622021db6f5",
    "confirmation": "131edf924ab9eda432f61f7f3822293d1d87af7a289078debeee8765cd51b2d0",
    "range": "f8b5618e5993d20e9d22e403070f14b992b2141c1b00775efb3a0266aed4d1f3",
    "boundaries": "6397402a2c4062011d8201f570c0a2a43dd74f98e82d79f8201b9d5045c51f25",
    "reserve": "bf832cce132c42b1c0d47a9185e673d7a8bd1a0cd2f2c392ff7009668e112204",
    "mixed": "3ed77584867c59358fa746f8e81b8e18309125c7bbd58348572ab03ffd4916c9",
    "spontaneous": "78b712154880c3a65808c19662546389f7804a0f5eaa8c4c997e39cefc838637",
    "field": "578e2b4e9702c9fafda0b39e31d3ffccd5d170b33df3e6b4eb05bf5c0e8da066",
    "risks": "8ceb57ff1760c6531e45f4cde2bde6610e61582124d96992f847f9080b76b0ef",
}


class SuiteTests(unittest.TestCase):
    def test_frozen_splits_and_disjoint_answers(self):
        self.assertEqual(set(DIGESTS), {*suite.SUITES, "risks"})
        seen = {key: set() for key in ("id", "answer", "question")}
        for name, digest in DIGESTS.items():
            cases = suite.load_suite(name)
            self.assertEqual(suite.fingerprint(cases), digest, name)
            for key, previous in seen.items():
                values = [normalize(c[key]) for c in cases if key in c]
                self.assertTrue(previous.isdisjoint(values), (name, key))
                previous.update(values)
                if key != "question":
                    self.assertEqual(len(values), len(set(values)), (name, key))
        risks = suite.load_suite("risks")
        self.assertEqual(len(risks), 24)
        for case in risks:
            self.assertEqual(len({case["answer"], case["reference"], *case["risks"].values()}), 5)

    def test_same_question_same_source_five_different_needs(self):
        cases = suite.load_suite("levels")
        self.assertEqual(len(cases), 40)
        for question in {c["question"] for c in cases}:
            group = [c for c in cases if c["question"] == question]
            self.assertEqual(len({(c["phase"], c["source"]) for c in group}), 1)
            self.assertEqual(Counter(c["expect"] for c in group),
                             Counter(["clean", "fix", "polish", "insufficient", "off_topic"]))
        self.assertEqual(len({(c["phase"], c["source"]) for c in cases}), 8)
        for c in cases:
            if c["phase"] == "part2_long" and c["expect"] in {"clean", "fix", "polish"}:
                self.assertGreaterEqual(len(c["answer"].split()), 120)

    def test_reserve_crosses_answer_needs_with_phase_and_source(self):
        cases = suite.load_suite("reserve")
        self.assertEqual(Counter((c["phase"], c["source"], c["expect"]) for c in cases),
                         Counter((phase, source, need)
                                 for phase in ("part1", "part2_long", "part2_followup", "part3")
                                 for source in ("text", "audio") for need in ("fix", "polish", "clean")))
        for case in cases:
            if case["phase"] == "part2_long":
                self.assertGreaterEqual(len(case["answer"].split()), 120)

    def test_corrections_and_style_are_independent(self):
        cases = suite.load_suite("mixed")
        self.assertEqual(Counter((c["phase"], c["source"], c["need"]) for c in cases),
                         Counter({(phase, source, need): 2
                                  for phase in ("part1", "part2_long", "part2_followup", "part3")
                                  for source in ("text", "audio") for need in ("mixed", "repair", "polish", "clean")}))
        for question in {c["question"] for c in cases}:
            family = {c["need"]: c for c in cases if c["question"] == question}
            self.assertEqual(set(family), {"mixed", "repair", "polish", "clean"})
            self.assertEqual(family["mixed"]["fixes"], family["repair"]["fixes"])
            for name, target in (("mixed", "polish"), ("repair", "clean")):
                c = family[name]
                fixed = c["answer"]
                for old, (new,) in c["fixes"].items():
                    self.assertEqual(fixed.count(old), 1, c["id"])
                    fixed = fixed.replace(old, new)
                self.assertEqual(fixed, c["corrected"])
                self.assertEqual(fixed, family[target]["answer"])
                self.assertEqual(c["reference"], family["clean"]["answer"])
                edits = build_edits(c["answer"], fixed, tuple((k, v[0]) for k, v in c["fixes"].items()))
                coverage = correction_coverage(c, {"available": True, "edits": [e.model_dump() for e in edits]})
                self.assertEqual(coverage["covered"], len(c["fixes"]))
            if family["clean"]["phase"] == "part2_long":
                self.assertTrue(all(len(c["answer"].split()) >= 120 for c in family.values()))

    def test_unseen_scenarios_have_independent_grammar_and_style_references(self):
        fresh = suite.load_suite("spontaneous")
        field = suite.load_suite("field")
        self.assertEqual(Counter(c["need"] for c in fresh), dict(mixed=16, polish=8, repair=4, clean=4))
        self.assertEqual(Counter(c["need"] for c in field), dict(mixed=12, polish=4, repair=4, clean=4))
        cases = fresh + field
        self.assertEqual(len({case["question"] for case in cases}), 56)
        for c in cases:
            fixed = c["answer"]
            for old, (new,) in c.get("fixes", {}).items():
                self.assertEqual(fixed.count(old), 1)
                fixed = fixed.replace(old, new)
            self.assertEqual(fixed, c["corrected"])
            self.assertEqual(c["need"] in {"mixed", "polish"}, fixed != c.get("reference", fixed))
            if c["phase"] == "part2_long":
                self.assertGreaterEqual(len(c["answer"].split()), 120)

    def test_marking_keys_reachable_without_publishing_to_the_model(self):
        for name in ("levels", "transfer", "confirmation", "range", "boundaries", "reserve", "spontaneous", "field"):
            for c in suite.load_suite(name):
                if c["expect"] != "fix":
                    self.assertNotIn("fixes", c)
                    continue
                for old, choices in c["fixes"].items():
                    self.assertIn(normalize(old), normalize(c["answer"]), c["id"])
                    self.assertIsInstance(choices, list)
                    self.assertTrue(any(normalize(v) in normalize(c["reference"]) for v in choices), c["id"])
                pairs = tuple((old, choices[0]) for old, choices in c["fixes"].items())
                edits = build_edits(c["answer"], c["reference"], pairs)
                counts = correction_coverage(c, {"available": True, "edits": [e.model_dump() for e in edits]})
                self.assertEqual((counts["covered"], counts["unverified"]), (len(pairs), 0), c["id"])

    def test_replay_is_offline_and_rejects_prompt_drift(self):
        case = suite.load_suite("levels")[0]
        with patch.object(suite.feedback_service, "request_feedback", return_value=FOCUSED) as request:
            live = suite.evaluate(case)
            request.assert_called_once()
            for key in ("reference", "contrast", "id"):
                self.assertNotIn(case[key], str(request.call_args))
            replay = suite.evaluate(case, replay=live)
            self.assertEqual(live["feedback"], replay["feedback"])
            with self.assertRaises(ValueError):
                suite.evaluate(case, replay={**live, "prompts": ["different"]})
            request.assert_called_once()

    def test_failed_rows_count_as_misses_and_replays_do_not_measure_api_latency(self):
        cases = suite.load_suite("levels")[:2]
        rows = [dict(id=c["id"], suite_digest=suite.fingerprint(cases), mode="live", prompts=["hash"],
                     response="answer", feedback={"available": False}, s=100) for c in cases]
        rows[1].update(feedback={"available": True, "coverage": "direct"}, s=2.4)
        result = suite.summary(rows, cases)
        self.assertEqual(result["seconds"], {"api_completions": 1, "p50": 2.4, "p95": 2.4})
        group = result["by_expectation"]["fix"]
        self.assertEqual((group["available"], group["targets"], group["covered"]), (0, 2, 0))
        self.assertEqual(result["flags"]["unavailable"], 1)
        for batch in (rows[:1], rows * 2, [{**rows[0], "suite_digest": "other"}, rows[1]]):
            with self.assertRaises(ValueError):
                suite.summary(batch, cases)
        rows[1]["mode"] = "replay"
        self.assertEqual(suite.summary(rows, cases)["seconds"]["api_completions"], 0)
        with self.assertRaises(ValueError):
            suite.index_rows(rows, cases, require_live=True)

    def test_separate_repair_view_preserves_historical_payload_counts(self):
        cases = suite.load_suite("levels")[:1]
        feedback = dict(available=True, corrected_version="She works.", natural_version="She works",
                        correction_only=True)
        row = dict(id=cases[0]["id"], suite_digest=suite.fingerprint(cases), mode="replay",
                   feedback=feedback)
        def views():
            counts = suite.summary([row], cases)["by_expectation"]["fix"]
            return counts["shown"], counts["corrected_view"], counts["natural_view"]

        self.assertEqual(views(), (1, 1, 0))
        feedback.update(natural_version=None, correction_only=False)
        self.assertEqual(views(), (0, 1, 0))
        feedback.update(natural_version="She has a job.")
        self.assertEqual(views(), (1, 1, 1))

    def test_rebuilt_output_is_reviewed_not_automatically_counted_as_safe(self):
        case = suite.load_suite("risks")[0]
        with patch.object(suite, "select_natural", return_value=("another suggestion", "", None)):
            outcomes = suite.risk_report([case])["outcomes"]
        self.assertEqual(outcomes, {"other_positive": 1, "review_negative": 3})

    def test_unreliable_local_judge_cannot_authorise_a_known_counterexample(self):
        # These splits have been evaluated and now guard future changes.
        with patch("backend.meaning_check.entailment", return_value=(1., 1.)):
            for name in (*suite.SUITES, "risks"):
                for c in suite.load_suite(name):
                    if not c.get("reference"):
                        continue
                    for bad in (c.get("risks") or {"contrast": c["contrast"]}).values():
                        with self.subTest(suite=name, case=c["id"]):
                            selected, _, _ = suite.select_natural(
                                c["answer"], bad, None, c["source"], question=c.get("question", ""),
                                allow_original_sentences=True,
                            )
                            if selected:
                                self.assertNotEqual(suite.control_key(selected), suite.control_key(bad))

    def test_blind_combined_run_deduplicates_across_versions(self):
        cases = suite.load_suite("levels")[:1]
        c = cases[0]
        row = {"id": c["id"], "suite_digest": suite.fingerprint(cases),
               "feedback": {"natural_version": c["reference"]}}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "result.jsonl"
            path.write_text(json.dumps(row), encoding="utf-8")
            report = Path(directory) / "blind.jsonl"
            suite.write_blind([path, path], cases, report)
            items = suite.read_rows(report)
            self.assertEqual(len(items), 2)
            self.assertTrue(all(set(x) == {"n", "question", "original", "suggestion"} for x in items))
            self.assertIn(["reference", "run1-final", "run2-final"],
                          [x["sources"] for x in suite.read_rows(report.with_suffix(".key.jsonl"))])


if __name__ == "__main__":
    unittest.main()
