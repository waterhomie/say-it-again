"""End-to-end checks of Practice feedback, with deterministic provider replies."""

import json
import unittest
from itertools import product
from unittest.mock import patch

from .answer_feedback_service import build_answer_feedback
from .feedback_explanation import repair_reason
from .feedback_prompts import feedback_messages
from .feedback_service import coach_spoken_answer_detailed, parse_coaching_notes
from .part1_feedback_service import coach_part1_answer, grounded_correction_candidate
from .natural_version import select_natural


class FocusedReasonTest(unittest.TestCase):
    def test_separate_rules_follow_the_selected_fix_in_either_order(self):
        answer = "I visit once month. One of them work nearby."
        errors = (("once month", "once a month"), ("One of them work", "One of them works"))
        why = 'Use “a” before “month” in this frequency phrase, and “one” takes the singular verb “works.”'
        self.assertEqual(repair_reason(answer, *errors[0], why, errors=errors),
                         'Use “a” before “month” in this frequency phrase.')
        self.assertEqual(repair_reason(answer, *errors[1], why, errors=errors),
                         '“one” takes the singular verb “works.”')

    def test_short_cues_and_quoted_commas_in_separate_rules(self):
        for answer, fix, other, why, expected in (
            ("I got some advices on how cook.", ("some advices", "some advice"), ("how cook", "how to cook"),
             '“Advice” is uncountable; “how” is followed by “to” before the verb.',
             '“Advice” is uncountable here, so say “some advice” without a plural -s.'),
            ("The room was turn into two flat.", ("was turn into", "was turned into"), ("two flat", "two flats"),
             'The passive after “was” needs a past participle, and “two” needs a plural noun.',
             'The passive after “was” needs a past participle.'),
            ("I paid ten dollar. I was surprise.", ("ten dollar", "ten dollars"), ("was surprise", "was surprised"),
             'Use the plural “dollars” after “ten,” and the past participle “surprised” after “was.”',
             'Use the plural “dollars” after “ten”.'),
            ("It is far expensive. I would leaving.", ("far expensive", "far more expensive"),
             ("would leaving", "would leave"),
             '“Far” intensifies a comparative adjective, and after “would” we use the base verb.',
             '“Far” intensifies a comparative adjective.'),
        ):
            with self.subTest(fix=fix):
                self.assertEqual(repair_reason(answer, *fix, why, errors=(fix, other)), expected)

    def test_same_rule_can_include_a_contrast_or_an_example(self):
        for answer, fix, why in (
            ("I had chose blue.", ("had chose", "had chosen"),
             'After “had,” use the past participle; here, “chose” should be “chosen.”'),
            ("The train leave at noon.", ("leave", "leaves"),
             'Use “leaves” in the present tense; after “they”, use the base verb “leave”.'),
            ("The train leave at noon.", ("leave", "leaves"),
             'Use “leaves” with “the train”; with a plural subject, use the base verb, as in “they leave”.'),
            ("We have lived here since two years.", ("since two years", "for two years"),
             'Use “for” with a duration, and use “since” with a starting point.'),
        ):
            with self.subTest(fix=fix):
                self.assertEqual(repair_reason(answer, *fix, why, errors=(fix,)), why)

    def test_separate_rule_can_quote_only_short_words_from_the_other_replacement(self):
        answer = "He learned how to drove by his own."
        fixes = (("how to drove", "how to drive"), ("by his own", "on his own"))
        why = 'After “to,” use the base form of the verb, and the phrase is “on his own.”'
        self.assertEqual(repair_reason(answer, *fixes[0], why, errors=fixes),
                         'Here “how to” takes the base form of the verb, so say “how to drive”.')
        example = 'After “to,” use the base form, and the phrase is “how to drive.”'
        self.assertEqual(repair_reason(answer, *fixes[0], example, errors=fixes), example)

    def test_infinitive_rule_needs_the_construction_and_a_verified_verb(self):
        generic = "After to, use the base form."
        for opener in ("how", "when", "where", "whether", "what"):
            reason = repair_reason(f"I know {opener} to took.", "took", "take", generic)
            self.assertIn(f"“{opener} to take”", reason)
        self.assertIsNone(repair_reason("I look forward to seeing her.", "seeing", "see", None))
        self.assertIsNone(repair_reason("She knows how to drive.", "drive", "speak", None))
        specific = "The past tense is already expressed by learned. Use the infinitive here."
        self.assertEqual(repair_reason("I learned how to swam.", "swam", "swim", specific), specific)

    def test_only_expand_a_bare_countability_label_for_this_noun(self):
        reason = repair_reason("We had heavy luggages.", "heavy luggages", "heavy luggage", "Luggage is uncountable.")
        self.assertIn("heavy luggage", reason)
        self.assertIn("without a plural -s", reason)
        specific = "To count individual suggestions, say two pieces of advice."
        self.assertEqual(repair_reason("I got some advices.", "advices", "advice", specific), specific)
        self.assertIsNone(repair_reason("We bought two chairs.", "chairs", "chair", None))

    def test_explain_a_comparison_without_a_second_verb_rule(self):
        errors = (("far difficult", "far more difficult"), ("could helps", "could help"))
        why = '“Far difficult” needs “more” for this comparison; use “could” with the base verb “help”.'
        self.assertEqual(repair_reason("It was far difficult. She could helps.", *errors[0], why, errors=errors),
                         '“Far difficult” needs “more” for this comparison.')

    def test_modal_passive_has_only_one_be(self):
        for modal, verb, part in (("should", "teach", "taught"), ("must", "write", "written")):
            answer = f"The lesson {modal} be {verb} in English."
            why = f'After “{modal} be,” use the base form of “be,” and then the past participle.'
            reason = repair_reason(answer, verb, part, why)
            self.assertIn(f"“{modal} be” already includes “be”", reason)
            self.assertIn(f"past participle “{part}”", reason)
            good = f'After “{modal}”, use the base form “be” followed by the past participle “{part}”.'
            self.assertEqual(repair_reason(answer, verb, part, good), good)

    def test_cost_as_a_price_is_distinct_from_calculating_a_budget(self):
        for answer, before in (("A taxi would have costed less.", "would have costed less"),
                               ("The tickets might have costed £20.", "costed")):
            reason = repair_reason(answer, before, before.replace("costed", "cost"), None)
            self.assertIn("price", reason)
            self.assertIn("past participle", reason)
            self.assertIn("costed the project", reason)
        for answer in ("We have costed more projects.", "They had costed the work."):
            self.assertIsNone(repair_reason(answer, "costed", "cost", None))


class CoachingQualityTest(unittest.TestCase):
    def test_why_explains_the_context_not_just_the_word(self):
        reason = repair_reason("I listen podcasts.", "listen podcasts", "listen to podcasts",
                               "Use to here.")
        self.assertIn("person or thing", reason)
        self.assertIn("listen to podcasts", reason)
        self.assertIn("someone else", repair_reason("I had it paint.", "paint", "painted", None))
        self.assertIsNone(repair_reason("I paint it.", "paint", "painted", None))

    def test_recover_only_a_misplaced_pair_delimiter(self):
        parsed = parse_coaching_notes(
            'ERROR_PAIRS: [["two ring","two rings"],["enjoy to write" to "enjoy writing"]]'
        )
        self.assertEqual(parsed.errors, (("two ring", "two rings"), ("enjoy to write", "enjoy writing")))
        for invalid in ('[["she go" -> "she goes"]]', '[["it is" to "it was"]',
                        'old: [["now" to "then"]]', '[["he" "they"]]'):
            self.assertFalse(parse_coaching_notes("ERROR_PAIRS: " + invalid).errors)
        self.assertEqual(parse_coaching_notes(
            'ERROR_PAIRS: [["go to work", "went to work"]]'
        ).errors, (("go to work", "went to work"),))

    def review(self, phase="part1", answer="My sister rides to work.", *, rewrite="NONE",
               correction="NONE", errors="[]", why="NONE", tip="NONE", grounded="YES",
               allowed=True, mode=True, failure=False, coverage="direct", minimal="NONE"):
        upgrade = "" if rewrite is None else f"UPGRADED_ANSWER: {rewrite}\n"
        reply = (f"COVERAGE: {coverage}\nCONTENT_TIP: NONE\nCORRECTION: {correction}\n"
                 f"WHY: {why}\nERROR_PAIRS: {errors}\nANSWER_KIND: relevant\n"
                 f"EXPRESSION_TIP: {tip}\n{upgrade}"
                 f"MINIMAL_REWRITE: {minimal}\nGROUNDED: {grounded}")
        with patch("backend.feedback_service.call_model", return_value=reply,
                   side_effect=TimeoutError if failure else None) as model:
            if phase == "part1":
                result = coach_part1_answer("How does your sister travel?", answer, allowed)
                (fix, hint, natural, ok), notes, kind = result.feedback, result.notes, result.kind
            else:
                (fix, hint, natural, ok), notes = coach_spoken_answer_detailed(
                    "How do people travel?", answer, allowed, phase)
                kind = None
            model.assert_called_once()
        return build_answer_feedback(
            answer=answer, phase=phase, source="text", duration=None, words_per_minute=None,
            word_count=len(answer.split()), practice_mode=mode, correction=fix, tip=hint,
            natural_version=natural, feedback_available=ok, kind=kind, notes=notes,
        )

    def test_rewrite_choices_follow_corrections_only_when_enabled(self):
        phases = ("part1", "part2_long", "part2_followup", "part3")
        for phase, source, enabled in product(phases, ("text", "audio"), (True, False)):
            with self.subTest(phase=phase, source=source, enabled=enabled):
                system, _ = feedback_messages("How do you travel?", "By bus.", enabled,
                                              phase=phase, source=source, focused_part1=phase == "part1")
                policy = system["content"]
                self.assertEqual(policy.count("UPGRADED_ANSWER:"), 1)
                self.assertEqual(policy.count("MINIMAL_REWRITE:"), 1)
                self.assertLess(policy.index("ERROR_PAIRS:"), policy.index("UPGRADED_ANSWER:"))
                self.assertEqual(policy.count("ALREADY_NATURAL"), int(enabled))
                if enabled:
                    self.assertIn("full changed reply", policy)
                    self.assertIn("Never repeat the original", policy)
                    self.assertIn("ALREADY_NATURAL only if error-free", policy)
                else:
                    self.assertIn("UPGRADED_ANSWER: NONE\nMINIMAL_REWRITE: NONE", policy)

    def test_only_an_explicit_uncontradicted_verdict_can_praise_fluency(self):
        for phase in ("part1", "part2_long", "part2_followup", "part3"):
            for fields, expected in (
                (dict(rewrite="ALREADY_NATURAL"), "already_natural"),
                (dict(), "not_provided"),
                (dict(rewrite="ALREADY_NATURAL", errors='[["sister","cousin"]]'), "not_provided"),
                (dict(rewrite="ALREADY_NATURAL", errors='[["sister","cousin"]'), "not_provided"),
                (dict(rewrite="ALREADY_NATURAL", why="Use the base form after a modal."), "not_provided"),
                (dict(rewrite="My sister rides to work."), "not_provided"),
                (dict(rewrite="My sister rides to work!"), "not_provided"),
                (dict(correction="ALREADY_NATURAL", tip="ALREADY_NATURAL"), "not_provided"),
                (dict(rewrite="ALREADY_NATURAL", coverage="partial"), "not_provided"),
                (dict(rewrite="My brother never goes to work."), "withheld"),
                (dict(allowed=False, rewrite="ALREADY_NATURAL"), "disabled"),
                (dict(failure=True), "unavailable"),
                (dict(mode=False, rewrite="ALREADY_NATURAL"), None),
            ):
                with self.subTest(phase=phase, fields=fields):
                    result = self.review(phase, **fields)
                    self.assertEqual(result.natural_status, expected)
                    self.assertIsNone(result.natural_version)
                    self.assertNotIn("ALREADY_NATURAL", result.model_dump_json())
        self.assertNotEqual(self.review(rewrite="ALREADY_NATURAL", grounded="NO").natural_status,
                            "already_natural")

    def test_wordiness_can_be_simplified_without_creating_a_false_error(self):
        answer = "We didn't have a sufficient amount of space for everybody."
        phrase = ("a sufficient amount of space", "enough space")
        for phase in ("part1", "part2_long", "part2_followup", "part3"):
            with self.subTest(phase=phase):
                spoken = answer.replace(*phrase)
                result = self.review(phase, answer, rewrite=spoken,
                                     correction=f'Change "{phrase[0]}" to "{phrase[1]}".',
                                     errors=json.dumps([phrase]))
                self.assertEqual(result.natural_version, spoken)
                self.assertFalse(result.correction)
                self.assertFalse(any(e.category == "correction" for e in result.edits))
                self.assertIsNone(select_natural(answer, "We had enough space for everybody.", None, "text",
                                                 allow_original_sentences=True)[0])

    def test_echo_and_overstatement_cannot_override_a_verified_fix(self):
        answer = "My sister ride to work. She sometimes helps me."
        fixed = answer.replace("ride", "rides")
        for phase in ("part1", "part2_long", "part2_followup", "part3"):
            for proposal, minimal, expected in (
                (answer, "NONE", None),
                ("ALREADY_NATURAL", "NONE", None),
                (fixed.replace("sometimes", "always"), fixed, fixed),
            ):
                with self.subTest(phase=phase, proposal=proposal):
                    result = self.review(phase, answer, rewrite=proposal, minimal=minimal,
                                         correction='Change "sister ride" to "sister rides".',
                                         errors='[["sister ride","sister rides"]]')
                    self.assertEqual(result.correction.replacement, "sister rides")
                    self.assertEqual(result.natural_version, expected)
                    self.assertEqual(result.natural_status, "shown" if expected else "not_provided")

    def test_obligation_and_duration_repairs_reach_both_views(self):
        for answer, old, new in (
            ("They had to waited an hour for their coach.", "had to waited", "had to wait"),
            ("We arrived early, but we had to waited outside.", "had to waited", "had to wait"),
            ("It rained, so I had to stayed home.", "stayed", "stay"),
            ("He left because he had to worked.", "worked", "work"),
            ("She has to worked on Sundays.", "worked", "work"),
            ("My aunt didn't let me paid for lunch.", "let me paid", "let me pay"),
            ("Thanks for letting us stayed here.", "stayed", "stay"),
            ("I went with three of my classmate.", "three of my classmate", "three of my classmates"),
            ("We met two of her child.", "two of her child", "two of her children"),
            ("We stayed for two night in a hostel.", "two night", "two nights"),
        ):
            with self.subTest(answer=answer):
                fixed = answer.replace(old, new)
                result = self.review("part2_followup", answer, rewrite=fixed,
                                     correction=f'Change "{old}" to "{new}".', errors=json.dumps([[old, new]]))
                self.assertEqual(result.natural_version, fixed)
                self.assertEqual(result.correction.replacement, new)
                self.assertTrue(any(e.category == "correction" for e in result.edits))

    def test_part1_missing_upgrade_keeps_verified_corrections_only(self):
        answer = "My sister ride to work. Her brother live nearby."
        correction = 'Change "sister ride" to "sister rides".'
        errors = '[["sister ride","sister rides"],["brother live","brother lives"]]'
        for rewrite, headline in ((None, correction), ("  ", correction), (None, "NONE")):
            with self.subTest(rewrite=rewrite, headline=headline):
                result = self.review(answer=answer, rewrite=rewrite, correction=headline, errors=errors)
                self.assertTrue(result.available)
                self.assertEqual(result.natural_status, "not_provided")
                self.assertIsNone(result.natural_version)
                self.assertEqual(result.correction.replacement, "sister rides")
                self.assertEqual([e.replacement for e in result.edits if e.category == "correction"],
                                 ["rides", "lives"])
        mock = self.review(answer=answer, rewrite=None, correction=correction, errors=errors, mode=False)
        self.assertIsNone(mock.natural_status)
        self.assertIsNone(mock.correction)
        self.assertFalse(mock.edits)
        for fields in ({}, dict(correction='Change "sister" to "brother".'),
                       dict(correction=correction, tip=""), dict(correction=correction, coverage="off_topic"),
                       dict(correction=correction, grounded=""), dict(correction=correction, coverage="")):
            with self.subTest(fields=fields):
                result = self.review(answer=answer, rewrite=None, **fields)
                self.assertFalse(result.available)
                self.assertEqual(result.natural_status, "unavailable")
                self.assertIsNone(result.correction)
                self.assertFalse(result.edits)

    def test_an_explicit_clean_verdict_can_offer_concision_without_inventing_a_mistake(self):
        answer = "I became a member of a local club. I had the opportunity to play chess."
        for phase in ("part1", "part2_long", "part3"):
            with self.subTest(phase=phase):
                clean = self.review(phase, answer, rewrite="ALREADY_NATURAL")
                self.assertEqual(clean.natural_version, "I joined a local club. I got the chance to play chess.")
                self.assertEqual(clean.natural_status, "shown")
                self.assertFalse(clean.correction)
                self.assertTrue(clean.edits)
                self.assertFalse(any(e.category == "correction" for e in clean.edits))
                for fields in ({}, {"rewrite": answer}, {"failure": True},
                               {"rewrite": "ALREADY_NATURAL", "coverage": "partial"}):
                    self.assertIsNone(self.review(phase, answer, **fields).natural_version)
                one = self.review(phase, "I had the opportunity to play chess.", rewrite="ALREADY_NATURAL")
                self.assertEqual(one.natural_status, "already_natural")

    def test_scope_and_voice_changes_cannot_be_promoted_by_a_matching_rewrite(self):
        examples = [
            ("I go to school.", "go", "goes"),
            ("She still writes well.", "writes", "write"),
            ("They usually study together.", "study", "studies"),
            ("I still live in the flat my parents bought last spring.", "still live", "still lived"),
            ("The teacher asked us which animal was the fastest.",
             "which animal was the fastest", "which animal the fastest was"),
            ("I stopped to take photos of the lake.", "stopped to take", "stopped taking"),
            ("I share a flat with a friend.", "with a friend", "with friends"),
            ("We might have work tomorrow.", "have work", "have worked"),
            ("They could have help at home.", "have help", "have helped"),
            ("I was nervous. I'd never try food I hadn't seen before.", "I'd never try", "I had never tried"),
            ("I would rather start small than borrow money.", "small", "smaller"),
            ("It was successful in doing the job.", "successful in doing", "successful at doing"),
            ("I was successful at finding a seat.", "successful at finding", "successful in finding"),
            ("I have a few friends in town.", "a few", "few"),
            ("I have little time to read.", "little", "a little"),
            ("I was born in Leeds. I live in York and moved here last year.", "live", "lived"),
            ("I grew up here. I work in a cafe and started there in June.", "work", "worked"),
        ]
        for answer, old, new in examples:
            for phase in ("part1", "part3"):
                with self.subTest(phase=phase, answer=answer):
                    result = self.review(phase, answer, correction=f'Change "{old}" to "{new}".',
                                         errors=json.dumps([[old, new]]), rewrite=answer.replace(old, new))
                    self.assertFalse(result.correction)
                    self.assertFalse(result.natural_version)
                    self.assertFalse(result.edits)

    def test_grammatical_variants_do_not_become_required_corrections(self):
        for before, old, new in (
            ("The reason why I left is that I was tired.", "reason why", "reason"),
            ("I prefer to read outside.", "prefer to read", "prefer reading"),
            ("I prefer cycling here.", "prefer cycling", "prefer to cycle"),
            ("I like to read in my spare time.", "like to read", "like reading"),
        ):
            for phase in ("part1", "part3"):
                result = self.review(phase, before, correction=f'Change "{old}" to "{new}".',
                                     errors=json.dumps([[old, new]]), rewrite=before.replace(old, new))
                self.assertIsNone(result.correction)
                self.assertFalse(any(e.category == "correction" for e in result.edits))

    def test_verified_verb_does_not_authorise_a_new_role(self):
        result = self.review("part3", "I made a photo of my mother.", errors='[["made", "took"]]',
                             rewrite="I took a photo for my mother.")
        self.assertIsNone(result.natural_version)

    def test_rejected_rewrite_keeps_the_fix_and_its_reason(self):
        why = "After “might”, use the base verb: “open”."
        for phase in ("part1", "part3"):
            result = self.review(phase, "The café might opens this afternoon.",
                                 correction='Change "might opens" to "might open".', why=why,
                                 rewrite="The café will definitely open tonight.")
            self.assertEqual(result.natural_status, "withheld")
            self.assertEqual(result.correction.reason, why)
            self.assertIsNone(result.natural_version)
            self.assertNotIn("tonight", result.model_dump_json())

    def test_verified_fix_gets_a_specific_rule_instead_of_generic_praise(self):
        for phase in ("part1", "part3"):
            result = self.review(phase, "That shop might opens tomorrow.",
                                 correction='Change "might opens" to "might open".',
                                 why="This sounds more natural.", rewrite="That shop might open tomorrow.")
            self.assertEqual(result.natural_status, "shown")
            self.assertIn("might", result.correction.reason)
            self.assertIn("base form", result.correction.reason)
            self.assertIsNone(self.review(phase, tip="NONE", rewrite="NONE").correction)

    def test_agreement_explains_the_activity_even_when_the_quote_is_short(self):
        for answer, old, new, activity, noun in (
            ("Not on buses. Looking down at a book make me feel sick.",
             "book make", "book makes", "Looking down at a book", "a book"),
            ("Walking to the shops help me relax.", "help", "helps", "Walking to the shops", "shops"),
        ):
            for phase in ("part1", "part3"):
                with self.subTest(phase=phase, old=old):
                    result = self.review(phase, answer, correction=f'Change "{old}" to "{new}".',
                                         why=f'The subject is "{noun}".')
                    reason = result.correction.reason
                    self.assertIn(f"“{activity}”", reason)
                    self.assertIn("one activity", reason)
                    self.assertIn(new.split()[-1], reason)

    def test_agreement_uses_the_whole_subject_when_the_quote_starts_at_i(self):
        for subject, old, new, why in (
            ("My roommate and I", "I cooks", "I cook", 'The subject is “I”, so use “cook”.'),
            ("My older sister and I", "studies", "study", 'With “I”, we use the base form.'),
            ("You and I", "I goes", "I go", "NONE"),
        ):
            for phase in ("part1", "part3"):
                with self.subTest(phase=phase, subject=subject):
                    answer = f"Yes. {subject} {old.split()[-1]} after work."
                    result = self.review(phase, answer, correction=f'Change "{old}" to "{new}".', why=why)
                    self.assertEqual(result.correction.replacement, new)
                    self.assertIn(f"“{subject}”", result.correction.reason)
                    self.assertIn(f"“we {new.split()[-1]}”", result.correction.reason)
        reason = repair_reason("Yes, Sam and I usually watches films.", "watches", "watch", None)
        self.assertIn("“Sam and I”", reason)
        self.assertIn("“we watch”", reason)

    def test_only_third_person_singular_takes_the_s_ending(self):
        why = ('“A small store” is singular, so it takes “pays”; '
               'singular subjects take a verb ending in “-s” in the present simple.')
        for phase in ("part1", "part3"):
            result = self.review(phase, "A small store pay less rent.",
                                 correction='Change "store pay" to "store pays".', why=why)
            reason = result.correction.reason
            for phrase in ("“A small store”", "third-person singular", "“pays”", "“I pay”", "“you pay”"):
                self.assertIn(phrase, reason)
            self.assertNotIn("singular subjects take", reason.lower())
        for subject in ("I", "You"):
            reason = repair_reason(f"{subject} watches films.", "watches", "watch",
                                   "In the simple present, add -es for a singular subject.")
            self.assertIn("third-person singular", reason)
            self.assertIn("“I watch”", reason)
            self.assertIn("“you watch”", reason)
        reason = repair_reason("My aunt also run a shop.", "also run", "also runs",
                               "If the subject is singular, add -s.")
        self.assertIn("“My aunt”", reason)
        self.assertIn("third-person singular", reason)

    def test_relative_clause_does_not_make_the_nearest_noun_the_subject(self):
        for head, relative, verb in (
            ("A corner shop", "that buys ten boxes at a time", "pay"),
            ("My neighbour", "who looks after two dogs", "walk"),
        ):
            with self.subTest(head=head):
                why = (f'“{head}” is singular, so it takes “{verb}s”; '
                       'singular subjects take a verb ending in “-s” in the present simple.')
                result = self.review("part3", f"{head} {relative} usually {verb} more.",
                                     correction=f'Change "usually {verb}" to "usually {verb}s".', why=why)
                reason = result.correction.reason
                for phrase in (f"“{head}”", "third-person singular", f"“I {verb}”", f"“you {verb}”"):
                    self.assertIn(phrase, reason)
                self.assertNotIn("singular subjects take", reason.lower())
        why = '“A customer” is singular, so use “pays”. Singular subjects take a verb ending in -s.'
        reason = repair_reason("The shop that accepts cards pay a fee.", "pay", "pays", why)
        self.assertIn("third-person singular", reason)
        self.assertNotIn("customer", reason)
        self.assertNotIn("cards", reason)

    def test_distinguish_separate_clauses_and_preserve_accurate_agreement_rules(self):
        for answer, old, new, why in (
            ("My sister works and I cooks.", "I cooks", "I cook", "The subject is “I”, so use “cook”."),
            ("Sam, Alex and I cooks.", "I cooks", "I cook", "The three of us take the base verb “cook”."),
            ("My sister and I cooks.", "I cooks", "I cook", "“My sister and I” is plural, so use “cook”."),
            ("My sister and I cooked.", "cooked", "cook", None),
            ("My sister cook.", "cook", "cooks", "Third-person singular subjects take -s."),
            ("My sister cook.", "cook", "cooks", "3rd-person singular subjects take -s."),
            ("My sister cook.", "cook", "cooks", "“My sister” is a singular subject, so add -s here."),
            ("My sister cook.", "cook", "cooks", "Singular subjects other than “I” and “you” take -s here."),
            ("I cooks.", "cooks", "cook", "A singular subject doesn’t always take -s. Say “I cook”."),
            ("I have two book.", "book", "books", "Add -s to form a plural noun after “two”."),
        ):
            with self.subTest(answer=answer, why=why):
                self.assertEqual(repair_reason(answer, old, new, why), why)

    def test_stop_explains_the_intended_meaning_and_the_alternative(self):
        for answer, old, new, meaning in (
            ("Some children stop enjoy books when every story come with a test.",
             "stop enjoy books", "stop enjoying books", "no longer enjoy"),
            ("I stopped play football last month.", "play", "playing", "no longer play"),
        ):
            result = self.review("part3", answer, correction=f'Change "{old}" to "{new}".',
                                 why='After "stop," use the -ing form.')
            reason = result.correction.reason
            self.assertIn(meaning, reason)
            self.assertIn("stop to do", reason)
            self.assertIn("pause", reason)
            self.assertNotIn("story", reason)

    def test_top_fix_explanation_does_not_teach_a_second_repair(self):
        for answer, old, new, why, focus, other in (
            ("Two year ago we get a bike.", "Two year ago", "Two years ago",
             '“Two” requires the plural “years,” while the past event needs “got”.', "two years", "got"),
            ("The first few article are free if you have credit card.", "The first few article",
             "The first few articles", '“Few” needs a plural, and “credit card” needs an article.',
             "few articles", "credit card"),
            ("It depends of where they live. The bus leave at six.", "depends of", "depends on",
             '"Depends" takes "on," and "bus" is singular, so the verb takes "-s".', "depends on", "bus"),
        ):
            for phase in ("part1", "part3"):
                with self.subTest(phase=phase, old=old):
                    result = self.review(phase, answer, correction=f'Change "{old}" to "{new}".', why=why)
                    self.assertEqual(result.correction.replacement, new)
                    self.assertIn(focus, result.correction.reason)
                    self.assertNotIn(other, result.correction.reason)

    def test_preposition_explanations_distinguish_context_and_word_class(self):
        for answer, old, new, why, hints in (
            ("We meet in Sunday mornings.", "in Sunday mornings", "on Sunday mornings",
             "Use “on” with days and parts of the day.", ("on Sunday mornings", "in the morning")),
            ("In Friday afternoon I coach tennis.", "In", "On", "NONE",
             ("on Friday afternoon", "in the afternoon")),
            ("They are familiar to these tools.", "familiar to", "familiar with",
             "“Familiar” takes the preposition “with.”", ("familiar with", "familiar to me")),
            ("It depends of where we stay.", "depends of", "depends on",
             "“Depends on” is the correct preposition.", ("“depends” is the verb", "preposition “on”", "factor")),
            ("The trip depended of the weather.", "of", "on",
             "“Depend” takes the preposition “on.”", ("depended on", "factor")),
        ):
            for phase in ("part1", "part3"):
                with self.subTest(phase=phase, old=old):
                    result = self.review(phase, answer, correction=f'Change "{old}" to "{new}".', why=why)
                    for hint in hints:
                        self.assertIn(hint, result.correction.reason)

    def test_instruction_cannot_repeat_the_word_it_follows(self):
        for answer, old, new, why in (
            ("It depends of the fare.", "depends of", "depends on", 'Use "depends on" after "depends".'),
            ("The route depended of the tide.", "of", "on", 'After “depended,” use “depended on”.'),
            ("We depend of volunteers.", "depend of", "depend on", 'Use “depend on” after “depend”.'),
        ):
            with self.subTest(why=why):
                result = self.review("part3", answer, correction=f'Change "{old}" to "{new}".', why=why)
                self.assertEqual(result.correction.replacement, new)
                self.assertIn("preposition “on”", result.correction.reason)
                self.assertIn("factor", result.correction.reason)

    def test_after_can_identify_the_correct_word_or_introduce_an_example(self):
        for why in ('Use "on" after "depends".', 'Use “depends on” after “it”.',
                    'After “depends”, use “on”, as in “depends on the weather”.'):
            with self.subTest(why=why):
                self.assertEqual(repair_reason("It depends of the weather.", "depends of", "depends on", why), why)

    def test_recovered_fix_gets_its_own_explanation_when_the_original_fix_is_absent(self):
        for phase, answer, old, new, hint in (
            ("part1", "She told me add salt.", "told me add", "told me to add", "base form"),
            ("part2_long", "One of the drivers waved. One of the guide smiled.",
             "One of the guide", "One of the guides", "plural"),
        ):
            with self.subTest(old=old):
                result = self.review(phase, answer, correction='Change "two chair" to "two chairs".',
                                     errors=json.dumps([["two chair", "two chairs"], [old, new]]),
                                     why='“Two” needs the plural “chairs”.', rewrite=answer.replace(old, new))
                self.assertEqual(result.correction.replacement, new)
                self.assertIn(hint, result.correction.reason)
                self.assertIn(new.lower(), result.correction.reason.lower())
                self.assertNotIn("chairs", result.correction.reason)

    def test_recovered_explanations_require_the_exact_edit_and_no_existing_reason(self):
        for answer, old, new, why in (
            ("He told them wait.", "told them wait", "told them to wait", "Use “to” before the action here."),
            ("One of my friend came.", "friend", "friends", "The group contains several friends."),
            ("They let me stay.", "let me stay", "let me to stay", None),
            ("She told me go.", "told me go", "told me to leave", None),
            ("One of the keys fit.", "fit", "fits", None),
        ):
            with self.subTest(old=old):
                self.assertEqual(repair_reason(answer, old, new, why), why)

    def test_precise_explanations_and_other_subjects_are_left_alone(self):
        for answer, old, new, why in (
            ("My book make me sleepy.", "book make", "book makes", "The subject “my book” is singular."),
            ("Reading on the bus make me dizzy.", "make", "makes",
             "Reading on the bus counts as one thing, so the verb is singular."),
            ("We stop play at six.", "stop play", "stop playing",
             "Use “stop playing” to mean you no longer play."),
            ("I have three ticket.", "three ticket", "three tickets",
             "“Three” calls for a plural noun, so “ticket” becomes “tickets”."),
            ("It depends of the price.", "of", "on", "Say “depends on” to identify the deciding factor."),
            ("It depends of the weather.", "of", "on", "“Depends” takes the preposition “on.”"),
            ("They depend of buses.", "depend of", "depend on",
             "“Depend” takes the preposition “on” to name what they rely on."),
            ("I am familiar to the rules.", "familiar to", "familiar with",
             "Use “familiar with” when you know the rules well."),
            ("We train in Tuesday evenings.", "in Tuesday evenings", "on Tuesday evenings",
             "Use “on” because “Tuesday” specifies which evenings."),
        ):
            with self.subTest(answer=answer):
                result = self.review("part1", answer, correction=f'Change "{old}" to "{new}".', why=why)
                self.assertEqual(result.correction.reason, why)

    def test_third_form_cannot_replace_a_verified_fix_even_as_a_suggestion(self):
        for answer, old, new, third in (
            ("She go to school.", "She go", "She goes", "She going"),
            ("I listen music.", "listen", "listen to", "listen for"),
        ):
            for phase in ("part1", "part2_long", "part3"):
                with self.subTest(phase=phase, answer=answer):
                    good = answer.replace(old, new)
                    result = self.review(phase, answer, errors=json.dumps([[old, new]]),
                                         correction=f'Change "{old}" to "{new}".',
                                         rewrite=answer.replace(old, third), minimal=good)
                    self.assertEqual(result.correction.replacement, new)
                    self.assertEqual(result.natural_version, good)
                    self.assertTrue(any(e.category == "correction" for e in result.edits))

    def test_correction_with_reason_protects_the_whole_rewrite(self):
        for phase in ("part2_long", "part2_followup", "part3"):
            with self.subTest(phase=phase):
                result = self.review(phase, "She go to work. I think that she is happy.",
                                     correction='Change "She go" to "She goes" because she is singular.',
                                     rewrite="She go to work. I think she is happy.")
                self.assertEqual(result.correction.replacement, "She goes")
                self.assertIsNone(result.natural_version)
                self.assertFalse(any(e.category == "suggestion" for e in result.edits))

    def test_why_cannot_quote_only_a_different_correction(self):
        answer = "We contact with each other. They invited us visit them."
        fixes = (("contact with each other", "keep in touch with each other"), ("invited us visit", "invited us to visit"))
        unrelated = 'After “invite someone,” use “to” before the next verb.'
        for phase in ("part1", "part3"):
            result = self.review(phase, answer, errors=json.dumps(fixes), why=unrelated,
                                 correction='Change "contact with each other" to "keep in touch with each other".')
            self.assertIn("communication", result.correction.reason)
            self.assertNotIn("invite", result.correction.reason)
        self.assertIsNone(repair_reason(answer, "contact with", "contact", unrelated, errors=fixes))
        self.assertEqual(repair_reason(answer, *fixes[1], unrelated, errors=fixes), unrelated)
        mixed = "“Last week” puts the action in the past, and “two” requires the plural “days”."
        pairs = (("we stay", "we stayed"), ("two day", "two days"))
        self.assertEqual(repair_reason("Last week we stay for two day.", *pairs[0], mixed, errors=pairs),
                         "“Last week” puts the action in the past.")

    def test_explanation_does_not_teach_unrelated_repairs(self):
        for answer, old, new, why, clue, other in (
            ("We used to singing together.", "used to singing", "used to sing",
             'After "used to", use the base form; use past tense for "last year".', "past habit", "last year"),
            ("They bought two colourful kite.", "two colourful kite", "two colourful kites",
             'A number needs a plural; after “didn’t”, use the base verb.', "kites", "base"),
            ("He was responsible of selling tickets.", "responsible of selling", "responsible for selling",
             '“Responsible” takes “for,” and “end up” is followed by a gerund.', "duty", "end up"),
            ("I haven't saw her.", "haven't saw", "haven't seen",
             'After “have,” use the past participle “seen”; “one” takes a singular verb.', "seen", "singular"),
        ):
            with self.subTest(answer=answer):
                explanation = repair_reason(answer, old, new, why)
                self.assertIn(clue, explanation)
                self.assertNotIn(other, explanation)
        self.assertIsNone(repair_reason("I'm used to singing.", "singing", "sing", None))

    def test_preserve_the_rule_when_the_first_half_of_why_only_states_the_clue(self):
        why = 'The clue is “had been”; in a passive construction, use the past participle “turned”.'
        self.assertEqual(repair_reason("It had been turn into a museum.", "had been turn", "had been turned", why), why)
        reason = repair_reason("I showed him how tune it.", "how tune", "how to tune", None)
        self.assertIn("base form", reason)
        self.assertIn("care", repair_reason("I take responsibility of it.", "responsibility of",
                                            "responsibility for", None))

    def test_mark_a_missing_infinitive_in_a_corroborated_clause(self):
        answer = "We expect everyone pay for lunch. It help the kitchen."
        rewrite = "We expect everyone to pay for lunch. It helps the kitchen."
        for phase in ("part1", "part2_long", "part3"):
            result = self.review(phase, answer, rewrite=rewrite,
                                 correction='Change "It help" to "It helps".', errors='[["It help","It helps"]]')
            self.assertEqual(result.natural_version, rewrite)
            self.assertEqual([e.op for e in result.edits if e.category == "correction"], ["insert", "replace"])

    def test_destination_is_distinct_from_a_purpose_or_a_reception(self):
        answer = "I arrived to the station before noon. My cousins was there."
        natural = answer.replace("was", "were")
        result = self.review("part2_long", answer, rewrite=natural,
                             correction='Change "cousins was" to "cousins were".',
                             errors='[["cousins was","cousins were"]]')
        self.assertEqual(result.natural_version, natural.replace("to the", "at the"))
        self.assertEqual([e.replacement for e in result.edits if e.category == "correction"], ["at", "were"])
        for phrase in ("to a warm welcome", "to help my uncle", "to the sound of applause"):
            story = answer.replace("to the station", phrase)
            expected = story.replace("was", "were")
            self.assertEqual(self.review("part2_long", story, rewrite=expected,
                                         errors='[["cousins was","cousins were"]]').natural_version, expected)

    def test_agreement_belongs_to_the_head_of_a_noun_group(self):
        explanation = repair_reason("This type of exercise help me relax.", "exercise help", "exercise helps",
                                    '“Exercise” is singular, so use “helps”.')
        self.assertIn("agrees with “type”", explanation)
        self.assertIsNone(repair_reason("A number of doctors work here.", "work", "works", None))

    def test_plural_examples_preserve_the_quantity(self):
        self.assertIn("“a few dishes”", repair_reason("I tried a few dish.", "dish", "dishes", None))
        self.assertIn("“few dishes”", repair_reason("Few dish were left.", "dish", "dishes", None))
        why = '“Few” calls for a plural noun, so say “few seats”.'
        self.assertIn("“a few seats”", repair_reason("A few seat were free.", "A few seat", "A few seats", why))

    def test_a_plural_inside_the_subject_is_not_a_third_person_verb(self):
        for answer, old in (("The cost of two ticket is too high.", "ticket"),
                            ("Walking for two hour helps me relax.", "hour"),
                            ("The number of international student is small.", "student")):
            why = "Use a plural noun here."
            self.assertEqual(repair_reason(answer, old, old + "s", why), why)

    def test_a_word_ending_or_a_nearby_noun_alone_is_not_a_rule(self):
        for answer, old, new in (
            ("Something in the book make me laugh.", "make", "makes"),
            ("Morning in the city feel different.", "feel", "feels"),
            ("I saw a bus stop sign.", "sign", "signing"),
            ("I stop work early. They stop work later.", "stop work", "stop working"),
        ):
            with self.subTest(answer=answer):
                self.assertIsNone(repair_reason(answer, old, new, None))

    def test_why_cannot_leak_internal_fields_or_speculate_about_speech(self):
        for phrase in ("SUPPORT: guided", "See https://example.invalid", "IELTS band 8",
                       "Work on pronunciation.", "ALREADY_NATURAL", "Change this. ERROR_PAIRS: []"):
            self.assertIsNone(parse_coaching_notes(f"WHY: {phrase}").why)
        self.assertEqual(parse_coaching_notes('WHY: Use a plural here: “days”.').why,
                         'Use a plural here: “days”.')

    def test_only_preserve_existing_also(self):
        self.assertIsNotNone(grounded_correction_candidate(
            "My aunt also run a shop.", "also run", "also runs"))
        self.assertIsNone(grounded_correction_candidate(
            "My aunt run a shop.", "run", "also runs"))

    def test_a_model_pair_is_not_permission_to_change_the_underlying_fact(self):
        for answer, before, after in (
            ("I can stay if Sam and Lisa come.", "and", "or"),
            ("I gave a talk for a local charity.", "for", "with"),
            ("My passport is in my desk.", "in my desk", "on my desk"),
            ("I meet my friends at 7 am.", "at 7 am", "at 7"),
            ("I met my uncle last June. He lives in Leeds. We visited his studio.", "lives", "lived"),
            ("I always talk about the trip we took last autumn.", "talk", "talked"),
            ("I think the film I saw last spring is too long.", "think", "thought"),
            ("I live in 西安 and my sister moved away.", "in 西安", "in 北京"),
        ):
            for phase in ("part1", "part2_long", "part3"):
                with self.subTest(phase=phase, answer=answer):
                    result = self.review(phase, answer, rewrite=answer.replace(before, after),
                                         correction=f'Change "{before}" to "{after}".',
                                         errors=json.dumps([[before, after]]))
                    self.assertIsNone(result.correction)
                    self.assertIsNone(result.natural_version)
                    self.assertFalse(result.edits)

    def test_preserve_quantity_and_required_articles_during_style_changes(self):
        for original, candidate in (
            ("I work from home due to the fact that I have a baby.",
             "I work from home because I have babies."),
            ("There is a cinema in close proximity to my flat.", "There are cinemas near my flat."),
            ("The time it takes me to drive home is an hour.", "It takes me hours to drive home."),
        ):
            with self.subTest(candidate=candidate):
                text, _, _ = select_natural(original, candidate, None, "text")
                self.assertNotEqual(text, candidate)
        original = "I enjoy cup of tea after work."
        repaired = "I enjoy a cup of tea after work."
        text, _, _ = select_natural(original, "After work, I like cup of tea.", repaired,
                                    "text", ("cup of tea", "a cup of tea"), baseline=repaired)
        self.assertEqual(text, repaired)

    def test_long_answer_recovers_all_corroborated_sentences_or_none(self):
        answer = "We arrived in June. They gives us two tickets. My aunt live nearby."
        repaired = "We arrived in June. They give us two tickets. My aunt lives nearby."
        def review(rewrite):
            return self.review("part2_long", answer, correction='Change "They gives" to "They give".',
                               errors='[["They gives","They give"],["aunt live","aunt lives"]]', rewrite=rewrite)

        proposal = repaired.replace("June", "July")
        self.assertEqual(review(proposal).natural_version, repaired)
        self.assertIsNone(review(proposal.replace("two", "three")).natural_version)
        self.assertIsNone(review(proposal.replace("lives", "live")).natural_version)

    def test_local_style_recovery_keeps_the_condition_amount_and_speaker(self):
        original = "I would have a preference for cycling if the journey took under an hour."
        result = self.review("part1", original, rewrite="I prefer cycling to work every day.")
        self.assertEqual(result.natural_version, "I would prefer cycling if the journey took under an hour.")
        self.assertIsNone(result.correction)
        self.assertFalse(any(edit.category == "correction" for edit in result.edits))
        self.assertIsNone(self.review("part1", original).natural_version)

    def test_question_echo_does_not_import_a_second_condition(self):
        original = "I think it should. Many student need it."
        fix = ("Many student", "Many students")
        proposal = "I think it should be free. Many students need it."
        for question, expected in (
            ("Should transport be free?", proposal),
            ("Should transport be free to residents?", None),
            ("Should transport be cheaper?", None),
            ("Should transport be free or subsidised?", None),
        ):
            text, _, _ = select_natural(original, proposal, None, "text", fix, question=question)
            self.assertEqual(text, expected)
