"""Run with python -m backend.feedback_quality_test. No API or credentials required."""

import unittest
from unittest.mock import mock_open, patch
from pathlib import Path

from .feedback_edits import build_edits
from .feedback_guard import normalize_spoken_text_for_similarity as normalize, supported_pair, wording_only
from .feedback_quality import assess, correction_coverage, guard_report, load_cases, load_holdout, result_report
from .natural_version import rewrite_guard_reason, select_natural


CASES = load_cases()
CORE = load_cases(include_challenges=False)
BY_ID = {case["id"]: case for case in CASES}


class FeedbackQualityTests(unittest.TestCase):
    def test_holdout_blind_review_hides_sources_and_deduplicates_identical_suggestions(self):
        from .feedback_benchmark import _review_holdout, blind_pairs
        from .feedback_stream_test import FOCUSED, NATURAL

        case = next(c for c in load_holdout() if c["phase"] == "part1" and c.get("fixes"))
        with patch("backend.feedback_service.request_feedback", return_value=FOCUSED) as request:
            row = _review_holdout(case, stream=True)
        request.assert_called_once()
        self.assertNotIn(case["contrast"], str(request.call_args))
        self.assertEqual(row["candidate"], NATURAL)
        row["feedback"]["natural_version"] = NATURAL
        pairs = list(blind_pairs([row, row]))
        self.assertEqual(len(pairs), 3)
        for prompt, key in pairs:
            self.assertEqual(set(prompt), {"n", "question", "original", "suggestion"})
            self.assertEqual(prompt["n"], key["n"])
            if prompt["suggestion"] == NATURAL:
                self.assertEqual(key["sources"], ["stream-candidate", "stream-final"])

    def test_independent_set_is_not_in_the_tuning_corpus(self):
        cases = load_holdout()
        for key in ("id", "question", "answer"):
            values = {normalize(c[key]) for c in cases}
            self.assertEqual(len(values), len(cases))
            self.assertTrue(values.isdisjoint(normalize(c[key]) for c in CASES), key)
        self.assertEqual({c["phase"] for c in cases}, {"part1", "part2_long", "part2_followup", "part3"})
        self.assertEqual({c["expect"] for c in cases}, {"clean", "fix", "polish"})
        self.assertEqual(guard_report(cases)["accepted_contrasts"], [])
        for case in cases:
            if "reference" not in case:
                continue
            reference = {"available": True, "coverage": "direct", "natural_version": case["reference"]}
            contrast = {**reference, "natural_version": case["contrast"]}
            self.assertNotIn("check_rewrite_facts", assess(case, reference), case["id"])
            self.assertIn("known_meaning_change", assess(case, contrast), case["id"])
            if case.get("fixes"):
                pairs = [(key, values[0]) for key, values in case["fixes"].items()]
                edits = build_edits(case["answer"], case["reference"], pairs)
                marks = {**reference, "edits": [edit.model_dump() for edit in edits]}
                self.assertEqual(correction_coverage(case, marks)["covered"], len(pairs), case["id"])

    def test_corpus(self):
        self.assertGreaterEqual(len(CASES), 200)
        self.assertGreaterEqual(sum(len(c.get("fixes", {})) > 1 for c in CASES), 40)
        for phase, words, minimum in (("part1", 25, 30), ("part2_long", 120, 12), ("part3", 25, 20)):
            count = sum(c["phase"] == phase and len(c["answer"].split()) >= words for c in CASES)
            self.assertGreaterEqual(count, minimum, phase)
        self.assertEqual(len(BY_ID), len(CASES))
        self.assertEqual(len({normalize(c["answer"]) for c in CASES}), len(CASES))
        report = guard_report(CASES)
        self.assertEqual(set(report["phase"]), {"part1", "part2_long", "part2_followup", "part3"})
        self.assertEqual(set(report["source"]), {"text", "audio"})
        for phase in report["phase"]:
            for source in report["source"]:
                expectations = {c["expect"] for c in CASES if c["phase"] == phase and c["source"] == source}
                self.assertTrue({"fix", "polish", "clean"} <= expectations, (phase, source))
        for case in CASES:
            with self.subTest(case=case["id"]):
                self.assertRegex(case["id"], r"^[a-z0-9-]+$")
                self.assertTrue(case["question"].strip() and case["answer"].strip() and case["tags"])
                for tag in case["tags"]:
                    self.assertRegex(tag, r"^[a-z]+$")
                self.assertIn(case["expect"], {
                    "fix", "polish", "clean", "partial", "off_topic", "clarification",
                    "insufficient", "transcript_uncertain",
                })
                needs_rewrite = case["expect"] in {"fix", "polish"}
                self.assertEqual(needs_rewrite, "reference" in case)
                self.assertEqual(needs_rewrite, "contrast" in case)
                if needs_rewrite:
                    versions = {normalize(case[key]) for key in ("answer", "reference", "contrast")}
                    self.assertEqual(len(versions), 3)
                if case.get("rewrite_optional"):
                    self.assertEqual(case["expect"], "polish")
                self.assertEqual(case["expect"] == "fix", "error" in case)
                if "error" in case:
                    self.assertEqual(case["answer"].count(case["error"]), 1)
                    self.assertNotIn("check_residual_error", assess(case, {
                        "available": True, "natural_version": case["reference"],
                    }))

    def test_rewrite_guard_rejects_meaning_changes(self):
        # Retain all original positive and negative controls. New, more freely
        # paraphrased references are diagnostic, not a whitelist for production.
        self.assertEqual(len(CORE), 100)
        self.assertEqual(guard_report(CASES)["accepted_contrasts"], [])
        self.assertEqual(guard_report(CORE)["missed_references"], [])

    def test_labelled_repairs(self):
        for case in CASES:
            with self.subTest(case=case["id"]):
                if case["expect"] != "fix":
                    self.assertNotIn("fixes", case)
                    continue
                self.assertIn(case["error"], case["fixes"])
                for quote, replacements in case["fixes"].items():
                    self.assertEqual(case["answer"].count(quote), 1)
                    self.assertIsInstance(replacements, list)
                    self.assertTrue(replacements)
                    self.assertIn(normalize(replacements[0]), normalize(case["reference"]))
                    for replacement in replacements:
                        feedback = {"available": True, "correction": {"quote": quote, "replacement": replacement}}
                        self.assertEqual(correction_coverage(case, feedback)["top"], 1)
                # Full alignment, including insertions and contractions.
                pairs = tuple((before, options[0]) for before, options in case["fixes"].items())
                marks = build_edits(case["answer"], case["reference"], pairs)
                coverage = correction_coverage(case, {"available": True, "edits": [e.model_dump() for e in marks]})
                self.assertEqual(coverage["inline"], len(pairs))
                self.assertEqual(coverage["unverified"], 0)

    def test_challenges_keep_facts_and_reference_repairs_consistent(self):
        for case in CASES[len(CORE):]:
            if "reference" not in case:
                continue
            with self.subTest(case=case["id"]):
                self.assertTrue(case["facts"])
                for group in case["facts"]:
                    self.assertIsInstance(group, list)
                    self.assertTrue(group)
                if case.get("fixes"):
                    repaired = case["answer"]
                    for before, alternatives in case["fixes"].items():
                        repaired = repaired.replace(before, alternatives[0])
                    self.assertEqual(normalize(repaired), normalize(case["reference"]))
                reference = {"available": True, "natural_version": case["reference"]}
                contrast = {"available": True, "natural_version": case["contrast"] + " Well."}
                self.assertNotIn("check_rewrite_facts", assess(case, reference))
                self.assertIn("check_rewrite_facts", assess(case, contrast))

    def test_wrong_fix_does_not_pass_with_correct_rewrite(self):
        case = BY_ID["cafe-reopen"]
        feedback = {"available": True, "coverage": "direct", "natural_version": case["reference"],
                    "correction": {"quote": "might opens", "replacement": "might opening"}}
        self.assertEqual(assess(case, feedback), ["check_replacement"])
        self.assertEqual(correction_coverage(case, feedback)["covered"], 0)
        feedback["correction"] = {"quote": "It might opens again", "replacement": "It might open again"}
        self.assertEqual(assess(case, feedback), [])
        feedback["natural_version"] = "It might opening again in May, but nobody knows for sure."
        self.assertEqual(assess(case, feedback), ["check_rewrite_repair"])
        feedback["natural_version"] = case["reference"]
        feedback["correction"] = {"quote": "opens", "replacement": "open", "reason": None}
        self.assertEqual(assess(case, feedback), ["missing_explanation"])
        feedback["correction"]["quote_in_answer"] = False
        self.assertEqual(correction_coverage(case, feedback)["covered"], 0)

    def test_multiple_repairs_are_local_and_deduplicated(self):
        case = BY_ID["keys-by-door"]
        marks = build_edits(case["answer"], case["reference"], tuple(
            (quote, options[0]) for quote, options in case["fixes"].items()
        ))
        feedback = {"available": True, "coverage": "direct", "natural_version": case["reference"],
                    "correction": {"quote": "leave", "replacement": "left"},
                    "edits": [edit.model_dump() for edit in marks]}
        self.assertEqual(assess(case, feedback), [])
        self.assertEqual(correction_coverage(case, feedback), {
            "expected": 3, "top": 1, "inline": 3, "covered": 3, "unverified": 0,
        })
        corrections = [e for e in feedback["edits"] if e["category"] == "correction"]
        corrections[0]["category"] = "suggestion"
        self.assertEqual(assess(case, feedback), ["missing_error_marks"])
        corrections[-1]["replacement"] = "days"
        self.assertIn("check_inline_correction", assess(case, feedback))
        self.assertEqual(correction_coverage(case, feedback)["covered"], 1)
        # Don't trust a free-floating change absent an aligned source.
        feedback["edits"] = [corrections[1]]
        self.assertEqual(correction_coverage(case, feedback)["inline"], 0)
        feedback["natural_version"] = case["reference"].replace("two hours", "two days")
        self.assertIn("check_rewrite_facts", assess(case, feedback))

    def test_insertions_do_not_count_as_residual_errors(self):
        case = {"id": "insert", "answer": "I listen music.", "expect": "fix", "fixes": {"listen": ["listen to"]}}
        response = {"available": True, "coverage": "direct", "natural_version": "I listen to music.",
                    "correction": {"quote": "listen", "replacement": "listen to"}}
        self.assertEqual(assess(case, response), [])
        response["natural_version"] = "I listen music. I listen to music."
        self.assertIn("check_residual_error", assess(case, response))

    def test_inline_count_includes_the_rendered_single_fix_fallback(self):
        case = BY_ID["bakery-shift"]
        fix = {"quote": "brother pack", "replacement": "brother packs", "quote_in_answer": True}
        result = correction_coverage(case, {"available": True, "correction": fix, "edits": []})
        self.assertEqual((result["top"], result["inline"], result["covered"]), (1, 1, 1))

    def test_different_quote_size_and_alternative_rewrite(self):
        case = BY_ID["bakery-shift"]
        feedback = {
            "available": True, "coverage": "direct",
            "correction": {"quote": "brother pack", "replacement": "brother packs"},
            "natural_version": "Twice a week my brother packs our lunches and I do the washing-up afterwards.",
        }
        self.assertEqual(assess(case, feedback), [])
        feedback["natural_version"] = case["contrast"]
        self.assertIn("known_meaning_change", assess(case, feedback))
        feedback["natural_version"] = case["answer"] + " Well."
        self.assertIn("check_residual_error", assess(case, feedback))
        feedback["correction"] = {"quote": "my sister", "replacement": "my brother"}
        self.assertIn("unanchored_fix", assess(case, feedback))
        feedback["correction"] = {"quote": "wash up", "replacement": "do the dishes"}
        self.assertIn("check_fix_location", assess(case, feedback))

    def test_correction_is_independent_of_natural_version(self):
        feedback = {"available": True, "coverage": "direct"}
        self.assertEqual(assess(BY_ID["quiet-train"], feedback), ["missing_rewrite"])
        self.assertEqual(assess(BY_ID["saturday-climb"], feedback), [])
        self.assertEqual(assess(BY_ID["camera-loan"], feedback), [])
        self.assertEqual(assess(BY_ID["library-visit"], feedback), ["missing_top_fix", "missing_rewrite"])
        feedback["edits"] = [{"category": "correction"}]
        self.assertIn("unexpected_fix", assess(BY_ID["camera-loan"], feedback))
        self.assertEqual(assess(BY_ID["camera-loan"], {}), ["unavailable"])

    def test_non_direct_cases(self):
        self.assertEqual(assess(BY_ID["pizza-hobby"], {"available": True, "kind": "off_topic"}), [])
        self.assertEqual(assess(BY_ID["remote-costs"], {
            "available": True, "kind": "relevant", "coverage": "partial",
        }), ["missing_content_tip"])
        self.assertIn("check_coverage", assess(BY_ID["uncertain-art"], {"available": True, "kind": "relevant"}))

    def test_rewrite_status_does_not_mask_missing_multiple_repairs(self):
        row = '{"id":"keys-by-door","feedback":{"available":true,"natural_status":"withheld"}}'
        with patch.object(Path, "open", mock_open(read_data=row)):
            report = result_report(CASES, Path("unused"))["default"]
        self.assertEqual(report["repairs"]["expected"], 3)
        self.assertEqual(report["repairs"]["covered"], 0)
        self.assertEqual(report["multi_error"], {"answers": 1, "fully_marked": 0})
        self.assertEqual(report["rewrite_outcomes"], {"withheld": 1})

    def test_result_groups_keep_repeats_and_failures(self):
        data = '{"variant":"A","id":"wet-morning","feedback":{"available":true,"coverage":"direct"}}\n'
        data += '{"variant":"A","id":"wet-morning","feedback":null}\n'
        with patch.object(Path, "open", mock_open(read_data=data)):
            report = result_report(CASES, Path("unused"))
        self.assertEqual(report["A"], {
            "runs": 2, "distinct_cases": 1, "flags": {"unavailable": ["wet-morning"]},
        })


class MeaningTests(unittest.TestCase):
    def test_specific_and_generic_subjects_are_distinct(self):
        original = BY_ID["crowded-centres"]
        generalised = original["reference"].replace("the shopping centre is", "shopping centres are")
        self.assertEqual(select_natural(original["answer"], generalised, original["reference"], "text")[:2],
                         (original["reference"], "minimal_fallback"))
        for specific, generic in (
            ("I think that the swimming pool is clean.", "I think that swimming pools are clean."),
            ("That library was crowded.", "Libraries were crowded."),
            ("This local bus is cheap.", "Local buses are cheap."),
            ("The path is narrow, but paths are useful.", "Paths are narrow, but paths are useful."),
        ):
            for source, changed in ((specific, generic), (generic, specific)):
                with self.subTest(source=source):
                    self.assertEqual(rewrite_guard_reason(source, changed), "predicate")
                    self.assertFalse(supported_pair(source, source, changed))

    def test_agreement_alone_does_not_change_reference(self):
        for source, correction in (
            ("The shops is nearby.", "The shops are nearby."),
            ("The library were crowded.", "The library was crowded."),
            ("The two bakery is open.", "The two bakeries are open."),
            ("The pool is clean, but pools is expensive.", "The pool is clean, but pools are expensive."),
        ):
            with self.subTest(source=source):
                self.assertIsNone(rewrite_guard_reason(source, correction))
                self.assertTrue(supported_pair(source, source, correction))

    def test_weekend_preposition_is_not_an_error(self):
        for old, new in (("at", "on"), ("on", "at")):
            answer = f"I go running {old} weekends."
            other = f"I go running {new} weekends."
            self.assertTrue(wording_only(answer, other))
            self.assertFalse(supported_pair(answer, old, new))
            self.assertFalse(supported_pair(answer, f"{old} weekends", f"{new} weekends"))
            self.assertIsNone(select_natural(answer, other, None, "text")[0])
            self.assertFalse(wording_only(answer, "I go running every other weekend."))

    def test_activity_scope_keeps_qualifiers(self):
        source = "We often engage in a short walk after lunch."
        for expression in ("go for", "take"):
            candidate = source.replace("engage in", expression)
            self.assertIsNone(rewrite_guard_reason(source, candidate))
            self.assertFalse(supported_pair(source, source, candidate))
            for original, changed in (
                ("short ", ""), ("short", "long"), ("walk", "swim"),
                ("often", "always"), ("after", "before"), ("We", "They"),
            ):
                self.assertIsNotNone(rewrite_guard_reason(source, candidate.replace(original, changed)))
        self.assertIsNotNone(rewrite_guard_reason("I go for a job.", "I take a job."))

    def test_style_preserves_the_claim_without_creating_an_error(self):
        for source, natural, changed in (
            ("In my leisure time I have a preference for reading.",
             "In my free time I prefer to read.", "In my free time I usually read."),
            ("I make a phone call to my sister on a weekly basis.",
             "I call my sister every week.", "I call my sister once a week."),
            ("We are of the opinion that parks need benches.",
             "We think parks need benches.", "I think parks need benches."),
            ("I play golf every single weekend.",
             "I play golf every weekend.", "I play golf every other weekend."),
            ("I swim for the reason that it helps me relax.",
             "I swim because it helps me relax.", "I swim if it helps me relax."),
            ("The main reason we visited Paris was that our friends lived there.",
             "We visited Paris mainly because our friends lived there.",
             "We visited Paris mainly because our friends live there."),
        ):
            with self.subTest(source=source):
                self.assertIsNone(rewrite_guard_reason(source, natural))
                self.assertIsNotNone(rewrite_guard_reason(source, changed))
                self.assertFalse(supported_pair(source, source, natural))

    def test_personal_assessments_keep_the_person_activity_and_polarity(self):
        original = "It is convenient for me to buy the things I need in my daily life."
        candidate = "I find it convenient to buy the things I need day to day."
        self.assertEqual(select_natural(original, candidate, None, "text")[0], candidate)
        for before, after in (("I find", "They find"), ("I find", "I don't find"),
                              ("buy", "sell"), ("convenient", "difficult")):
            self.assertIsNotNone(rewrite_guard_reason(original, candidate.replace(before, after)))

    def test_omit_invented_counts_without_weakening_the_guard(self):
        original = "I make a phone call to my friend on a weekly basis."
        proposal = "I call my friend once a week."
        self.assertIsNotNone(rewrite_guard_reason(original, proposal))
        self.assertEqual(select_natural(original, proposal, None, "text")[0], "I call my friend every week.")
        for bad in ("I call my friend once a month.", "I call my friend twice a week.",
                    "I call my cousin once a week.", "I used to call my friend once a week."):
            self.assertIsNone(select_natural(original, bad, None, "text")[0])
        explicit = "I call my friend twice a week."
        self.assertIsNone(select_natural(explicit, proposal, None, "text")[0])

    def test_spoken_alternatives_keep_degree_people_and_time(self):
        for original, natural, unsafe in (
            ("We have much less work.", "We have far less work.", "We have far more work."),
            ("She taught us to swim.", "She taught us how to swim.", "She taught them how to swim."),
            ("In my daily life I walk.", "In my day-to-day life I walk.", "In my day-to-day life I run."),
        ):
            self.assertIsNone(rewrite_guard_reason(original, natural))
            self.assertIsNotNone(rewrite_guard_reason(original, unsafe))
        self.assertFalse(supported_pair("I go on every day that it's open.", "on every day", "every day"))
        self.assertTrue(supported_pair("I go in Monday.", "in Monday", "on Monday"))

    def test_frequency_suggestion_preserves_the_original_activity_and_exceptions(self):
        original = "I visit my aunt on a weekly basis unless I'm away."
        proposed = "I visit her every week."
        tip = "Say 'every week' instead of 'on a weekly basis'."

        def pick(answer, advice):
            return select_natural(answer, proposed, None, "text", style_tip=advice)[0]

        self.assertEqual(pick(original, tip), "I visit my aunt every week unless I'm away.")
        self.assertIsNone(pick(original, None))
        self.assertIsNone(pick(original, tip.replace("week'", "month'")))
        self.assertIsNone(pick(original + " I also call on a weekly basis.", tip))
        self.assertIsNone(pick(original + " Sometimes I go twice.", tip))
        self.assertIsNone(select_natural(original, None, None, "text", style_tip=tip)[0])

    def test_recover_only_a_complete_corroborated_sentence_from_a_long_answer(self):
        from .feedback_service import coach_spoken_answer_detailed

        original = "I bought a radio in May. It work well even in the rain."
        proposal = "I bought a radio in July. It works well even in the rain."
        pair = '["It work","It works"]'

        def review(text, errors):
            raw = ('COVERAGE: direct\nCORRECTION: Change "It work" to "It works"\n'
                   f'ERROR_PAIRS: [{errors}]\nUPGRADED_ANSWER: {text}\nMINIMAL_REWRITE: NONE')
            with patch("backend.feedback_service.call_model", return_value=raw):
                fields, _ = coach_spoken_answer_detailed("Describe an object.", original, True, "part2_long")
            return fields[2]

        self.assertEqual(review(proposal, pair), "I bought a radio in May. It works well even in the rain.")
        self.assertIsNone(review(proposal.replace("rain", "snow"), pair))
        self.assertIsNone(review(proposal, ""))
        self.assertIsNone(review(proposal, pair + ',["in May","in July"]'))

    def test_small_changes_with_large_consequences(self):
        for first, second in (
            ("I have to walk to work.", "I walk to work."),
            ("I am used to playing tennis.", "I used to play tennis."),
            ("I really prefer tea.", "I prefer tea."),
            ("I prefer rice to pasta.", "I prefer pasta to rice."),
            ("I help my friends.", "I help my friend."),
            ("I work with my sister.", "I work for my sister."),
            ("I gave the card to Jo.", "I gave the card for Jo."),
            ("I take him to school.", "I take him from school."),
            ("I pay £12 per lesson.", "I pay $12 per lesson."),
            ("I paid 50% of the cost.", "I paid 50 of the cost."),
            ("I start at 7:30.", "I start at 7:03."),
            ("I travel on Mondays.", "I travel on Monday."),
            ("I sometimes play chess.", "I sometime play chess."),
            ("I play tennis daily.", "I play tennis once a day."),
            ("I would go if it stopped raining.", "I would go when it stopped raining."),
            ("I never speak before lunch.", "I never speak after lunch."),
        ):
            for source, changed in ((first, second), (second, first)):
                with self.subTest(source=source, changed=changed):
                    self.assertIsNotNone(rewrite_guard_reason(source, changed))
                    self.assertFalse(supported_pair(source, source, changed))


class VerbRepairTests(unittest.TestCase):
    def test_past_and_modal_repairs_reach_both_cards(self):
        for key, replacement in (("clock-repair", "I noticed"), ("family-walk", "wouldn't take")):
            case = BY_ID[key]
            with self.subTest(case=key):
                self.assertTrue(supported_pair(case["answer"], case["error"], replacement))
                selected = select_natural(case["answer"], case["contrast"], case["reference"], case["source"])
                self.assertEqual(selected[:2], (case["reference"], "minimal_fallback"))
        self.assertTrue(supported_pair("We could went home.", "went", "go"))
        self.assertTrue(supported_pair("We bought tickets and then we walk home.", "walk", "walked"))
        self.assertTrue(supported_pair("He used to wore glasses.", "wore", "wear"))
        self.assertTrue(supported_pair("I called them and they tells me to wait.", "tells", "told"))
        self.assertTrue(supported_pair("When we arrived we visit the castle.", "visit", "visited"))
        clock = BY_ID["clock-repair"]
        omitted = clock["reference"].replace("then I noticed", "then noticed")
        self.assertIsNone(rewrite_guard_reason(clock["answer"], omitted))
        self.assertIsNotNone(rewrite_guard_reason(clock["answer"], omitted.replace("then noticed", "then she noticed")))

    def test_context_is_local_and_keeps_facts(self):
        for source, candidate in (
            ("I wouldn't took Jo.", "I would take Jo."),
            ("I wouldn't took Jo.", "I couldn't take Jo."),
            ("I wouldn't took Jo.", "I wouldn't take Mo."),
            ("I wouldn't took Jo.", "I wouldn't take her."),
            ("I wouldn't have taken Jo.", "I wouldn't take Jo."),
            ("I wouldn't took Jo at six.", "I wouldn't take Jo at seven."),
            ("I took Jo.", "I take Jo."),
            ("I can saw wood.", "I can see wood."),
            ("I could found a company.", "I could find a company."),
            ("I take a photo and then I notice the sign.", "I take a photo and then I noticed the sign."),
            ("I took a photo. Then I notice a sign.", "I took a photo. Then I noticed a sign."),
            ("He took a photo and then I notice a sign.", "He took a photo and then I noticed a sign."),
            ("I took a photo and then I visit daily.", "I took a photo and then I visited daily."),
            ("I took a photo but now I notice a sign.", "I took a photo but now I noticed a sign."),
            ("I called them and they help me now.", "I called them and they helped me now."),
            ("I called Jo and she helps me.", "I called Jo and she helped me."),
            ("I called Jo and she visits weekly.", "I called Jo and she visited weekly."),
            ("I bought it and he left and then I walk.", "I bought it and he left and then I walked."),
        ):
            with self.subTest(source=source, candidate=candidate):
                self.assertIsNotNone(rewrite_guard_reason(source, candidate))
                self.assertFalse(supported_pair(source, source, candidate))


if __name__ == "__main__":
    unittest.main()
