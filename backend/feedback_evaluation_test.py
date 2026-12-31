"""Benchmark scoring checks. All examples here are synthetic and offline."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import sys
from unittest.mock import patch

from . import feedback_external as external
from . import feedback_ratings as ratings
from . import feedback_suite as suite
from .feedback_comparison import compare_paired


def _run(case, **fields):
    row = dict(model="test-model", mode="replay", prompts=["same"], response="one", meaning="ready",
               feedback={"available": True, "coverage": "direct"})
    return {case["id"]: {**row, **fields}}


class ComparisonTests(unittest.TestCase):
    def test_combined_corpus_cannot_start_a_live_run(self):
        from contextlib import redirect_stderr
        from io import StringIO

        with patch.object(sys, "argv", ["benchmark", "all", "--live"]), redirect_stderr(StringIO()), \
                patch.object(suite, "evaluate") as call, self.assertRaises(SystemExit) as stopped:
            suite.main()
        self.assertEqual(stopped.exception.code, 2)
        call.assert_not_called()

    def test_controls_cannot_put_a_good_proposal_in_both_classes(self):
        for a, b in (("£20", "$20"), ("3.5", "3 5"), ("-5", "5"), ("5%", "5")):
            self.assertNotEqual(suite.control_key(a), suite.control_key(b))
        with self.assertRaises(ValueError):
            suite.controls({"id": "same", "reference": "It's cold.", "contrast": "it's cold!"})

    def test_snapshots_detect_lost_reference_and_changed_rebuild(self):
        cases = [c for c in suite.load_suite("boundaries") if c.get("reference")][:2]

        def snapshot(results):
            decisions = {}
            with patch.object(suite, "select_natural", side_effect=[(s, "", None) for s in results]):
                suite.risk_report(cases, decisions=decisions)
            return dict(decisions=decisions, suite_digest=suite.fingerprint(cases), selector="actual", meaning="ready")

        a, b = cases
        before = snapshot([a["reference"], "one", None, None])
        after = snapshot([None, "two", b["reference"], b["contrast"]])
        delta = suite.compare_decisions(before, after)
        self.assertEqual(delta["lost"], [a["id"] + "/reference"])
        self.assertEqual(delta["gained"], [b["id"] + "/reference"])
        self.assertEqual(delta["leaks"], [b["id"] + "/" + b["risk"]])
        self.assertEqual(delta["changed_rebuilds"], [a["id"] + "/" + a["risk"]])
        for mismatch in ({"meaning": "missing"}, {"decisions": {}}, {"suite_digest": "different"}):
            with self.assertRaises(ValueError):
                suite.compare_decisions(before, {**after, **mismatch})

    def test_independent_semantic_baseline_counts_missing_scores_as_abstentions(self):
        cases = suite.load_suite("boundaries")[:2]
        with patch.object(suite.meaning_model, "entailment", side_effect=[None, (.99, .1)]):
            result = suite.baseline_report(cases)
            self.assertEqual(result["totals"]["faithful_unscored"], 1)
            self.assertEqual(result["shown"]["bidirectional_0.95"]["altered"], 0)

    def test_a_rebuilt_contrast_is_available_for_blind_review(self):
        rows = []
        cases = suite.load_suite("risks")[:1]
        with patch.object(suite, "select_natural", return_value=("Another suggestion", "fallback", None)):
            suite.risk_report(cases, rebuilt=rows)
        with TemporaryDirectory() as directory:
            review = Path(directory) / "review.jsonl"
            suite.write_review(rows, cases, review)
            items = suite.read_rows(review)
            key = suite.read_rows(review.with_suffix(".key.jsonl"))
            self.assertEqual(len(items), 5)
            self.assertEqual(sum("contrast" in row["sources"] for row in key), 3)
            self.assertTrue(all(suite.fingerprint(i) == k["digest"] for i, k in zip(items, key, strict=True)))

    def test_reject_mismatched_or_reused_generations(self):
        case = suite.load_suite("range")[0]
        before = _run(case)
        for changed in ({"prompts": ["edited"]}, {"response": "different"}, {"model": "other"},
                        {"meaning": "disabled"}, {"mode": "live"}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                compare_paired([case], [(before, _run(case, **changed))])
        for row in (before, _run(case, response=None)):
            with self.assertRaises(ValueError):
                compare_paired([case], [(row, row)] * 2)

    def test_coverage_is_matched_per_target_even_if_total_is_unchanged(self):
        case = next(c for c in suite.load_suite("range") if len(c.get("fixes", {})) == 2)
        runs = [_run(case, feedback={"available": True, "coverage": "direct",
                                    "correction": dict(quote=span, replacement=choices[0], quote_in_answer=True)})
                for span, choices in case["fixes"].items()]
        result = compare_paired([case], [runs])
        marked = result["metrics"]["marked_targets"]
        self.assertEqual((marked["added"], marked["lost"]), (1, 1))
        self.assertEqual(result["inspect"]["marked_targets_lost"], [case["id"]])
        self.assertNotIn("cluster_interval_pp", marked)

    def test_repeats_share_the_prompt_cluster_and_copies_do_not_count_as_new(self):
        cases = suite.load_suite("levels")
        def batch(value, copying):
            rows = {}
            for c in cases:
                text = c["answer"] if copying else c.get("reference")
                rows.update(_run(c, response=value,
                                 feedback={"available": True, "coverage": "direct", "natural_version": text}))
            return rows
        data = [(batch(v, True), batch(v, False)) for v in ("a", "b")]
        metrics = compare_paired(cases, data)["metrics"]
        self.assertEqual(metrics["available"]["questions"], 8)
        self.assertEqual(metrics["available"]["n"], 80)
        self.assertNotIn("cluster_interval_pp", metrics["available"])
        self.assertEqual(metrics["changed_wording"]["before"], 0)
        self.assertEqual(metrics["changed_wording"]["added"], 32)
        self.assertEqual(metrics["changed_wording"]["cluster_interval_pp"], [100, 100])

    def test_multiple_acceptable_versions_have_one_source(self):
        cases = suite.load_suite("range")
        self.assertEqual(Counter(c["phase"] for c in cases),
                         dict(part1=6, part2_long=6, part2_followup=6, part3=6))
        for c in cases:
            if c["phase"] == "part2_long":
                self.assertGreaterEqual(len(c["answer"].split()), 120)
            if c.get("reference"):
                self.assertEqual(len({c[k] for k in ("answer", "reference", "alternative", "contrast")}), 4)
        with patch.object(suite, "select_natural", side_effect=lambda _, text, *args, **kw: (text, "", None)):
            result = suite.risk_report(cases)
            self.assertEqual((result["sources_with_exact"], result["outcomes"]["kept"]), (20, 40))
            self.assertEqual(result["outcomes"]["leaked"], 20)
        with patch.object(suite, "select_natural", return_value=(None, "", None)):
            result = suite.risk_report(cases)
            self.assertEqual(result["sources_with_exact"], 0)
            self.assertEqual(result["outcomes"]["blocked"], 20)


class BlindRatingTests(unittest.TestCase):
    def test_mix_of_absent_repair_and_polished_outputs_keeps_all_opportunities(self):
        cases = suite.load_suite("mixed")[:4]
        rows = [dict(id=c["id"], variant="run1", suite_digest=suite.fingerprint(cases),
                     feedback=dict(available=True, natural_version=c["corrected"] if c.get("fixes") else None))
                for c in cases]
        pairs, key = [], []
        for item, tags in suite.blind_pairs(rows, {c["id"]: c for c in cases}):
            pairs.append(item)
            key.append(dict(tags, digest=suite.fingerprint(item)))
        forms = [dict(row, label="improved") for row in ratings.template(pairs)]
        result = ratings.score_runs(pairs, key, forms, forms, cases, [rows])
        group = result["by_need"]["run1"]
        self.assertEqual(group["mixed"]["baseline_only"], 1)
        self.assertEqual(group["mixed"]["improved"], 0)
        self.assertEqual(group["polish"]["missing"], 1)
        self.assertEqual(group["polish"]["cases"], 1)
        self.assertTrue(all(row["n"] in result["control_errors"] for row in key if "repair_control" in row["sources"]))
        rows[0]["feedback"]["natural_version"] = "A different answer."
        with self.assertRaises(ValueError):
            ratings.score_runs(pairs, key, forms, forms, cases, [rows])

    def setUp(self):
        self.items = [{"n": i, "suggestion": str(i)} for i in range(1, 5)]
        self.forms = ratings.template(self.items)
        self.key = [dict(row, sources=[src]) for row, src in
                    zip(self.forms, ["reference", "contrast", "run1-final", "alternative"])]

    def form(self, *labels):
        return [dict(x, label=label) for x, label in zip(self.forms, labels)]

    def test_grade_fidelity_before_style_and_surface_failed_controls(self):
        first = self.form("repair", "changed", "improved", "equal")
        second = self.form("repair", "unclear", "repair", "changed")
        result = ratings.score(self.items, self.key, first, second)
        self.assertEqual(result["control_errors"], [2, 4])
        self.assertEqual(result["adjudicate"], [2, 3, 4])
        self.assertEqual(result["meaning_agreement"]["matched"], 2)
        self.assertEqual(result["style_agreement"], dict(n=2, matched=1, kappa=0.0))
        self.assertEqual(result["by_source"]["run1-final"], {"disputed": 1})

    def test_require_complete_correctly_bound_forms_and_keys(self):
        valid = self.form("improved", "changed", "worse", "equal")
        wrong_digest = [dict(valid[0], digest="other")] + valid[1:]
        for bad in (valid[1:], valid * 2, wrong_digest, self.forms):
            with self.assertRaises(ValueError):
                ratings.score(self.items, self.key, valid, bad)
        with self.assertRaises(ValueError):
            ratings.score(self.items, [dict(k, digest="other") for k in self.key], valid, valid)
        self.assertIsNone(ratings._agreement([("equal", "equal")])["kappa"])


class ExternalProbeTests(unittest.TestCase):
    def test_exclude_formatting_and_deduplicate_references(self):
        refs = [("I run.", "I run.", "i run !", "I jog.", "I jog.")]
        with patch.object(external, "probe", return_value=(False, "exact")):
            stats = external.jfleg_report(refs)
        self.assertEqual((stats["slots"], stats["changed"], stats["exact"]), (4, 2, 2))
        self.assertEqual((stats["distinct_exact"], stats["sources_with_exact"]), (1, 1))

    def test_rebuilt_negatives_and_unverified_files_are_never_accepted_as_valid(self):
        with patch.object(external, "probe", return_value=(False, "rebuilt")):
            cases = [(1, "I like it.", "I dislike it.", 0)]
            self.assertEqual(external.paws_report(cases)["different"]["rebuilt"], 1)
        with TemporaryDirectory() as folder:
            file = Path(folder) / "test.src"
            file.write_text("wrong", encoding="utf-8")
            with self.assertRaises(ValueError):
                external.jfleg_data(file.parent)


if __name__ == "__main__":
    unittest.main()
