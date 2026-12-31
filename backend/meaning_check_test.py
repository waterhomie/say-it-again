"""Natural Version safety and recovery. No model install, network or credentials required."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import meaning_check, meaning_model
from .answer_feedback_service import build_answer_feedback
from .feedback_guard import supported_pair
from .feedback_service import coach_spoken_answer_detailed, rewrite_fields
from .natural_version import rewrite_guard_reason, select_natural
from .part1_paraphrase import register_suggestion
from .part1_feedback_service import coach_part1_answer


SOURCE = "I always find it difficult to concentrate in a café."
SPOKEN = "I always have trouble focusing in a café."


def select(a, b, **kwargs):
    return select_natural(a, b, None, "text", allow_original_sentences=True, **kwargs)[0]


class MeaningAssertions(unittest.TestCase):
    """A high semantic score can support a reading, never override a changed fact."""

    def test_linked_action_and_possession_require_one_unambiguous_head(self):
        from .feedback_guard import supported_pair

        examples = (
            ("When we got home we helped them cook and eat dinner.", "and eat", "and ate"),
            ("When I got home I watched them sing and play.", "and play", "and played"),
            ("He saw me sit and read a book.", "sit", "sat"),
            ("He asked me to sit and eat with him.", "and eat", "and ate"),
            ("She told them how to buy and sell tickets.", "and sell", "and sold"),
            ("I hang posters after class.", "hang", "hung"),
            ("Both my sister who lives abroad and my brother called.", "my sister", "my sisters"),
            ("Both my mother and my grandmother came.", "my mother", "my mothers"),
            ("I asked my teacher because I was stuck.", "my teacher", "my teachers"),
        )
        for answer, old, new in examples:
            with self.subTest(old=old), patch.object(meaning_check, "entailment", return_value=(1., 1.)):
                self.assertFalse(supported_pair(answer, old, new))
                self.assertNotEqual(select(answer, answer.replace(old, new)), answer.replace(old, new))

    def test_purpose_reduction_keeps_the_object_even_if_a_judge_approves_the_swap(self):
        for text, shortened, swap in (
            ("She kept these folders for the purpose of saving her receipts.",
             "She kept these folders to save her receipts.", "sketches"),
            ("We bought two bags for the purpose of carrying dog food.",
             "We bought two bags to carry dog food.", "cat food"),
        ):
            with self.subTest(text=text), patch.object(meaning_check, "entailment", return_value=(1., 1.)):
                misleading = shortened.replace("dog food", swap).replace("receipts", swap)
                self.assertEqual(select(text, shortened), shortened)
                self.assertIn(select(text, misleading), (None, shortened))

    def assert_contrasts(self, source, candidate, *changes):
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            for old, new in changes:
                with self.subTest(change=(old, new)):
                    self.assertIn(old, candidate)
                    changed = candidate.replace(old, new)
                    self.assertNotEqual(select(source, changed), changed)


class GroundedStyleTests(MeaningAssertions):
    def test_shortening_retains_duration_actor_and_comparison(self):
        examples = (
            ("It doesn't take a long time for us to check the tyres.",
             "It doesn't take us long to check the tyres.", ("us", "them"), ("doesn't", "didn't")),
            ("It takes a considerable amount of time to plan each route.",
             "It takes quite a while to plan each route.", ("quite a while", "a while"), ("each", "one")),
            ("Taking the bus costs us less money than hiring a car.",
             "Taking the bus costs us less than hiring a car.", ("less", "more"), ("us", "me")),
        )
        for original, candidate, *swaps in examples:
            with self.subTest(original=original), patch.object(meaning_check, "entailment", return_value=None):
                self.assertEqual(select(original, candidate), candidate)
            self.assert_contrasts(original, candidate, *swaps)

    def test_temporal_comma_does_not_change_the_action_or_its_arguments(self):
        for original, candidate, change in (
            ("After my shift, I made a phone call to the clinic.",
             "After my shift I called the clinic.", ("clinic", "pharmacy")),
            ("Before the party we had a discussion about what we should bring.",
             "Before the party, we discussed what we should bring.", ("should", "could")),
        ):
            with self.subTest(candidate=candidate), patch.object(meaning_check, "entailment", return_value=(.99, .99)):
                self.assertEqual(select(original, candidate), candidate)
                self.assert_contrasts(original, candidate, change, ("After", "Before") if "After" in candidate
                                      else ("Before", "After"))
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertIsNone(select("I made a phone call to book a room.", "I called book a room."))

    def test_independent_rewording_survives_only_with_all_repairs_and_original_facts(self):
        original = "She like tea. I made a decision to stay. I have two dogs."
        repaired = original.replace("She like", "She likes")
        wanted = repaired.replace("made a decision", "decided")
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            candidate = wanted.replace("two dogs", "five dogs")
            self.assertEqual(select(original, candidate, baseline=repaired, verified_repairs=True), wanted)
            for bad in (candidate, candidate.replace("She likes", "She like"), candidate.replace("I decided", "We decided")):
                self.assertNotEqual(select(original, bad, baseline=repaired, verified_repairs=True), bad)
            self.assertNotEqual(select(original, candidate, baseline=repaired), wanted)

    def test_proving_a_local_reduction_never_proves_a_different_fact(self):
        for original, spoken, changes in (
            ("We can make an appointment without having to make a phone call.",
             "We can book an appointment without having to call.",
             (("We", "They"), ("can", "must"), ("without", "by"))),
            ("I was responsible for the task of sorting these cards.",
             "I was responsible for sorting these cards.",
             (("sorting", "printing"), ("cards", "books"), ("these cards", "those books"))),
            ("I was responsible for the task of sorting these cards.",
             "My job was to sort these cards.",
             (("sort", "print"), ("was", "is"), ("My", "Her"))),
            ("The reason we chose that path was that it was quieter.",
             "We chose that path because it was quieter.",
             (("quieter", "safer"), ("path", "train"), ("because", "although"))),
        ):
            with self.subTest(original=original), patch.object(meaning_check, "entailment", return_value=(.999, .999)):
                self.assertEqual(select(original, spoken), spoken)
                self.assert_contrasts(original, spoken, *changes)
        from .spoken_alignment import direct_reasons
        duty = "I was responsible for the task of sorting donated food."
        self.assertEqual(select(duty, "I sorted donated food."), "My job was to sort donated food.")
        self.assertNotEqual(select(duty, "I sold donated food."), "I sold donated food.")
        embedded = "The reason we thought that phones mattered was that nobody called."
        self.assertEqual(direct_reasons(embedded), embedded)

    def test_an_opportunity_is_not_an_event_and_a_habit_keeps_its_frequency(self):
        with patch.object(meaning_check, "entailment", return_value=(1., 1.)):
            a = "Several children get a chance to meet the musicians."
            b = "Several children meet the musicians."
            self.assertNotEqual(select(a, b), b)
            self.assertNotEqual(select(b, a), a)
            a = "I am in the habit of growing mint in my garden."
            self.assertEqual(select(a, "I grow mint in my garden."), "I regularly grow mint in my garden.")
            self.assert_contrasts(a, "I grow mint in my garden.", ("mint", "sage"), ("my", "their"))

    def test_time_is_supported_by_a_specific_event_and_a_linked_past_action(self):
        for text, verb, past in (
            ("A friend ask me to help out, and I said yes.", "ask", "asked"),
            ("My friends finish before I did.", "finish", "finished"),
        ):
            self.assertTrue(supported_pair("We went to a fair. " + text, verb, past))
            self.assertFalse(supported_pair(text, verb, past))
        self.assertFalse(supported_pair("We went to a fair. My friends finish at five.", "finish", "finished"))
        self.assertFalse(supported_pair("We went to a fair. My friends work there and I said hello.", "work", "worked"))
        self.assertTrue(supported_pair("When I got home, I hang it up and leave it there until it was dry.",
                                       "leave it", "left it"))
        self.assertTrue(supported_pair("I bought two lamps. I hang them outside because the hall was full. "
                                       "We took them down after dinner.", "hang", "hung"))
        self.assertFalse(supported_pair("I hang them outside because the hall was full.", "hang", "hung"))
        self.assertFalse(supported_pair("When I got home I watched it jump and run.", "run", "ran"))
        self.assertTrue(supported_pair("I lost it. On Tuesday I get an email. A neighbour had found it.",
                                       "I get", "I got"))
        for claim in ("On Tuesday I get an email.", "Each Tuesday I get an email.",
                      "I lost it. On Tuesday I get an email if someone finds it. He called later.",
                      "I called the shop. On Tuesday I get an email. I went to bed."):
            self.assertFalse(supported_pair(claim, "I get", "I got"))
        trip = "I broke a chair. We drive to the workshop to get a drill. It took us ten minutes to fix it."
        self.assertTrue(supported_pair(trip, "We drive", "We drove"))
        self.assertFalse(supported_pair(trip.replace("took us", "took him"), "We drive", "We drove"))
        gift = "My sister buy me a scarf for my graduation. The first time I wore it I got lots of compliments."
        self.assertTrue(supported_pair(gift, "sister buy", "sister bought"))
        self.assertFalse(supported_pair(gift.split(".")[0], "sister buy", "sister bought"))
        self.assertFalse(supported_pair(gift.replace("buy", "buys"), "sister buys", "sister bought"))
        self.assertFalse(supported_pair("I saw my sister buy me a scarf.", "sister buy", "sister bought"))

    def test_recover_a_clear_article_from_the_accepted_text_only(self):
        from .feedback_guard import confirmed_usage_pairs
        self.assertIn(("a hour", "an hour"), confirmed_usage_pairs("We waited half a hour.", "We waited half an hour."))
        self.assertFalse(confirmed_usage_pairs("We waited a hour.", "We waited a while."))
        self.assertFalse(confirmed_usage_pairs("It was a hotel.", "It was an hotel."))
        self.assertFalse(confirmed_usage_pairs("I bought a herb.", "I bought an herb."))

    def test_misquotation_needs_both_a_local_rule_and_the_exact_proposed_edit(self):
        from .feedback_guard import misquoted_usage_pairs

        text = "We left half a hour later."
        proposal = "We left half an hour later and stopped for coffee."
        quote = ("a half a hour", "half an hour")
        self.assertEqual(misquoted_usage_pairs(text, proposal, (quote,)), (("a hour", "an hour"),))
        self.assertFalse(misquoted_usage_pairs(text, None, (quote,)))
        self.assertFalse(misquoted_usage_pairs(text, text, (quote,)))
        self.assertFalse(misquoted_usage_pairs(text, proposal, (("left half a hour late", "half an hour"),)))
        self.assertFalse(misquoted_usage_pairs(text, proposal, (("quite a hour", "half an hour"),)))
        self.assertFalse(misquoted_usage_pairs(text + " I waited a hour.", proposal, (quote,)))

    def test_valid_spoken_complement_is_not_a_required_fix(self):
        from .part1_feedback_service import grounded_correction_candidate
        for answer, before, after in (
            ("I like it quiet.", "I like it quiet", "I like it to be quiet"),
            ("My brother prefers it hot.", "it hot", "it to be hot"),
            ("I prefer it to be simple.", "it to be simple", "it simple"),
        ):
            self.assertIsNone(grounded_correction_candidate(answer, before, after))
            self.assertFalse(supported_pair(answer, before, after))
        self.assertTrue(supported_pair("She like it quiet.", "She like", "She likes"))

    def test_top_fix_and_error_pair_may_quote_different_context_for_the_same_patch(self):
        from .feedback_edits import fixes_agree
        a = "I didn't had a choice."
        pairs = (("didn't had", "didn't have"),)
        top = ("I didn't had", "I didn't have")
        self.assertTrue(fixes_agree(a, top, pairs, pairs))
        self.assertFalse(fixes_agree(a, top, pairs, pairs + (("choice", "job"),)))
        self.assertFalse(fixes_agree(a, ("I didn't had", "I couldn't have"), pairs, pairs))
        self.assertFalse(fixes_agree(a + " " + a, top, pairs, pairs))

    def test_reason_has_to_retain_both_events_even_in_an_unpunctuated_transcript(self):
        a = "the reason i cancelled the lesson was that my bike broke and it still hasn't been repaired"
        b = "I cancelled the lesson because my bike broke, and it still hasn’t been repaired."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), b)
            self.assertFalse(supported_pair(a, a, b))
        self.assert_contrasts(a, b, ("because", "although"), ("cancelled", "booked"),
                              ("still hasn’t", "has"), ("my bike", "my train"))
        with patch.object(meaning_check, "entailment", return_value=(1., 1.)):
            self.assertIsNone(select(a, "My bike broke and it still hasn't been repaired."))
            self.assertIsNone(select(a, "I cancelled the lesson."))

    def test_deciding_is_not_doing_and_does_not_settle_an_open_question(self):
        a = "They have not yet made a decision about whether they will move abroad."
        b = "They haven't decided yet whether they'll move abroad."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), b)
            self.assertFalse(supported_pair(a, a, b))
        self.assert_contrasts(a, b, ("whether they'll", "to"), ("haven't", "have"),
                              ("they'll", "they can"), ("yet ", ""))
        for unsafe in ("They decided to move abroad.", "They moved abroad.", "They haven't decided yet."):
            with self.subTest(unsafe=unsafe):
                kept = select(a, unsafe)
                if kept:
                    self.assertEqual(kept, "They have not yet decided whether they will move abroad.")

    def test_narrative_needs_local_timing_and_the_same_object(self):
        frame = "Last Wednesday my uncle brought two boxes. {} My cousins picked them up that evening."
        for verb, past in (("pack", "packed"), ("wrap", "wrapped")):
            action = f"I {verb} them in cloth because I didn't have any paper."
            story = frame.format(action)
            self.assertTrue(supported_pair(story, verb, past))
            self.assertEqual(select(story, story.replace(verb, past)), story.replace(verb, past))
            self.assertFalse(supported_pair(story, verb + " them", past + " it"))
            for text in (action, frame.format(action.replace("I ", "I still ", 1)),
                         frame.format(action.replace("because I didn't have any paper", "each week")),
                         frame.format(action.replace("because I didn't have any paper", "because it saves paper"))):
                with self.subTest(text=text):
                    self.assertFalse(supported_pair(text, verb, past))
        self.assertFalse(supported_pair(frame.format("I keep them because I had no choice."), "keep", "kept"))

    def test_agreement_does_not_link_different_stems_or_legitimise_reverse_errors(self):
        for who, verb, correct in (("My sister", "refuse", "refuses"), ("She", "propose", "proposes"),
                                    ("They", "promises", "promise")):
            original = f"{who} {verb} to help."
            self.assertTrue(supported_pair(original, verb, correct))
            self.assertFalse(supported_pair(original.replace(verb, correct), correct, verb))
            self.assertFalse(supported_pair(original, verb, "hopes"))

    def test_irregular_past_is_not_an_uninflected_present_tense_stem(self):
        for subject in ("She", "He", "My sister", "Their teacher"):
            for predicate in ("chose the blue one", "rose at dawn", "arose early"):
                past = predicate.split()[0]
                original = f"{subject} {predicate}."
                with self.subTest(text=original):
                    self.assertFalse(supported_pair(original, past, past + "s"))
                    self.assertIsNone(select(original, original.replace(past, past + "s")))

    def test_specific_objects_keep_their_number_even_if_the_judge_always_agrees(self):
        with patch.object(meaning_check, "entailment", return_value=(1., 1.)):
            for singular, plural in (("fee", "fees"), ("key", "keys"), ("box", "boxes"),
                                     ("letter", "letters"), ("diary", "diaries"), ("scarf", "scarves")):
                for word, other in ((singular, plural), (plural, singular)):
                    for frame in ("I checked the {}.", "I found the {} in my bag."):
                        with self.subTest(noun=word, frame=frame):
                            original, proposal = frame.format(word), frame.format(other)
                            self.assertFalse(supported_pair(original, word, other))
                            self.assertIsNone(select(original, proposal))
                            self.assertEqual(meaning_check.recover_style(original, proposal, source="text"), original)
        self.assertTrue(supported_pair("I found two key in my bag.", "two key", "two keys"))

    def test_time_reductions_retain_the_original_approximation_unit_and_context(self):
        for a, b in (("I stayed there for a period of about three weeks.", "I stayed there for about three weeks."),
                     ("I waited for a period of half an hour.", "I waited for half an hour."),
                     ("We stayed for a period of about half a day.", "We stayed for about half a day."),
                     ("In the month of August, I took a break.", "In August, I took a break.")):
            self.assertIsNone(rewrite_guard_reason(a, b))
            self.assertEqual(select(a, b), b)
            self.assertFalse(supported_pair(a, a, b))
        self.assert_contrasts("I stayed there for a period of about three weeks.",
                              "I stayed there for about three weeks.", ("about ", ""), ("weeks", "months"))

    def test_spoken_shortcuts_need_the_same_claim_and_support_in_both_directions(self):
        for source, spoken, changes in (
            ("We could make a reduction in the number of meetings.", "We could reduce the number of meetings.",
             (("could", "can"), ("reduce", "increase"), ("meetings", "phone calls"))),
            ("Our school made a reduction in the cost of lunch.", "Our school reduced the cost of lunch.",
             (("Our", "Their"), ("reduced", "reduces"), ("cost", "length"))),
            ("They now have the ability to work on trains.", "They can now work on trains.",
             (("can now", "now"), ("can now", "can"), ("work", "study"))),
            ("The reason for my interest in that course is that I enjoy maths.",
             "The reason I'm interested in that course is that I enjoy maths.",
             (("course", "school"), ("enjoy", "hate"), ("I'm", "he's"))),
            ("I experienced a great sense of relief when the bus arrived.",
             "I felt greatly relieved when the bus arrived.",
             (("when", "before"), ("greatly ", ""), ("bus", "train"))),
            ("I relax by means of listening to music.", "I relax by listening to music.",
             (("relax", "study"), ("music", "podcasts"), ("listening to", "playing"))),
            ("I had difficulty in finding the address.", "I had difficulty finding the address.",
             (("finding", "choosing"), ("difficulty", "no difficulty"))),
            ("They had no difficulty in learning my name.", "They had no difficulty learning my name.",
             (("my", "her"), ("no ", ""), ("learning", "forgetting"))),
            ("My uncle gave me some assistance with setting up the tent.", "My uncle helped me set up the tent.",
             (("uncle", "aunt"), ("me", "him"), ("tent", "shop"), ("set up", "take down"))),
            ("I made a purchase of a bicycle for my daughter.", "I bought a bicycle for my daughter.",
             (("a bicycle", "two bicycles"), ("daughter", "son"))),
            ("One of the reasons why we moved is because our rent went up.",
             "One reason we moved is that our rent went up.",
             (("our", "their"), ("up", "down"), ("One reason", "The only reason"))),
            ("He gave me the information that the train was early.", "He told me the train was early.",
             (("me", "her"), ("early", "late"), ("train", "bus"), ("was", "wasn't"))),
        ):
            with self.subTest(source=source):
                with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
                    self.assertEqual(select(source, spoken), spoken)
                for support in (None, (.2, .999), (.999, .2)):
                    with patch.object(meaning_check, "entailment", return_value=support):
                        self.assertIsNone(select(source, spoken))
                self.assert_contrasts(source, spoken, *changes)

    def test_remove_only_the_repeated_action_or_personal_opinion(self):
        original = "I walk to work. The reason why I walk to work is that I live nearby."
        spoken = "I walk to work because I live nearby."
        stance = "In my personal opinion, I think we might need more trees."
        concise = "I think we might need more trees."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(original, spoken), spoken)
            self.assertIsNone(select(stance, concise))
        with patch.object(meaning_check, "entailment", return_value=(1., 1.)):
            self.assertEqual(select(stance, concise), concise)
        self.assert_contrasts(original, spoken, ("work", "school"), ("because", "although"))
        self.assert_contrasts(stance, concise, ("I think ", ""), ("might", "will"))
        with patch.object(meaning_check, "entailment", return_value=(1., 1.)):
            self.assertIsNone(select(original.replace("work.", "work on Fridays."), spoken))

    def test_shorter_reporting_phrase_is_optional_wording(self):
        source = "He gave me the information that the train was early."
        pair = "gave me the information that", "told me"
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertTrue(meaning_check.supported_style_edit(source, *pair))
            self.assertFalse(supported_pair(source, *pair))

    def test_weaker_plans_and_explicit_emphasis_survive_even_a_high_similarity_score(self):
        for before, after in (
            ("I plan to try to fix the door.", "I plan to fix the door."),
            ("I went there to attempt to help.", "I went there to help."),
            ("She might consider joining us.", "She might join us."),
            ("We considered moving house.", "We moved house."),
            ("I did mention it to him.", "I mentioned it to him."),
            ("I do like running.", "I like running."),
            ("We sent a letter.", "We did send a letter."),
        ):
            with self.subTest(before=before), patch.object(meaning_check, "entailment", return_value=(1., 1.)):
                self.assertFalse(supported_pair(before, before, after))
                self.assertIsNone(select(before, after))
        for before, after in (
            ("I did went to work.", "I did go to work."),
            ("I didn't took my keys.", "I didn't take my keys."),
            ("She do like cats.", "She does like cats."),
        ):
            with self.subTest(before=before):
                self.assertEqual(select(before, after), after)

    def test_shorten_purpose_without_dropping_the_attempt(self):
        source = "We left early in order to try to get a seat."
        proposed = "We left early to get a seat."
        with patch.object(meaning_check, "entailment", return_value=(1., 1.)):
            self.assertEqual(select(source, proposed), "We left early to try to get a seat.")
            self.assertIsNone(select(source, "We left late to get a seat."))
            self.assertIsNone(select(source, "We left early to get two seats."))

    def test_weekday_routines_do_not_become_single_events(self):
        with patch.object(meaning_check, "entailment", return_value=(1., 1.)):
            for day in ("Monday morning", "Wednesday afternoon", "Saturday evening", "Friday night"):
                for old, new in ((day + "s", day), (day, day + "s")):
                    with self.subTest(old=old):
                        answer = f"I go there on {old}."
                        self.assertFalse(supported_pair(answer, old, new))
                        self.assertIsNone(select(answer, answer.replace(old, new)))

    def test_single_verb_shortening_needs_the_same_action_and_object(self):
        answer = "A few years ago I made a purchase of a piano for my son."
        phrase = "made a purchase of"
        proposed = answer.replace(phrase, "bought")
        data = (f'COVERAGE: direct\nCORRECTION: Change "{phrase}" to "bought"\n'
                f'ERROR_PAIRS: [["{phrase}","bought"]]\nUPGRADED_ANSWER: {proposed}')
        with patch("backend.feedback_service.call_model", return_value=data), \
                patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            feedback, notes = coach_spoken_answer_detailed("What did you buy?", answer, True, "part2_long")
            self.assertEqual(feedback[2], proposed)
            self.assertFalse(feedback[0] or notes.errors)
            for verb in ("sold", "borrowed", "buy"):
                self.assertFalse(meaning_check.supported_style_edit(answer, phrase, verb))
        with patch.object(meaning_check, "entailment", return_value=(.999, .1)):
            self.assertFalse(meaning_check.supported_style_edit(answer, phrase, "bought"))

    def test_obligations_and_durations_do_not_license_new_errors(self):
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            for source, old, new in (
                ("I went with my friend.", "my friend", "my friends"),
                ("We met two of my friend groups.", "my friend", "my friends"),
                ("I stayed with one of my family.", "one of my family", "one of my families"),
                ("I worked for two night shifts.", "two night", "two nights"),
                ("We let her paid leave expire.", "paid", "pay"),
                ("They let him saw wood.", "saw", "see"),
                ("We had to saw wood.", "saw", "see"),
                ("We had to found a club.", "found", "find"),
                ("I dedicated the time I had to helping him.", "helping", "help"),
            ):
                with self.subTest(source=source):
                    self.assertFalse(supported_pair(source, old, new))
                    self.assertIsNone(select(source, source.replace(old, new)))

    def test_degree_cannot_disappear_or_change_its_target(self):
        base = "It seems wasteful to buy a second computer when I can fix this one."
        with patch.object(meaning_check, "entailment", return_value=(1., 1.)):
            for degree in ("a bit", "a little bit", "slightly", "kind of", "somewhat", "sort of", "fairly"):
                before = base.replace("wasteful", f"{degree} wasteful")
                with self.subTest(degree=degree):
                    self.assertIsNone(select(before, base))
                    self.assertIsNone(select(base, before))
            before = "It seems a bit noisy and cold when we open the windows."
            self.assertIsNone(select(before, "It seems noisy and a bit cold when we open the windows."))
            after = before.replace("a bit", "slightly")
            self.assertEqual(select(before, after), after)
            original = "It seems a bit cold when we visit the coast in winter."
            self.assertIsNone(select(original, "It seems slightly cold when we visit the coast in summer."))
            self.assertIsNone(select("I need a bit of help.", "I need slightly help."))

    def test_focus_retains_the_topic_and_entire_qualification(self):
        a = "What we particularly love about our flat is how quiet it gets after nine."
        b = "We especially love how quiet our flat gets after nine."
        with patch.object(meaning_check, "entailment", return_value=None):
            for suggestion in (b, b.replace("our flat", "it")):
                self.assertEqual(select(a, suggestion), b.replace("especially", "particularly"))
        self.assert_contrasts(a, b, ("our flat", "the park"), ("quiet", "loud"), ("especially ", ""),
                              ("love", "dislike"), ("after", "before"), ("nine", "ten"))

    def test_an_activity_can_stay_explicit_after_removing_a_wordy_frame(self):
        a = "I found the process of taking photos with my phone quite difficult."
        b = "I found taking photos with it quite difficult."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), a.replace("the process of ", ""))
            self.assertIsNone(select("I found the process of making soup in a book, but it was difficult.",
                                     "I found making soup in a book, but it was difficult."))
        self.assert_contrasts(a, b, ("taking", "sending"), ("it", "her tablet"), ("quite ", ""), ("I", "We"))
        with patch.object(meaning_check, "entailment", return_value=(1., 1.)):
            self.assertIsNone(select("I found the process of reading a long book very relaxing.",
                                     "I found washing pots very relaxing."))

    def test_sequential_action_needs_matching_past_verb_and_complement(self):
        a = "They gave us instructions and we proceeded to write the report."
        b = "They gave us instructions and we wrote the report."
        with patch.object(meaning_check, "entailment", return_value=(.998, .999)):
            self.assertEqual(select(a, b), b)
        self.assert_contrasts(a, b, ("wrote", "read"), ("wrote", "write"), ("report", "book"), ("we", "they"))

    def test_different_quotes_must_reproduce_the_same_supported_rewrite(self):
        a = "I prefer to stay indoors inside our house on rainy days."
        b = a.replace("indoors ", "")
        raw = ('COVERAGE: direct\nANSWER_KIND: relevant\nGROUNDED: YES\n'
               'CORRECTION: Change "indoors inside our house" to "inside our house"\n'
               'ERROR_PAIRS: [["indoors inside","inside"]]\nWHY: NONE\nEXPRESSION_TIP: NONE\n'
               'CONTENT_TIP: NONE\nMINIMAL_REWRITE: NONE\nUPGRADED_ANSWER: ')
        for text in (b, b.replace("rainy", "sunny"), b.replace("our", "their")):
            with patch("backend.feedback_service.call_model", return_value=raw + text):
                result = coach_part1_answer("Where do you spend rainy days?", a, True)
                self.assertFalse(result.feedback[0] or result.notes.errors)
                self.assertEqual(result.feedback[2], b if text == b else None)

    def test_rebuilds_modifiers_without_copying_a_second_changed_fact(self):
        a = "We spent quite a long period of time talking outside."
        b = "We waited quite a while talking outside."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), "We spent quite a while talking outside.")
            claim = "It's a handy tool to possess."
            self.assertEqual(select(claim, "It's handy."), "It's a handy tool.")
            self.assertEqual(select(claim, "It's a handy tool."), "It's a handy tool.")
        self.assert_contrasts(a, b, ("We", "They"), ("outside", "inside"), ("talking", "running"),
                              ("quite a while", "a while"))
        self.assert_contrasts(claim, "It's a handy tool.", ("tool", "skill"), ("handy", "valuable"))

    def test_parallel_durations_stay_attached_to_the_right_actions(self):
        a = "I spent a short period of time practising my part but a far longer amount of time recording it."
        b = "I spent a short time practising my part but far longer recording it."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), b)
            explicit = b.replace("far longer", "a far longer time")
            self.assertEqual(select(a, explicit), explicit)
        self.assert_contrasts(a, b, ("far longer", "longer"), ("far longer", "far less"),
                              ("short", "long"), ("my part", "her part"), ("recording", "sharing"),
                              ("practising", "recording"), ("spent", "spend"))

    def test_idiomatic_duration_still_has_to_keep_its_degree_and_activity(self):
        a = "We spent quite a long period of time sorting the photos after lunch."
        b = "We spent quite a while sorting the photos after lunch."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), b)
            self.assertEqual(select(a, b.replace("while", "long time")), b.replace("while", "long time"))
        self.assert_contrasts(a, b, ("quite a while", "a while"), ("quite a while", "a little while"),
                              ("sorting", "printing"), ("after", "before"), ("We", "They"))
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertIsNone(select(a.replace("long", "short"), b))

    def test_same_activity_can_refer_back_without_losing_the_frequency(self):
        a = "It's helpful for checking the weather, and checking the weather is something I do quite often."
        b = "It's helpful for checking the weather, and I check it quite often."
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertEqual(select(a, b), b)
            self.assertEqual(select(a, b.replace("check it", "do that")), b.replace("check it", "do that"))
            linked = b.replace("and I check it", "which I do")
            self.assertEqual(select(a, linked), linked)
            self.assert_contrasts(a, linked, ("I do", "we do"), ("quite often", "every day"),
                                  ("which I do", "which I did"), ("weather", "temperature"))
            self.assertIsNone(select(a.replace("checking the weather,", "checking the news,"), b))
        self.assert_contrasts(a, b, ("I check", "we check"), ("check it", "predict it"),
                              ("quite often", "sometimes"), ("weather", "price"))
        with patch.object(meaning_check, "entailment", return_value=(.999, .94)):
            self.assertIsNone(select(a, b))

    def test_linked_travel_edits_keep_people_and_alternative(self):
        a = "We normally travel there on foot with my cousin, but we get the tram when it rains."
        b = "We normally walk there with my cousin, but we take the tram when it rains."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), b)
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertIsNone(select(a, a.replace("get the tram", "take the tram")))
        self.assert_contrasts(a, b, ("my cousin", "my mother"), ("tram", "bus"),
                              ("there", "home"), ("when", "unless"), ("we take", "I take"))

    def test_incidental_quote_cannot_authorise_changed_details(self):
        a = "We go there on foot, but we get the bus when it snows."
        spoken = a.replace("get the bus", "take the bus")
        shorter = spoken.replace("go there on foot", "walk there")
        for proposal in (spoken, shorter.replace("snows", "rains"), shorter.replace("when", "unless")):
            data = ('COVERAGE: direct\nCORRECTION: Change "get the bus" to "take the bus"\n'
                    'ERROR_PAIRS: [["get the bus","take the bus"]]\nUPGRADED_ANSWER: ' + proposal)
            with self.subTest(proposal=proposal), patch.object(meaning_check, "entailment", return_value=(1., 1.)), \
                    patch("backend.feedback_service.call_model", return_value=data):
                result, notes = coach_spoken_answer_detailed("How do you get there?", a, True, "part3")
                self.assertFalse(result[0] or notes.errors)
                self.assertIsNone(result[2])

    def test_pronoun_needs_an_intact_repeated_object(self):
        a = "I enjoy a chat on the stairs, but I'm not always in the mood for a chat on the stairs."
        b = "I enjoy a chat on the stairs, but I'm not always in the mood for one."
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertEqual(select(a, b), b)
            self.assertIsNone(select(a.replace("chat on the stairs.", "chat in the hall."), b))
        with patch.object(meaning_check, "entailment", return_value=(.999, .96)):
            self.assertIsNone(select(a, b))
        self.assert_contrasts(a, b, ("one.", "two."), ("not always", "always"), ("one.", "one every day."))

    def test_conditional_does_not_swap_part_and_purchase(self):
        prefix = "I read the first chapter of the novel, and if I like "
        a = prefix + "the first chapter of the novel, I buy it."
        b = prefix + "it, I buy the novel."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, prefix + "it, I buy it."), b)
            episode = "I watch the first episode of the series, and if I like "
            self.assertIsNone(select(episode + "the first episode of the series, I rent it.",
                                     episode + "it, I rent it."))
        self.assert_contrasts(a, b, ("first", "last"), ("buy", "sell"), ("if", "even if"),
                              ("buy the novel", "buy the chapter"))

    def test_adjacent_context_cannot_create_ownership(self):
        earlier = "She had a map with her. "
        a = "I offered to check the map that she had with her."
        b = "I offered to check her map."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(earlier + a, earlier + b), earlier + "I offered to check the map.")
            original = "She had a map with her but the key was missing. "
            proposal = "She had a map with her, but the key was missing. "
            self.assertEqual(select(original + a, proposal + b), proposal + "I offered to check the map.")
            self.assertIsNone(select(a, b))
            for different in ("He had a map with him. ", "She had a bag with her. "):
                self.assertIsNone(select(different + a, different + b))
        self.assert_contrasts(earlier + a, earlier + b, ("offered", "agreed"), ("her map", "his map"))

    def test_a_rejected_context_is_not_the_reference_for_the_next_sentence(self):
        a = "He had a map with him. I offered to open the map that he had with him."
        b = "He had three maps with him. I offered to open his map."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), "He had a map with him. I offered to open the map.")
            self.assertIsNone(select(a.replace("a map", "a letter"), b.replace("three maps", "a map")))

    def test_merged_priority_keeps_the_message_and_person(self):
        a = "The first person I showed the drawing to was my niece. I showed my niece before I showed anyone else."
        b = "I showed my niece the drawing first."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), b)
            self.assertEqual(select(a, "The first person I showed was my niece."), b)
            self.assertEqual(select(a, "I showed my niece first."), b)
            self.assertIsNone(select(a.replace("niece before", "neighbour before"), b))
            self.assertIsNone(select(a.replace("else.", "else on Friday."), b))
        self.assert_contrasts(a, b, ("first", "last"), ("niece", "mother"), ("drawing", "book"))

    def test_reason_option_and_time_have_to_match_the_rest(self):
        cases = (
            ("The reason why I stopped cycling was that the bridge closed.",
             "I stopped cycling because the bridge closed.", ("because", "although"), ("closed", "opened")),
            ("One thing we might do is to open earlier on Sundays.",
             "We might open earlier on Sundays.", ("might", "will"), ("Sundays", "Saturdays")),
            ("At the present moment in time I work only on weekdays.",
             "Now, I work only on weekdays.", ("only ", ""), ("weekdays", "weekends")),
        )
        for a, b, *changes in cases:
            with patch.object(meaning_check, "entailment", return_value=None):
                self.assertEqual(select(a, b), b)
            self.assert_contrasts(a, b, *changes)
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select("One of the things they could possibly do would be to open early.",
                                    "They could open early."), "They could possibly open early.")
            self.assertIsNone(select("The reason I work here was that I liked the pay.",
                                     "I work here because I liked the pay."))

    def test_degree_does_not_erase_willingness_or_count(self):
        a = "I don't think it was good to the point where I'd be happy to try it a second time."
        b = "I don't think it was good enough for me to try it again."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), "I don't think it was so good that I'd be happy to try it a second time.")
        self.assert_contrasts(a, b, ("don't ", ""), ("again", "three times"), ("try", "buy"))

    def test_comparison_preserves_property_and_expectation(self):
        a = "The smell of the soup wasn't nearly as strong as the smell I was expecting it to have."
        b = "The smell of the soup wasn't nearly as strong as I expected."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), b.replace("I expected", "I was expecting"))
        self.assert_contrasts(a, b, ("nearly ", ""), ("strong", "sweet"), ("I expected", "we expected"))
        a = "The taste of the first dish wasn't as salty as the taste I was expecting it to have."
        b = "The first dish wasn't as salty as I expected."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), b.replace("expected", "was expecting"))
        self.assert_contrasts(a, b, ("first", "second"), ("salty", "sweet"), ("dish", "drink"))
        a = "The flavour of the soup wasn't nearly as sweet as the flavour I was expecting it to have."
        b = "The soup wasn't nearly as sweet as I was expecting."
        self.assert_contrasts(a, b, ("soup", "coffee"), ("sweet", "sour"))

    def test_count_vs_quantity_and_conditional_vs_fact(self):
        cases = (
            ("I'm not sure there would be much of a difference in the number of students coming to school.",
             "I'm not sure it would make much difference to how many students come to school.",
             ("how many", "how few"), ("would", "will"), ("come", "go"), ("not ", "")),
            ("I think one thing that would be helpful for parents would be having more buses.",
             "I think one thing that would help parents is having more buses.",
             ("would", "will"), ("parents", "children"), ("more", "fewer")),
            ("I'll meet him in the building where I live.", "I'll meet him in my building.",
             ("my", "your"), ("meet him", "meet them")),
        )
        for a, b, *changes in cases:
            with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
                self.assertEqual(select(a, b), b)
            with patch.object(meaning_check, "entailment", return_value=(.96, .999)):
                self.assertIsNone(select(a, b))
            self.assert_contrasts(a, b, *changes)

    def test_shorter_opinion_keeps_object_and_degree_of_certainty(self):
        a = "In my opinion, I think they might help people on late shifts."
        b = "In my opinion, they might help people on late shifts."
        explicit = b.replace("they", "extra buses")
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertEqual(select(a, b), b)
            self.assertEqual(select(a, explicit, question="Would extra buses help?"), b)
            self.assertEqual(select(a, explicit.replace("In my opinion,", "I think"), question="Would extra buses help?"),
                             b.replace("In my opinion,", "I think"))
            self.assertIsNone(select(a, explicit, question="Would weekend trains help?"))
        self.assert_contrasts(a, b, ("might", "will"), ("people", "children"), ("In my opinion, ", ""))
        a = "I would be in favour of sending the first letter to my sister."
        b = "I would support sending the first letter to my sister."
        self.assert_contrasts(a, b, ("support", "oppose"), ("first", "last"), ("sister", "mother"))

    def test_endorsing_an_action_is_not_performing_it(self):
        a = "I wouldn't be in favour of a ban on cycling throughout the park."
        b = "I wouldn't support a ban on cycling throughout the park."
        with patch.object(meaning_check, "entailment", return_value=(.9999, .9999)):
            self.assertEqual(select(a, b), b)
            self.assertIsNone(select(a, "I wouldn't ban cycling in the park."))
            self.assertIsNone(select(a, b.replace("support", "oppose")))
            self.assertIsNone(select(a, b.replace("wouldn't", "would")))

    def test_duplicated_style_edit_is_not_a_grammar_error(self):
        a = "The reason we moved was because our rent doubled."
        b = "We moved because our rent doubled."
        data = ('COVERAGE: direct\nANSWER_KIND: relevant\nGROUNDED: YES\n'
                'CORRECTION: Change "The reason we moved was because" to "We moved because"\n'
                'ERROR_PAIRS: [["The reason we moved was because","We moved because"]]\n'
                'EXPRESSION_TIP: NONE\nCONTENT_TIP: NONE\nWHY: NONE\n'
                f'UPGRADED_ANSWER: {b}\nMINIMAL_REWRITE: NONE')
        for phase in ("part1", "part2_long", "part2_followup", "part3"):
            with self.subTest(phase=phase), patch("backend.feedback_service.call_model", return_value=data), \
                    patch.object(meaning_check, "entailment", return_value=None):
                if phase == "part1":
                    r = coach_part1_answer("Why did you move?", a, True)
                    feedback, notes = r.feedback, r.notes
                else:
                    feedback, notes = coach_spoken_answer_detailed("Why did you move?", a, True, phase)
                self.assertFalse(notes.errors)
                self.assertIsNone(feedback[0])
                self.assertEqual(feedback[2], b)

    def test_explicit_past_is_part_of_the_claim(self):
        self.assertTrue(supported_pair("Last Tuesday I wake up before five.", "I wake up", "I woke up"))
        for text in ("I wake up before five every day.", "I went away last Tuesday. I wake up before five."):
            self.assertFalse(supported_pair(text, "I wake up", "I woke up"))
        self.assertFalse(supported_pair("Last Tuesday I woke up before five.", "I woke up", "I wake up"))

    def test_counted_irregular_noun_preserves_count_and_compounds(self):
        self.assertTrue(supported_pair("I saw three calf in a field.", "three calf", "three calves"))
        self.assertFalse(supported_pair("I saw three calf in a field.", "three calf", "two calves"))
        self.assertFalse(supported_pair("Both calf muscles hurt.", "calf", "calves"))
        self.assertFalse(supported_pair("I saw one calf in a field.", "one calf", "one calves"))

    def test_optional_phrasing_checks_phrase_and_context_without_marking_a_fault(self):
        old, new = "a strong feeling of calmness", "a strong sense of calm"
        original = "The walk gives me " + old + "."
        spoken = original.replace(old, new)
        data = (f'COVERAGE: direct\nCORRECTION: Change "{old}" to "{new}"\n'
                f'ERROR_PAIRS: [["{old}","{new}"]]\nUPGRADED_ANSWER: {spoken}\nMINIMAL_REWRITE: NONE')
        with patch("backend.feedback_service.call_model", return_value=data), \
                patch.object(meaning_check, "entailment", return_value=(.995, .995)):
            feedback, notes = coach_spoken_answer_detailed("How do you feel?", original, True, "part2_long")
            self.assertEqual(feedback[2], spoken)
            self.assertFalse(feedback[0] or notes.errors)
            self.assertEqual(select(original, spoken.replace("strong ", "")), spoken)
            self.assertIsNone(select(original, spoken.replace("strong", "faint")))
            self.assertIsNone(select(original, spoken.replace("strong sense of calm", "sense of fear")))
            for replacement in ("a strong sense of fear", "a slight sense of calm", "no sense of calm"):
                self.assertFalse(meaning_check.supported_style_edit(original, old, replacement))
        for weak in (old, original):
            with patch.object(meaning_check, "entailment", side_effect=lambda left, _: (
                    .996, .94 if left == weak else .996)):
                self.assertFalse(meaning_check.supported_style_edit(original, old, new))

    def test_repeated_time_and_habit_keep_the_actor_and_actions(self):
        a = "I used to bake bread, and I also used to sell cakes."
        b = "I baked bread and sold cakes."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), "I used to bake bread and sell cakes.")
            self.assertIsNone(select(a.replace("I also", "we also"), b))
            self.assertEqual(select("I made tea, and then, after that, I called my dad.",
                                    "I made tea, and then called my dad."),
                             "I made tea, and then I called my dad.")
        self.assert_contrasts(a, b, ("sold", "bought"), ("bread", "cakes"), ("I ", "We "))

    def test_an_event_can_be_referenced_without_erasing_both_mentions(self):
        a = "She was so anxious before the speech that she nearly decided not to deliver the speech."
        b = "She was so anxious beforehand that she nearly decided not to go ahead with it."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), a.replace("deliver the speech", "deliver it"))
            self.assertIsNone(select(a.replace("deliver the speech", "deliver the talk"), b))
        self.assert_contrasts(a, b, ("nearly ", ""), ("not ", ""), ("she nearly", "we nearly"))

    def test_redundant_modifier_is_optional_in_every_part(self):
        for a, b, old, new in (
            ("I spent quite a long amount of time at the market.", "I spent quite a long time at the market.",
             "a long amount of time", "a long time"),
            ("We had a brief, short meeting yesterday.", "We had a short meeting yesterday.",
             "a brief, short meeting", "a short meeting"),
            ("This was a simple and straightforward task.", "This was a straightforward task.",
             "a simple and straightforward task", "a straightforward task"),
            ("I enjoy travelling alone by myself.", "I enjoy travelling by myself.",
             "travelling alone by myself", "travelling by myself"),
            ("We made a collection of donations after the race.", "We collected donations after the race.",
             "made a collection of donations", "collected donations"),
            ("They go there on foot, but they get the train when it rains.",
             "They walk there, but they take the train when it rains.", "get the train", "take the train"),
        ):
            data = ('COVERAGE: direct\nANSWER_KIND: relevant\nGROUNDED: YES\n'
                    f'CORRECTION: Change "{old}" to "{new}"\nERROR_PAIRS: [["{old}","{new}"]]\n'
                    'WHY: NONE\nEXPRESSION_TIP: NONE\nCONTENT_TIP: NONE\nMINIMAL_REWRITE: NONE\n'
                    f'UPGRADED_ANSWER: {b}')
            for phase in ("part1", "part2_long", "part2_followup", "part3"):
                with self.subTest(a=a, phase=phase), patch.object(meaning_check, "entailment", return_value=None), \
                        patch("backend.feedback_service.call_model", return_value=data) as request:
                    if phase == "part1":
                        result = coach_part1_answer("What do you do?", a, True)
                        feedback, notes = result.feedback, result.notes
                    else:
                        feedback, notes = coach_spoken_answer_detailed("What do you do?", a, True, phase)
                    self.assertEqual(feedback[2], b)
                    self.assertFalse(feedback[0] or notes.errors)
                    self.assertEqual(request.call_count, 1)

    def test_two_small_changes_may_remove_a_detail_or_change_an_action(self):
        cases = (
            ("I miss our short, brief walks and late dinners.", "I miss our brief talks and late dinners."),
            ("A quick, prompt reply helps our team.", "A quick reply hurts our team."),
            ("We spent a long period of time washing cars.", "We spent a long time renting cars."),
            ("I made a collection of money by selling cakes.", "I collected clothes by selling cakes."),
            ("We had a short, brief call on Sunday.", "We had a brief talk on Sunday."),
            ("We made a collection of money for a food bank.", "We saved money for a food bank."),
            ("He sat on his suitcase for an hour.", "He sat on his seat for an hour."),
            ("It seemed a simple and straightforward task.", "It seemed a straightforward job."),
        )
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            for original, changed in cases:
                with self.subTest(original=original):
                    self.assertIsNone(select(original, changed))

    def test_report_keeps_the_recipient_and_the_whole_claim(self):
        a = "He was giving us the information that the train would be late."
        b = "He was telling us that the train would be late."
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertEqual(select(a, b), b)
            self.assertIsNone(select("She gave us the information that we needed.", "She told us that we needed."))
        with patch.object(meaning_check, "entailment", return_value=(.999, .98)):
            self.assertIsNone(select(a, b))
        self.assert_contrasts(a, b, ("train", "bus"), ("us", "me"), ("late", "early"), ("would", "will"))

    def test_choice_and_opportunity_are_not_the_action(self):
        with patch.object(meaning_check, "entailment", return_value=(.9999, .9999)):
            for marker in ("choose to", "decide to", "need to", "plan to", "have the chance to", "have the choice to"):
                with self.subTest(marker=marker):
                    a = f"Some local residents {marker} avoid busy roads after work."
                    b = "Some local residents avoid busy roads after work."
                    self.assertIsNone(select(a, b))
                    self.assertIsNone(select(b, a))

    def test_transcript_restart_cannot_change_the_number_or_the_following_action(self):
        a = "I rang twice, twice because the line was busy."
        b = "I rang twice because the line was busy."
        def speech(old, new):
            return select_natural(old, new, None, "audio", allow_original_sentences=True)[0]
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertEqual(speech(a, b), b)
            self.assertIsNone(select(a, b))
            self.assertIsNone(speech(a, b.replace("twice", "once")))
            self.assertIsNone(speech(a, b.replace("busy", "dead")))
            self.assertIsNone(speech("I rang twice, twice as often as him.", "I rang twice as often as him."))

    def test_keep_the_order_and_direction_of_a_story(self):
        with patch.object(meaning_check, "entailment", return_value=None):
            for phrase in ("Then the door opened.", "The door opened."):
                self.assertEqual(select("What happened next was that the door opened.", phrase),
                                 "Then the door opened.")
            self.assertEqual(select("The reason we stopped was that the light turned red.",
                                    "The light turned red, so we stopped."), "We stopped because the light turned red.")
        self.assert_contrasts("The reason we stopped was that the light turned red.",
                              "The light turned red, so we stopped.", ("red", "green"), ("so", "because"))

    def test_only_the_same_beneficiary_and_degree_can_move(self):
        cases = (
            ("It is necessary for students to sign in.", "Students need to sign in.",
             (("Students", "Visitors"), ("need", "want"), ("sign in", "sign out"))),
            ("One thing that would be helpful for nurses would be having a room where they could rest.",
             "One helpful thing for nurses would be a room where they could rest.",
             (("nurses", "visitors"), ("would", "will"), ("could", "must"))),
            ("I think one thing that would be helpful for tourists would be having a place where they could sit.",
             "I think a place where tourists could sit would be helpful.",
             (("tourists", "locals"), ("could", "must"), ("sit", "eat"))),
            ("One thing that could be helpful for parents could be having a place to meet.",
             "Parents could benefit from having a place to meet.",
             (("Parents", "Teachers"), ("could", "will"), ("meet", "rest"))),
            ("It made me feel a lot less like a person who didn't belong there.",
             "It made me feel much less like an outsider.",
             (("much ", ""), ("less", "more"), ("me", "him"), ("outsider", "failure"))),
        )
        for a, b, changes in cases:
            self.assert_contrasts(a, b, *changes)
            for score in ((.999, .999), (.999, .96), (.95, .999), None):
                with self.subTest(a=a, score=score), patch.object(meaning_check, "entailment", return_value=score):
                    self.assertEqual(select(a, b), b if score and min(score) > .985 else None)

    def test_activity_reference_needs_one_matching_action_in_retained_context(self):
        first = "I usually go out for a walk after work. "
        second = "Going out for a walk helps me unwind."
        with patch.object(meaning_check, "entailment", return_value=None):
            for previous in (first, "I don't go out for a walk. ", "I swim and go out for a walk. "):
                candidate = previous + "It helps me unwind."
                got = select(previous + second, candidate)
                self.assertEqual(got, first + "Doing that helps me unwind." if previous == first else None)
            self.assertIsNone(select(first + second, first + "It helps us unwind."))

    def test_optional_edit_cannot_complete_a_partial_answer(self):
        a = "I arrive at home late most nights."
        b = "I get home late most nights."
        raw = ('COVERAGE: partial\nANSWER_KIND: relevant\nGROUNDED: YES\n'
               'CORRECTION: Change "arrive at home" to "get home"\n'
               'ERROR_PAIRS: [["arrive at home","get home"]]\n'
               'WHY: NONE\nEXPRESSION_TIP: NONE\n'
               'CONTENT_TIP: Say whether you enjoy cooking.\nMINIMAL_REWRITE: NONE\n'
               'UPGRADED_ANSWER: ')
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            for text in (b, b + " I love cooking.", b.replace("most", "all")):
                with patch("backend.feedback_service.call_model", return_value=raw + text):
                    result = coach_part1_answer("Do you enjoy cooking?", a, True)
                    self.assertEqual(result.notes.coverage, "partial")
                    self.assertIsNotNone(result.notes.content_tip)
                    self.assertFalse(result.feedback[0] or result.notes.errors)
                    self.assertEqual(result.feedback[2], b if text == b else None)

    def test_light_verbs_do_not_change_the_activity_or_its_frequency(self):
        for a, b, changes in (
            ("We don't make much use of them now.", "We don't use them much now.",
             (("them", "it"), ("much", "at all"), ("now", "anymore"))),
            ("I used to go for a jog after class.", "I used to jog after class.",
             (("after", "before"), ("jog", "swim"), ("used to", "usually"))),
        ):
            with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
                self.assertEqual(select(a, b), b)
            self.assert_contrasts(a, b, *changes)

    def test_keep_viewpoint_and_strength_when_the_proposal_is_too_short(self):
        with patch.object(meaning_check, "entailment", return_value=None):
            a = "I found the new rules to be quite confusing, especially at first."
            b = "The new rules were confusing."
            self.assertEqual(select(a, b), "I found the new rules quite confusing, especially at first.")
            self.assertIsNone(select(a, "The new rules were simple."))
            a = "I did a very big effort to help."
            self.assertEqual(select(a, "I made a big effort to help."), "I made a very big effort to help.")
            self.assertIsNone(select(a, "I made a big effort to leave."))
            self.assertIsNone(select("It was a very big effort.", "It was a big effort."))

    def test_valid_compression_cannot_hide_another_changed_claim(self):
        cases = (
            ("The reason we changed gyms was that they didn't open until noon.",
             "We changed gyms because they didn't close until noon."),
            ("We took a bus every Tuesday, but I think we should give consideration to cycling.",
             "We took a train every Tuesday, but I think we should consider cycling."),
            ("I like a walk in the park, but I'm not always in the mood for a walk in the park.",
             "I like a walk in the park, but I don't always feel like walking."),
            ("I want to be able to swim with my children.", "I want to swim with my children."),
            ("I really liked the view and I liked the food too.", "I really liked the view and the food too."),
            ("I don't think it should be treated as merely a matter of money.",
             "I don't think it should be treated as more than money."),
        )
        with patch.object(meaning_check, "entailment", return_value=(.9999, .9999)):
            for a, b in cases:
                with self.subTest(original=a):
                    self.assertNotEqual(select(a, b), b)

    def test_there_needs_the_same_single_location(self):
        a = "I work in the library and I sometimes have lunch in the library."
        b = "I work in the library and I sometimes have lunch there."
        with patch.object(meaning_check, "entailment", return_value=(.9999, .9999)):
            self.assertEqual(select(a, b), b)
        self.assert_contrasts(a, b, ("in the library", "in the park"), (" there.", "."),
                              ("sometimes", "always"))
        intro = "I quite enjoy a chat on the stairs, but that doesn't mean "
        a = intro + "I'm always in the mood for a chat on the stairs."
        b = intro + "I always feel like chatting there."
        with patch.object(meaning_check, "entailment", return_value=(.995, .995)):
            self.assertEqual(select(a, b), b)
        self.assert_contrasts(a, b, ("on the stairs", "in the hall"), (" there.", "."))

    def test_timing_and_frequency_are_not_ordinals_or_new_repetition(self):
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            a = "In the beginning, I took the bus."
            b = "At first, I took the bus."
            self.assertEqual(select(a, b), b)
            self.assertIsNone(select(a, "At first light, I took the bus."))
            a = "I try to go on a regular basis regularly."
            self.assertEqual(select(a, "I try to go regularly."), "I try to go regularly.")


class MeaningCheckTests(MeaningAssertions):
    def test_repeated_framing_can_shrink_but_not_the_claim(self):
        for a, b, changed in (
            ("In my opinion, I think it might help.", "I think it might help.", "It will help."),
            ("Yeah, I still have it in my possession, but I rarely use it.",
             "Yeah, I still have it, but I rarely use it.", "Yeah, I still have it, but I often use it."),
            ("The time when I usually read is when I'm travelling to work.",
             "I usually read while travelling to work.", "I always read while travelling to work."),
        ):
            with self.subTest(original=a), patch.object(meaning_check, "entailment", return_value=(.999, .999)):
                self.assertEqual(select(a, b), b)
                self.assertIsNone(select(a, changed))
            with patch.object(meaning_check, "entailment", return_value=(.999, .97)):
                self.assertIsNone(select(a, b))

    def test_partial_simplifications_must_still_sound_natural(self):
        self.assertEqual(register_suggestion("At the present moment in time I work there.",
                                             "Right now I work there."), "Right now I work there.")
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertEqual(select("We arrived by means of an old taxi.", "We arrived by an old taxi."),
                             "We arrived in an old taxi.")
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertIsNone(select("I read the first page of the book, and if I like the first page, I buy it.",
                                     "I read the first page of a book, and if I like it, I buy the book."))

    def test_spoken_frames_require_the_whole_claim_and_strong_two_way_support(self):
        examples = (
            ("We usually chose the train in preference to the bus.",
             "We usually chose the train over the bus.",
             (("usually", "always"), ("train", "tram"), ("the train over the bus", "the bus over the train"))),
            ("I contacted my tutor with a request for permission to leave early.",
             "I contacted my tutor and asked if I could leave early.",
             (("if I", "if he"), ("asked if I could", "was told I could"), ("leave", "arrive"), ("could", "had to"))),
            ("The thing that made us want to visit the town was that our friends lived there.",
             "We wanted to visit the town because our friends lived there.",
             (("wanted to visit", "visited"), ("We", "I"), ("friends", "parents"), ("lived", "live"))),
        )
        for original, spoken, changes in examples:
            with self.subTest(original=original):
                with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
                    self.assertEqual(select(original, spoken), spoken)
                    for old, new in changes:
                        self.assertIsNone(select(original, spoken.replace(old, new)))
                for score in (None, (.99, .98), (.98, .99)):
                    with patch.object(meaning_check, "entailment", return_value=score):
                        self.assertIsNone(select(original, spoken))
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertIsNone(select("We usually spend twelve pounds.", "We usually spend over twelve pounds."))

    def test_requires_both_directions_and_keeps_optional_changes_out_of_fixes(self):
        for scores, expected in (((.99, .995), SPOKEN), ((.99, .24), None), ((.41, .99), None), (None, None)):
            with self.subTest(scores=scores), patch.object(meaning_check, "entailment", return_value=scores) as model:
                self.assertEqual(select(SOURCE, SPOKEN), expected)
                model.assert_called_once_with(SOURCE, SPOKEN)
        self.assertFalse(supported_pair(SOURCE, SOURCE, SPOKEN))

    def test_spoken_activity_needs_both_directions_and_unchanged_arguments(self):
        cases = (
            ("We enjoyed the music very much.", "We really enjoyed the music.",
             (("enjoyed", "disliked"), ("music", "food"), ("really ", "hardly "))),
            ("My case holds all the things I packed.", "My case holds everything I packed.",
             (("everything", "something"), ("I packed", "I bought"), ("My case", "Your case"))),
            ("We are in the habit of calling our uncle each Friday.", "We usually call our uncle every Friday.",
             (("usually", "always"), ("Friday", "Saturday"), ("every", "every other"), ("uncle", "aunt"))),
            ("It's a useful skill to possess.", "It's a useful skill to have.",
             (("useful", "essential"), ("skill", "tool"), ("have", "learn"))),
            ("We were required to leave at six.", "We had to leave at six.",
             (("We", "You"), ("had to", "could"), ("leave", "arrive"), ("six", "seven"))),
            ("They are in the habit of cycling to work.", "They usually cycle to work.",
             (("usually", "always"), ("cycle", "walk"), ("work", "town"))),
            ("I was doing tennis with my cousin last week.", "I was playing tennis with my cousin last week.",
             (("tennis", "squash"), ("was playing", "played"), ("cousin", "friend"), ("last", "this"))),
            ("We did a group photo after lunch.", "We took a group photo after lunch.",
             (("took", "sent"), ("group", "family"), ("after", "before"), ("lunch", "dinner"))),
            ("I consumed some bread at home.", "I ate some bread at home.",
             (("bread", "rice"), ("home", "school"), ("ate", "bought"))),
            ("There is a sitting spot for reading novels at the library.",
             "There is a spot to sit and read novels at the library.",
             (("novels", "magazines"), ("read", "borrow"), ("library", "museum"))),
            ("I perform its cleaning after the game.", "I clean it after the game.",
             (("clean", "repair"), ("game", "lesson"), ("after", "before"), ("it", "them"))),
        )
        for original, spoken, mutations in cases:
            with self.subTest(original=original):
                self.assert_contrasts(original, spoken, *mutations)
                for scores in (None, (.99, .98), (.98, .99), (.99, .99)):
                    with patch.object(meaning_check, "entailment", return_value=scores):
                        self.assertEqual(select(original, spoken), spoken if scores == (.99, .99) else None)

    def test_short_style_quote_does_not_license_any_other_verb_or_object(self):
        original = "I was doing tennis with my cousin last week."
        spoken = original.replace("doing", "playing")
        data = ('COVERAGE: direct\nCORRECTION: Change "doing tennis" to "playing tennis"\n'
                'ERROR_PAIRS: [["doing tennis","playing tennis"]]\nUPGRADED_ANSWER: ' + spoken)
        with patch("backend.feedback_service.call_model", return_value=data), \
                patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            feedback, notes = coach_spoken_answer_detailed("What did you do?", original, True, "part2_long")
            self.assertEqual(feedback[2], spoken)
            self.assertFalse(feedback[0] or notes.errors)
            for change in ("watching tennis", "playing squash", "playing tennis outside"):
                self.assertFalse(meaning_check.supported_style_edit(original, "doing tennis", change))
            self.assertFalse(meaning_check.supported_style_edit("I made dinner.", "made dinner", "had dinner"))

    def test_explicit_frequency_survives_shortening(self):
        source = "We make a practice of walking to school twice a week."
        spoken = "We walk to school twice a week."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(source, spoken), spoken)
            self.assertIsNone(select(source, spoken.replace("twice", "once")))
            self.assertIsNone(select(source, spoken.replace(" twice a week", "")))
            self.assertIsNone(select("We make a habit of reading before we exercise twice a week.",
                                     "We read before we exercise twice a week."))
            self.assertEqual(select("The hall became very noisy and noisy.", "The hall became very noisy."),
                             "The hall became very noisy.")
            self.assertIsNone(select("The walls were very dark and dark blue.", "The walls were very dark."))

    def test_motion_has_a_direction_not_just_a_shared_landmark(self):
        a = "We proceeded in the direction of the bridge after lunch."
        b = "We headed toward the bridge after lunch."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select(a, b), b)
            self.assertEqual(select(a, b.replace("toward", "towards")), b.replace("toward", "towards"))
        self.assert_contrasts(a, b, ("bridge", "river"), ("after", "before"), ("headed toward", "followed"),
                              ("headed toward", "reached"), ("headed", "drove"), ("toward", "away from"))
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertIsNone(select("We walked along the road.", "We walked across the road."))
            self.assertIsNone(select("I kept running and running until dusk.", "I kept running until dusk."))
            self.assertFalse(meaning_check.changes_motion_or_emphasis(
                "There was a ban throughout the town.", "There was a ban across the town."))

    def test_relative_location_needs_the_same_landmark_and_surroundings(self):
        a = "I put my coat on a seat near the front of the hall."
        b = "I put my coat on one of the seats towards the front of the hall."
        with patch.object(meaning_check, "entailment", return_value=(.994, .998)):
            self.assertEqual(select(a, b), b)
            self.assertIsNone(select("We walked in a group toward the back of the room.",
                                     "We walked in a group near the back of the room."))
        self.assert_contrasts(a, b, ("front", "back"), ("coat", "bag"), ("hall", "bus"), (" on ", " under "))
        with patch.object(meaning_check, "entailment", return_value=(.994, .84)):
            self.assertIsNone(select(a, b))

    def test_restart_keeps_the_more_specific_time_in_a_transcript(self):
        a = "Every Tuesday, every Tuesday evening, we met at the park."
        b = "Every Tuesday evening, we met at the park."
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select_natural(a, b, None, "audio", allow_original_sentences=True)[0], b)
            self.assertIsNone(select(a, b))
        for changed in ("Every Tuesday, we met at the park.", b.replace("evening", "morning"),
                        b.replace("park", "station"), b.replace("Tuesday", "Friday")):
            with self.subTest(changed=changed), patch.object(meaning_check, "entailment", return_value=(.999, .999)):
                self.assertIsNone(select_natural(a, changed, None, "audio", allow_original_sentences=True)[0])

    def test_redundant_phrases_require_the_same_surrounding_claim(self):
        items = [
            ("In my own personal view, trains should run later.", "I think trains should run later.",
             (("should", "will"), ("trains", "buses"), ("I think", "We think"))),
            ("We went home on foot after lunch.", "We walked home after lunch.",
             (("walked", "drove"), ("home", "there"), ("after", "before"))),
            ("I repeat the same question again when I get nervous.",
             "I repeat the same question when I get nervous.",
             (("question", "story"), ("when", "unless"), ("nervous", "excited"))),
            ("The expenditure of time and energy required to cook is small.",
             "The time and energy needed to cook is small.", (("energy", "money"), ("small", "large"))),
        ]
        for answer, suggested, mutations in items:
            with self.subTest(answer=answer), patch.object(meaning_check, "entailment", return_value=None):
                self.assertEqual(select(answer, suggested), suggested)
                self.assert_contrasts(answer, suggested, *mutations)

    def test_optional_travel_phrase_and_real_repairs_are_kept_separate(self):
        for old, new, mandatory in (("go there by walking", "walk there", False),
                                    ("do a reservation", "make a reservation", True),
                                    ("feel a little more better", "feel a little better", True)):
            answer = f"I {old} when I have time."
            rewrite = answer.replace(old, new)
            raw = (f'COVERAGE: direct\nCORRECTION: Change "{old}" to "{new}"\n'
                   f'ERROR_PAIRS: [["{old}","{new}"]]\nUPGRADED_ANSWER: {rewrite}\nMINIMAL_REWRITE: NONE')
            with self.subTest(old=old), patch("backend.feedback_service.call_model", return_value=raw) as api:
                feedback, notes = coach_spoken_answer_detailed("What do you do?", answer, True, phase="part3")
                self.assertEqual(feedback[2], rewrite)
                self.assertEqual(bool(feedback[0]), mandatory)
                self.assertEqual(bool(notes.errors), mandatory)
                api.assert_called_once()
        self.assertFalse(supported_pair("We did a reservation check.", "did", "made"))
        self.assertFalse(supported_pair("We made a reservation.", "made", "did"))

    def test_fallback_does_not_double_a_connector_or_infer_a_past_event(self):
        source = "I like hiking because, due to the fact that I feel relaxed, I sleep well."
        wrong = source.replace("due to the fact that", "because")
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertNotEqual(select(source, wrong), wrong)
            self.assertNotEqual(select(source, "I like hiking because I feel relaxed, so I sleep well."), wrong)
            line = "That was fortunate in the event that my train was late."
            self.assertIsNone(select(line, "That was lucky because my train was late."))

    def test_explicit_condition_can_move_but_not_reverse(self):
        with patch.object(meaning_check, "entailment", return_value=None):
            self.assertEqual(select("If it rains, I take the tram.", "I take the tram if it rains."),
                             "I take the tram if it rains.")
            self.assertEqual(select("I usually cook on two evenings per week.", "I usually cook two evenings a week."),
                             "I usually cook two evenings a week.")
            self.assertIsNone(select("I usually cook on two evenings per week.", "I usually cook two evenings a month."))

    def test_high_scores_never_override_specific_facts(self):
        pairs = (
            ("I usually see my sister.", "I'm always able to see my sister."),
            ("I visit practically every other day.", "I make a visit every day."),
            ("I run roughly five miles a week.", "I run about five kilometres a week."),
            ("I walk for at least ten minutes.", "I go for a walk for at most ten minutes."),
            ("I have a class at 7 am.", "I've got a class at 7 pm."),
            ("I would be inclined to recommend it.", "I'd recommend it."),
            ("I may go to university.", "I'll go to university."),
            ("I used to walk to school.", "I go to school on foot."),
            ("I go to work by bike every day.", "I cycled to work daily."),
            ("I take food from home on days I work in town.", "I bring food from work on days I work in town."),
            ("I didn't attend because I was sick.", "I went along because I was ill."),
            ("I was tired because I ran.", "I ran because I was tired."),
            ("My brother sent me his old guitar.", "I sent my brother my old guitar."),
            ("I bought the bike for my brother.", "I got the bike from my brother."),
            ("I kept a map in my desk.", "I kept a paper map on my desk."),
            ("I saw Kai in 上海.", "I ran into Kai in 北京."),
            ("I've heard the rooms are quiet.", "From what I've seen, the rooms are quiet."),
            ("I work at night if classes are cancelled.", "I work at night even if classes are cancelled."),
            ("I could visit my mum.", "I could goes to see my mum."),
            ("I pay £20 for lunch.", "Lunch costs me $20."),
            ("I wouldn't mind going there.", "I'd be keen to go there."),
            ("My boss asked if I could swap shifts.", "My boss said I had to swap shifts."),
            ("I can stay as long as I like.", "I can stay if I like."),
            ("I'm very close to my parents.", "I'm very near my parents."),
            ("I am inclined to think so.", "I am tend to think so."),
            ("I knew there are two shops in the village.", "I was aware that there were two shops in the village."),
            ("I often use my tablet for taking notes at work.", "I often take notes on their tablet at work."),
        )
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            for a, b in pairs:
                with self.subTest(a=a, b=b):
                    self.assertIsNone(select(a, b))

    def test_partial_retelling_keeps_the_previous_safe_sentence(self):
        original = SOURCE + " I go to the gym on a daily basis."
        proposal = SPOKEN + " I visit the gym twice a month."
        safe = SOURCE + " I go to the gym every day."
        with patch.object(meaning_check, "entailment", return_value=(.99, .99)):
            self.assertEqual(meaning_check.recover_style(original, proposal, safe),
                             SPOKEN + " I go to the gym every day.")
            self.assertIsNone(meaning_check.recover_style(original, SPOKEN))
            self.assertIsNone(select(SOURCE, SPOKEN + " WHY: " + SPOKEN))

    def test_structural_changes_need_stronger_support(self):
        for a, b in (
            ("To the best of my knowledge, only my sister knew the lyrics.",
             "As far as I know, only my sister knew the lyrics."),
            ("I often use my tablet for taking notes at work.", "I often take notes on my tablet at work."),
            ("For me, twenty minutes is good.", "Twenty minutes is good for me."),
        ):
            with self.subTest(a=a), patch.object(meaning_check, "entailment", return_value=(.96, .999)):
                self.assertIsNone(select(a, b))
            with self.subTest(a=a), patch.object(meaning_check, "entailment", return_value=(.995, .996)):
                self.assertEqual(select(a, b), b)

    def test_speech_act_and_limits_survive_structural_changes(self):
        cases = (
            ("I have no particular objection to working with my brother.",
             "I don't mind working with my brother.",
             (("don't mind", "don't enjoy"), ("don't mind", "love"), ("brother", "sister"))),
            ("I was given permission to leave early.", "I was allowed to leave early.",
             (("allowed", "forced"), ("leave", "arrive"), ("early", "late"), ("I was", "We were"))),
            ("My sister was the one who told me about the sale.", "My sister told me about the sale.",
             (("sister", "brother"), ("told", "asked"), (" me ", " us "))),
            ("Yes, although the advice I received was limited to a single suggestion about my essay.",
             "Yes, but the only advice I got was one suggestion about my essay.",
             (("one", "two"), ("only ", ""), ("my essay", "her essay"))),
        )
        for a, b, changes in cases:
            with self.subTest(source=a), patch.object(meaning_check, "entailment", return_value=(.99, .75)):
                self.assertIsNone(select(a, b))
            with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
                self.assertEqual(select(a, b), b)
                for old, new in changes:
                    with self.subTest(old=old, new=new):
                        self.assertIsNone(select(a, b.replace(old, new)))

    def test_measurements_can_be_subjects_without_reversing_the_trend(self):
        price = "There seems to have been a gradual increase in the price of fresh fruit."
        rise = "The price of fresh fruit seems to have gradually increased."
        length = "By the time of our arrival, there had been a considerable reduction in the length of the line."
        shorter = "By the time we arrived, the line had gotten a lot shorter."
        amount = "I paid such a small amount that I did not need to use my card."
        little = "I paid so little that I did not need to use my card."
        for a, b, changes in (
            (price, rise, (("increased", "decreased"), ("fresh fruit", "bread"),
                           ("seems to have", "has"), ("gradually ", ""))),
            (length, shorter, (("we arrived", "they arrived"), ("we arrived", "we left"),
                               ("shorter", "longer"), ("line", "flight"), ("a lot", "slightly"))),
            (amount, little, (("so little", "so much"), ("my card", "her card"), ("not ", ""))),
        ):
            with self.subTest(original=a), patch.object(meaning_check, "entailment", return_value=(.96, .999)):
                self.assertIsNone(select(a, b))
            with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
                self.assertEqual(select(a, b), b)
                for old, new in changes:
                    with self.subTest(old=old, new=new):
                        self.assertIsNone(select(a, b.replace(old, new)))

    def test_personal_nominalisation_keeps_the_speaker_and_time(self):
        a = "The time I spend sleeping in the afternoon has to be quite short."
        b = "My afternoon naps have to be quite short."
        with patch.object(meaning_check, "entailment", return_value=(.98, .975)):
            self.assertEqual(select(a, b), b)
            self.assertIsNone(select(a, b.replace("My", "Her")))
            self.assertIsNone(select(a, b.replace("afternoon", "morning")))

    def test_do_not_erase_a_clause_moved_across_a_sentence_boundary(self):
        a = "I go to school every day. I read there and I make use of the computers."
        proposal = "I go to school daily. I eat there and I make use of the computers."
        minimal = "I go to school every day; I read there. And I use the computers."
        with patch.object(meaning_check, "entailment", return_value=None):
            kept = select_natural(a, proposal, minimal, "text", allow_original_sentences=True)[0]
            self.assertEqual(kept, minimal)
            self.assertEqual(select("I'm not sure I want to make use of this offer.", "I'm not sure. I want to use this offer."),
                             "I'm not sure I want to use this offer.")

    def test_preserves_hedge_and_does_not_guess_an_unmatched_sentence(self):
        with patch.object(meaning_check, "entailment", return_value=None):
            a = "I would be inclined to recommend it only to adults, owing to the absence of a handrail."
            b = "I'd recommend it only to adults because there's no handrail."
            self.assertEqual(select(a, b), "I'd be inclined to recommend it only to adults because there's no handrail.")
            rest = " My brother has a bike. He rides it every morning."
            a = "If it rains, I always take the tram." + rest
            b = "I always take the tram if it rains."
            self.assertEqual(select(a, b + " My brother drives a new car every afternoon."), b + rest)
            with patch.object(meaning_check, "monotonic", side_effect=[0., 2., 2., 2.]):
                self.assertEqual(meaning_check.recover_style(a, b + " My brother has a car."), a)

    def test_quoted_style_tip_only_confirms_a_local_edit(self):
        a = ("I generally make use of the library on two evenings per week. "
             "My principal reason for doing so is that my flat is rather noisy.")
        raw = ('UPGRADED_ANSWER: ALREADY_NATURAL\nERROR_PAIRS: []\nWHY: NONE\n'
               'EXPRESSION_TIP: You could say “use the library” instead of “make use of the library”.')

        def read(text, direct=True):
            return rewrite_fields(text, True, answer=a, has_issue=False, direct=direct)[0]

        self.assertEqual(read(raw), "I generally use the library on two evenings per week. "
                                    "My main reason is that my flat is rather noisy.")
        self.assertIsNone(read(raw.replace("use the library", "buy more books")))
        self.assertIsNone(read(raw.replace("WHY: NONE", "WHY: Fix article usage.")))
        self.assertIsNone(read(raw.replace("[]", "[bad]")))
        self.assertIsNone(read(raw, direct=False))

    def test_with_repairs_only_an_entire_verified_rewrite_can_be_kept(self):
        a = "She leave work early. " + SOURCE
        b = "She leaves work early. " + SPOKEN
        fix = ("She leave", "She leaves")
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertIsNone(select_natural(a, b, None, "text", fix)[0])
            self.assertEqual(select_natural(a, b, None, "text", fix, verified_repairs=True)[0], b)
            minimal = a.replace(*fix)
            self.assertEqual(select_natural(a, b, minimal, "text", fix, verified_repairs=True)[0], b)
            for unsafe in (b.replace("always", "sometimes"), b.replace("leaves", "leave")):
                self.assertIsNone(select_natural(a, unsafe, None, "text", fix, verified_repairs=True)[0])
                self.assertEqual(select_natural(a, unsafe, minimal, "text", fix, verified_repairs=True)[0], minimal)

    def test_paraphrasing_a_repaired_phrase_keeps_both_inline_marks(self):
        question = "What happened next?"
        a = "I missed my train last Tuesday. The next day I explain the problem and did a suggestion about starting earlier."
        b = "I missed my train last Tuesday. The next day, I explained the problem and suggested starting earlier."
        raw = ('COVERAGE: direct\nCORRECTION: Change "I explain" to "I explained"\n'
               'ERROR_PAIRS: [["I explain","I explained"],["did a suggestion","made a suggestion"]]\n'
               'ANSWER_KIND: relevant\nWHY: NONE\nCONTENT_TIP: NONE\nEXPRESSION_TIP: NONE\n'
               f'UPGRADED_ANSWER: {b}\nMINIMAL_REWRITE: NONE\nGROUNDED: YES')
        for phase in ("part1", "part2_long", "part2_followup", "part3"):
            with self.subTest(phase=phase), patch("backend.feedback_service.call_model", return_value=raw), \
                    patch.object(meaning_check, "entailment", return_value=None):
                if phase == "part1":
                    result = coach_part1_answer(question, a, True)
                    feedback, notes = result.feedback, result.notes
                else:
                    feedback, notes = coach_spoken_answer_detailed(question, a, True, phase=phase)
                view = build_answer_feedback(
                    answer=a, phase=phase, source="text", duration=None, words_per_minute=None,
                    word_count=len(a.split()), practice_mode=True, feedback_available=True,
                    correction=feedback[0], tip=feedback[1], natural_version=feedback[2], notes=notes,
                )
                self.assertEqual(view.natural_version, b)
                self.assertEqual([(e.text, e.replacement) for e in view.edits if e.category == "correction"],
                                 [("explain", "explained"), ("did", "made")])

    def test_sentence_context_resolves_only_a_borderline_pair(self):
        a = SOURCE + " I think they may help some people."
        b = SPOKEN + " I think they may be useful to some people."
        with patch.object(meaning_check, "entailment", side_effect=[(.89, .97), (.99, .98), (.99, .98)]):
            self.assertEqual(meaning_check.recover_style(a, b), b)
        with patch.object(meaning_check, "entailment", return_value=(.99, .99)) as model:
            self.assertNotEqual(meaning_check.recover_style(a, b.replace("may", "will")), b.replace("may", "will"))
            self.assertEqual(model.call_count, 1)

    def test_implicit_noun_must_be_in_the_unchanged_previous_sentence(self):
        previous = "I love the smell of fresh coffee."
        a = "It's a rich smell with a little sweetness in it."
        b = "It's rich and a little sweet."
        with patch.object(meaning_check, "entailment", side_effect=[(.996, .21), (.995, .992)]) as model:
            self.assertEqual(select(previous + " " + a, previous + " " + b), previous + " " + b)
            self.assertEqual(model.call_count, 2)
            model.assert_called_with(a, "The smell is rich and a little sweet.")
        with patch.object(meaning_check, "entailment", return_value=(.998, .31)) as model:
            self.assertLess(meaning_check._support(a, b, previous="I love coffee."), .95)
            self.assertEqual(model.call_count, 1)
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)) as model:
            self.assertEqual(meaning_check._support(a, "It's always rich.", previous=previous), 0.)
            model.assert_not_called()

    def test_references_do_not_treat_reported_speech_as_a_new_person(self):
        self.assertEqual(meaning_check._references("We were told that a letter had arrived."), [])
        self.assertEqual(meaning_check._references("We were told that he had arrived."), ["he"])
        self.assertEqual(meaning_check._references("It was my sister who lent it to them."), ["it", "them"])
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertIsNone(select("My aunt runs the event.", "My aunt organises the event for everyone."))

    def test_elided_set_size_keeps_the_count_and_explicit_actor(self):
        answer = "My friend bought three tickets but I only used one of the three."
        short = "My friend bought three tickets but only used one."
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertEqual(select(answer, short), "My friend bought three tickets but I only used one.")
            self.assertIsNone(select(answer, short.replace("three", "four")))
            self.assertIsNone(select(answer, short.replace("one", "two")))
            self.assertIsNone(select(answer, short.replace("but only", "but he only")))
            self.assertIsNone(select("I didn't have to pay anything to get in.", "I had to pay to get in."))
            self.assertIsNone(select("She kept a ticket for herself.", "She kept one ticket for himself."))

    def test_unavailable_or_busy_checker_only_disables_uncertain_changes(self):
        with patch.object(meaning_model, "_load", side_effect=RuntimeError("private input")), \
                self.assertLogs(meaning_model.logger, "WARNING") as captured:
            self.assertIsNone(select(SOURCE, SPOKEN))
            self.assertNotIn("private input", str(captured.output))
        with meaning_model._lock:
            self.assertIsNone(meaning_model.entailment(SOURCE, SPOKEN))
        with TemporaryDirectory() as temp:
            path = Path(temp) / "t"
            self.assertFalse(meaning_model.verified(path, "not-real"))
            path.write_bytes(b"wrong file")
            self.assertFalse(meaning_model.verified(path, "not-real"))

    def test_does_not_undo_a_verified_repair_or_invent_feedback(self):
        with patch.object(meaning_check, "entailment", return_value=(.999, .999)):
            self.assertIsNone(select_natural(SOURCE, SPOKEN, None, "text")[0])
            self.assertIsNone(select(SOURCE, None))
            self.assertIsNone(select(SOURCE, SOURCE))
            self.assertIsNone(select_natural("She eat lunch here.", "She eat her lunch here.", None, "text",
                                             ("She eat", "She eats"), verified_repairs=True)[0])

    def test_one_completion_for_each_direct_answer(self):
        response = ("ANSWER_KIND: relevant\nCOVERAGE: direct\nCORRECTION: NONE\nERROR_PAIRS: []\n"
                    "WHY: NONE\nEXPRESSION_TIP: NONE\nCONTENT_TIP: NONE\n"
                    f"UPGRADED_ANSWER: {SPOKEN}\nMINIMAL_REWRITE: NONE\nGROUNDED: YES")
        question = "Can you study in a café?"
        for phase in ("part1", "part2_long", "part2_followup", "part3"):
            with self.subTest(phase=phase), patch("backend.feedback_service.call_model", return_value=response) as api, \
                    patch.object(meaning_check, "entailment", return_value=(.998, .998)):
                if phase == "part1":
                    result = coach_part1_answer(question, SOURCE, True)
                    feedback, notes = result.feedback, result.notes
                else:
                    feedback, notes = coach_spoken_answer_detailed(question, SOURCE, True, phase=phase)
                self.assertEqual((feedback[0], feedback[2], notes.errors, notes.natural_status),
                                 (None, SPOKEN, (), "shown"))
                api.assert_called_once()
        with patch("backend.feedback_service.call_model", return_value=response.replace("GROUNDED: YES", "GROUNDED: NO")), \
                patch.object(meaning_check, "entailment") as model:
            self.assertIsNone(coach_part1_answer(question, SOURCE, True).feedback[2])
            model.assert_not_called()
