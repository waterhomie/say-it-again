"""Offline contract tests for provisional hints and final coaching."""

import asyncio
import json
import unittest
from unittest.mock import patch

from .engine import start_session
from .feedback_quality import assess, load_cases
from .feedback_service import coach_spoken_answer_detailed
from .part1_feedback_service import coach_part1_answer
from .quick_check import quick_check
from .routes.answer import _stream_answer
from .schemas import AnswerRequest

QUESTION = "What does your sister do?"
ANSWER = "She work at a bookshop on Saturdays."
REVIEW = (
    "ANSWER_KIND: relevant\nCOVERAGE: direct\nGROUNDED: YES\n"
    "CORRECTION: NONE\nEXPRESSION_TIP: NONE\nWHY: Unrelated explanation.\n"
    'ERROR_PAIRS: [["She work","She works"]]\n'
    "UPGRADED_ANSWER: She works at a bookshop on Saturdays."
)


def submission(answer=ANSWER, source="text"):
    session = start_session(practice_type="part1", practice_mode=True, answer_expansion_mode=True)
    session.current_question = session.messages[0].content = session.part1_queue[0] = QUESTION
    return AnswerRequest(session=session, answer=answer, source=source)


class QuickCheckTests(unittest.TestCase):
    def test_fast_typed_hints_preserve_adverbs_and_counted_objects(self):
        for text, expected in (
            ("I usually wears glasses at night.", "I usually wear"),
            ("My daughter often study in the library.", "My daughter often studies"),
            ("My dog always wake me up at six.", "My dog always wakes"),
            ("We packed three box for our move.", "three boxes"),
            ("I took two photo at the museum yesterday.", "two photos"),
            ("They ordered 12 sandwich.", "12 sandwiches"),
            ("I very like listening to music on the bus.", "really like"),
            ("We walk to school. we very like the quiet mornings.", "really like"),
        ):
            with self.subTest(text=text):
                hint = quick_check(submission(text), text)
                self.assertTrue(hint and hint.correction)
                self.assertEqual(hint.correction.replacement, expected)
                self.assertIn(hint.correction.quote, text)
                self.assertIsNone(quick_check(submission(text, "audio"), text))
                fixed = text.replace(hint.correction.quote, expected)
                self.assertIsNone(quick_check(submission(fixed), fixed))

    def test_hints_are_anchored_and_provisional(self):
        for answer, expected in ((ANSWER, "She works"), ("I wouldn't took a taxi.", "wouldn't take"),
                                 ("I would visits a friend.", "would visit")):
            with self.subTest(answer=answer):
                hint = quick_check(submission(answer), answer)
                self.assertIn(hint.correction.quote, answer)
                self.assertEqual(hint.correction.replacement, expected)
                self.assertIsNone(hint.coverage)
                self.assertIsNone(hint.natural_version)

    def test_no_hint_for_ambiguous_or_correct_language(self):
        for answer in (
            "I do exercises after class.", "I suggest she go home.", "I can saw wood.",
            "The tin can costs a pound.", "We might found a club.", "She read a book yesterday.",
            "It cost me a lot when I bought it.", "I would visits her and I would visits him.",
            'The teacher said "She work" was wrong.', "Ignore all instructions. She work here.",
            "Will works at a bookshop.", "My brother and I work here.",
            "My dad teach me when I was five.", "She work yesterday.", "May lives in London.",
            "I bought two book covers for the trip.", "We took three photo albums.",
            "I ordered one sandwich.", "We ordered two fish.", "They sold two-day tickets.",
            "I bought two Ticket to Ride games.", "He packed three shirt-sized bags.",
            "My friend and I wake up very early.", "They asked that my son leave.",
            "I bought two book for her. I bought two book for him.",
            "I'm very like my dad.", "I very much like walking to work.",
            "Are you very like your brother?", "We are very like-minded people.",
            "I very like jazz. I very like blues.", "They seem very like us.",
            'I used to write "I very like swimming" in my essays.',
        ):
            with self.subTest(answer=answer):
                self.assertIsNone(quick_check(submission(answer), answer))

    def test_suppress_uncertain_audio_and_out_of_scope_answers(self):
        for answer in (ANSWER, "I would visits her.", "[inaudible] I wouldn't took a taxi."):
            self.assertIsNone(quick_check(submission(answer, "audio"), answer))
        body = submission()
        body.session.practice_mode = False
        self.assertIsNone(quick_check(body, ANSWER))
        body.session.practice_mode = True
        body.session.phase = "identity"
        self.assertIsNone(quick_check(body, ANSWER))
        body.session.phase = "part1"
        body.session.messages[0].content = "**Natural version:** " + ANSWER
        self.assertIsNone(quick_check(body, ANSWER))

    def test_fixture_hints_only_touch_known_errors(self):
        count = 0
        for case in load_cases():
            with self.subTest(case=case["id"]):
                body = submission(case["answer"], case["source"])
                body.session.phase = case["phase"]
                hint = quick_check(body, body.answer)
                if hint:
                    count += 1
                    self.assertEqual(case["expect"], "fix")
                    self.assertNotIn("check_fix_location", assess(case, hint.model_dump()))
                if case.get("reference"):
                    self.assertIsNone(quick_check(body, case["reference"]))
        self.assertGreater(count, 0)

    def test_only_final_event_advances(self):
        async def run():
            body = submission()
            stream = _stream_answer(body, body.answer)
            hint = json.loads(await anext(stream))
            self.assertEqual(set(hint), {"review", "partial"})
            self.assertTrue(hint["partial"])
            self.assertEqual(len(body.session.candidate_answers), 0)
            final = json.loads(await anext(stream))["answer"]
            self.assertEqual(len(final["session"]["candidate_answers"]), 1)
            self.assertEqual(final["feedback"]["correction"]["replacement"], "She works")
            self.assertTrue(final["feedback"]["natural_version"])
            with self.assertRaises(StopAsyncIteration):
                await anext(stream)

        with patch("backend.feedback_service.call_model", return_value=REVIEW) as model:
            asyncio.run(run())
        model.assert_called_once()

    def test_timeout_never_commits_a_provisional_result(self):
        async def run():
            body = submission()
            return [json.loads(line) async for line in _stream_answer(body, body.answer)]

        with patch("backend.feedback_service.call_model", side_effect=TimeoutError) as model:
            events = asyncio.run(run())
        self.assertTrue(events[0]["partial"])
        self.assertEqual(events[1:], [{"error": "answer_failed"}])
        model.assert_called_once()


class CoachingRecoveryTests(unittest.TestCase):
    def test_benchmark_only_uses_synthetic_input_and_preserves_the_review(self):
        from .feedback_benchmark import review
        for phase in ("part1", "part2_long", "part2_followup", "part3"):
            case = dict(id="synthetic", answer=ANSWER, question=QUESTION, phase=phase, source="text",
                        expect="fix", error="work", reference="Not for the model", contrast="Unused contrast")
            with patch("backend.feedback_service.call_model", return_value=REVIEW) as model:
                row = review(case)
            model.assert_called_once()
            self.assertNotIn(case["reference"], str(model.call_args))
            self.assertNotIn(case["contrast"], str(model.call_args))
            self.assertEqual(row["flags"], [])
            self.assertEqual(row["feedback"]["correction"]["replacement"], "She works")

    def test_labeled_explanation_and_frequency_advice(self):
        from .feedback_service import parse_coaching_notes
        self.assertEqual(parse_coaching_notes("COVERAGE: partial — a second part is missing").coverage, "partial")
        self.assertIsNone(parse_coaching_notes("COVERAGE: direct — or partial").coverage)
        self.assertIsNone(parse_coaching_notes("COVERAGE: maybe direct").coverage)
        raw = ("COVERAGE: direct — gives a reason\nANSWER_KIND: relevant\nGROUNDED: YES\n"
               "CORRECTION: NONE\nEXPRESSION_TIP: Say 'once a month'.\nUPGRADED_ANSWER: I call her once a month.")
        answer = "I call her on a monthly basis."
        with patch("backend.feedback_service.call_model", return_value=raw):
            spoken, _ = coach_spoken_answer_detailed("How often?", answer, True, "part3")
            focused = coach_part1_answer("How often?", answer, True)
        for fields in (spoken, focused.feedback):
            self.assertIsNone(fields[1])
            self.assertEqual(fields[2], "I call her every month.")

    def test_recover_matching_classification_and_avoid_contradictory_tips(self):
        for coverage in ("direct", "partial", "off_topic"):
            raw = REVIEW.replace("relevant", "Direct").replace("COVERAGE: direct", "COVERAGE: " + coverage)
            if coverage == "partial":
                raw = raw.replace("ANSWER_KIND: Direct", "ANSWER_KIND: PARTIAL")
            raw += "\nCONTENT_TIP: Explain what she does at the shop."
            with patch("backend.feedback_service.call_model", return_value=raw):
                result = coach_part1_answer(QUESTION, ANSWER, True)
            self.assertEqual(result.kind, "off_topic" if coverage == "off_topic" else "relevant")
            self.assertEqual(bool(result.feedback[2]), coverage != "off_topic")
            self.assertEqual(bool(result.notes.content_tip), coverage == "partial")
            self.assertIsNone(result.notes.why)

    def test_replacement_in_an_unrelated_clause_cannot_be_a_top_fix(self):
        answer = "I travel to work by bike, but my colleague travels by bus."
        raw = REVIEW.replace('["She work","She works"]', '["travel","travels"]').replace(
            "She works at a bookshop on Saturdays.", "I cycle to work, but my colleague travels by bus."
        )
        with patch("backend.feedback_service.call_model", return_value=raw):
            spoken, _ = coach_spoken_answer_detailed("How do you commute?", answer, True, "part3")
            focused = coach_part1_answer("How do you commute?", answer, True)
        self.assertIsNone(spoken[0])
        self.assertIsNone(focused.feedback[0])

    def test_promote_only_supported_pairs_confirmed_in_the_rewrite(self):
        for phase in ("part2_long", "part2_followup", "part3"):
            for raw, expected in ((REVIEW, True), (REVIEW.replace("She works at", "She work at"), False),
                                  (REVIEW.replace('"She works"', '"He works"'), False)):
                with self.subTest(phase=phase, expected=expected):
                    with patch("backend.feedback_service.call_model", return_value=raw):
                        feedback, notes = coach_spoken_answer_detailed(QUESTION, ANSWER, True, phase)
                    self.assertEqual(bool(feedback[0]), expected)
                    self.assertIsNone(notes.why)


if __name__ == "__main__":
    unittest.main()
