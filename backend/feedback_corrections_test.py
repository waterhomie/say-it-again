"""Regression tests for independent corrections. No provider or recordings needed."""

import unittest

from .answer_feedback_service import build_answer_feedback
from .feedback_edits import build_edits, confirmed_pairs, corrected_text
from .feedback_guard import (
    accepted_pairs, confirmed_usage_pairs, local_paraphrase, supported_pair, validate_spoken_fixes,
)
from .feedback_preview import _verified_fix
from .feedback_service import CoachingNotes
from .part1_feedback_service import grounded_correction_candidate


def corrections(answer, natural, errors):
    return [(e.op, e.text, e.replacement) for e in build_edits(answer, natural, errors)
            if e.category == "correction"]


class IndependentEditsTests(unittest.TestCase):
    def test_do_not_count_the_same_past_twice(self):
        for answer, before, after in (
            ("The jeans didn't fitted me.", "didn't fitted", "didn't fit"),
            ("My hands used to went numb.", "used to went", "used to go"),
            ("The bus didn't stopped here.", "stopped", "stop"),
            ("The shops used to closed early.", "closed", "close"),
        ):
            self.assertTrue(supported_pair(answer, before, after), answer)
        for answer, before, after in (
            ("The jeans fitted me.", "fitted", "fit"),
            ("I didn't saw the wood myself.", "saw", "see"),
            ("They didn't found the company.", "found", "find"),
            ("I got used to walking.", "walking", "walk"),
            ("My hands used to go numb.", "go", "went"),
            ("The shops closed early.", "closed", "close"),
            ("They got used to closing early.", "closing", "close"),
        ):
            self.assertFalse(supported_pair(answer, before, after), answer)

    def test_a_bare_verb_needs_a_singular_subject_and_a_linked_past_event(self):
        for answer, old, new in (
            ("When my neighbour come back, she brought me a gift.", "come", "came"),
            ("When our teacher get home, we had tea.", "get", "got"),
            ("I was busy, but my older sister fly in the day before and stayed for a week.", "fly", "flew"),
        ):
            with self.subTest(answer=answer):
                self.assertTrue(supported_pair(answer, old, new))
                self.assertEqual(corrections(answer, answer.replace(old, new), ((old, new),)),
                                 [("replace", old, new)])
        for answer, old in (
            ("When my neighbours come back, she brought me a gift.", "come"),
            ("When my neighbour comes back, she brought me a gift.", "comes"),
            ("When my neighbour come back, she will call.", "come"),
            ("When my neighbour come back, she always brings me a gift.", "come"),
            ("When my neighbour come back. She brought me a gift.", "come"),
            ("My neighbour might come back the day before and stayed for a week.", "come"),
        ):
            self.assertFalse(supported_pair(answer, old, "came"), answer)

    def test_one_verified_change_needs_a_mark_without_an_anchored_card(self):
        def feedback(replacement, headline=None):
            return build_answer_feedback(
                answer="It might opens tomorrow.", phase="part3", source="text",
                duration=None, words_per_minute=None, word_count=4, practice_mode=True,
                correction=headline, tip=None, natural_version=None, feedback_available=True,
                notes=CoachingNotes(errors=(("might opens", replacement),), coverage="direct",
                                    natural_status="withheld"),
            )

        for headline in (None, "Review the verb form."):
            f = feedback("might open", headline)
            self.assertEqual([(e.text, e.replacement) for e in f.edits if e.category == "correction"],
                             [("opens", "open")])
            self.assertIsNone(f.natural_version)
            self.assertFalse(feedback("might opening", headline).edits)
        self.assertFalse(feedback("might open", 'Change "might opens" to "might open".').edits)

    def test_wider_repair_already_contains_an_insert_at_either_edge(self):
        for answer, expected, pairs in (
            ("She listen music every day.", "She listens to music every day.",
             (("She listen music", "She listens to music"), ("music", "to music"))),
            ("I listen song.", "I listen to songs.",
             (("I listen song", "I listen to songs"), ("listen song", "listen to song"))),
        ):
            for errors in (pairs, pairs[::-1]):
                with self.subTest(errors=errors):
                    self.assertEqual(corrected_text(answer, errors), expected)
                    edits = build_edits(answer, None, errors, include_single=True)
                    self.assertEqual(sum(e.category == "correction" for e in edits), 1)

    def test_adjacent_repairs_corroborate_each_other_but_not_a_different_word(self):
        answer = "She listen music. I like books."
        pairs = (("She listen", "She listens"), ("listen music", "listen to music"))
        for errors in (pairs, pairs[::-1]):
            natural = "She listens to music. I enjoy books."
            self.assertEqual(corrections(answer, natural, errors), [
                ("replace", "listen", "listens"), ("insert", "to", None),
            ])
            self.assertEqual(corrections(answer, natural.replace("to music", "for music"), errors),
                             [("replace", "listen", "listens")])
        self.assertEqual(corrections("I listen song.", "I listen to songs.",
                                     (("listen song", "listen to song"), ("song", "songs"))),
                         [("insert", "to", None), ("replace", "song", "songs")])

    def test_valid_extended_context_keeps_the_second_error_marked(self):
        clause = "My sister goes to the shop in town each morning and she buy bread"
        pairs = (("He work", "He works"), (clause, clause.replace("buy", "buys")))
        answer = "He work here. " + clause + "."
        natural = answer.replace("work", "works").replace("buy", "buys")
        self.assertEqual(corrections(answer, natural, pairs), [
            ("replace", "work", "works"), ("replace", "buy", "buys"),
        ])

    def test_no_rewrite_keeps_independent_swaps_deletions_and_insertions(self):
        answer = "I listen music. They are tend to buy two ticket."
        errors = (("are tend", "tend"), ("two ticket", "two tickets"), ("listen music", "listen to music"))
        self.assertEqual(corrected_text(answer, errors), "I listen to music. They tend to buy two tickets.")
        self.assertEqual(corrections(answer, None, errors), [
            ("insert", "to", None), ("delete", "are", None), ("replace", "ticket", "tickets"),
        ])
        self.assertEqual(build_edits(answer, None, errors[:1]), [])  # single Top Fix fallback

    def test_shared_context_and_duplicate_headline_are_not_duplicate_changes(self):
        answer = "I listen song. My friend listen too."
        errors = (("listen song", "listen to song"), ("song", "songs"), ("friend listen", "friend listens"))
        expected = "I listen to songs. My friend listens too."
        for pairs in (errors, errors[::-1] + (errors[0],)):
            self.assertEqual(corrected_text(answer, pairs), expected)
            self.assertEqual(len(corrections(answer, None, pairs)), 3)

    def test_top_fix_resolves_conflict_without_discarding_other_errors(self):
        answer = "She work at a cafe. Her brother live nearby."
        possible = (("She work", "She worked"), ("She work", "She works"), ("brother live", "brother lives"))
        self.assertEqual(accepted_pairs(answer, possible), possible[-1:])
        self.assertEqual(corrected_text(answer, possible), "She works at a cafe. Her brother lives nearby.")

    def test_word_limit_falls_back_to_verified_changes_only(self):
        answer = "We listens to jazz. " + "It is nice. " * 200 + "He play guitar."
        errors = (("We listens", "We listen"), ("He play", "He plays"))
        self.assertEqual(corrections(answer, answer.replace("nice", "fun"), errors), [
            ("replace", "listens", "listen"), ("replace", "play", "plays"),
        ])

    def test_duplicate_target_in_another_sentence_does_not_hide_a_real_correction(self):
        answer = "My cousin work in a cafe. Her mother works nearby."
        pair = (("cousin work", "cousin works"),)
        natural = answer.replace("work in", "works in")
        self.assertEqual(corrections(answer, natural, pair), [("replace", "work", "works")])
        self.assertEqual(tuple(confirmed_pairs(answer, natural, pair)), pair)
        self.assertFalse(list(confirmed_pairs(answer, answer, pair)))
        self.assertFalse(supported_pair("I walk. Then I walk.", "I walk", "I walked"))

    def test_style_and_facts_are_not_recovered_as_extra_mistakes(self):
        answer = "I think that I like chess. He play twice and he stay late."
        errors = (("think that", "think"), ("like", "enjoy"), ("twice", "once"),
                  ("He play", "He plays"), ("he stay", "he stays"))
        self.assertEqual(accepted_pairs(answer, errors), errors[-2:])
        self.assertEqual(len(corrections(answer, None, errors)), 2)
        natural = "I think I enjoy chess. He plays twice and he stays late."
        self.assertEqual(len(corrections(answer, natural, accepted_pairs(answer, errors))), 2)
        self.assertFalse(confirmed_usage_pairs(answer, natural))


class CorrectionEvidenceTests(unittest.TestCase):
    def test_past_year_dates_the_action_but_not_an_unrelated_event(self):
        for text, before, after in (
            ("I work in a small bakery during the summer of 2019.", "work", "worked"),
            ("We live in Madrid in 2018.", "live", "lived"),
            ("They work at a hotel during 2017.", "work", "worked"),
        ):
            with self.subTest(text=text):
                self.assertTrue(supported_pair(text, before, after))
                self.assertTrue(grounded_correction_candidate(text, before, after))
                self.assertFalse(supported_pair(text.replace(before, after), after, before))
        for text in (
            "I work at a shop opened in 2019.", "I work with people I met in 2019.",
            "I work in a house rebuilt in 2019.",
            "I still work at the hotel I joined in 2019.", "I work at a farm in 2099.",
            "I work in a bank. We met in 2019.", "I work in films set in 2019.",
            "I work in a bakery and my sister left in 2019.",
        ):
            with self.subTest(text=text):
                self.assertFalse(supported_pair(text, "work", "worked"))

    def test_counted_walks_keep_the_route_and_number(self):
        text = "I went for two long walk in the park this weekend."
        self.assertTrue(supported_pair(text, "two long walk", "two long walks"))
        self.assertTrue(grounded_correction_candidate(text, "walk", "walks"))
        self.assertFalse(supported_pair(text, "two long walk", "three long walks"))
        self.assertFalse(supported_pair(text, "walk in", "walks to"))
        self.assertFalse(supported_pair(text.replace("walk", "walks"), "walks", "walk"))
        self.assertFalse(supported_pair("I went for a walk in town.", "walk", "walks"))

    def test_invalid_modal_replacement_never_reaches_preview_or_final(self):
        answer = "It might opens in July. My friend run the cafe."
        for replacement in ("might opening", "might opened", "might open"):
            valid = replacement == "might open"
            pair = ("might opens", replacement)
            headline = f'Change "{pair[0]}" to "{pair[1]}".'
            prefix = (f'COVERAGE: direct\nANSWER_KIND: relevant\nCORRECTION: {headline}\n'
                      f'ERROR_PAIRS: [["{pair[0]}", "{pair[1]}"]]')
            with self.subTest(replacement=replacement):
                self.assertEqual(bool(grounded_correction_candidate(answer, *pair)), valid)
                for focused in (True, False):
                    self.assertEqual(bool(_verified_fix(prefix, answer, "text", focused)), valid)
                independent = ("friend run", "friend runs")
                fix, errors = validate_spoken_fixes(answer, headline, (pair, independent), "part3")
                self.assertEqual(bool(fix), valid)
                self.assertEqual(pair in errors, valid)
                self.assertIn(independent, errors)

    def test_roles_and_reverse_agreement_remain_protected(self):
        for original, changed in (
            ("I gave a book to her.", "I gave a book for her."),
            ("I read to the kids.", "I read for the kids."),
            ("I walk to work.", "I walk for work."),
            ("She writes well.", "She write well."),
            ("I go to school.", "I goes to school."),
            ("I borrow a pen from him.", "I lend a pen to him."),
            ("She work every day.", "She worked every day."),
        ):
            with self.subTest(original=original):
                self.assertFalse(supported_pair(original, original, changed))

    def test_clear_usage_repair_needs_context_and_an_actual_rewrite(self):
        answer = "I make my homework in the library. It helps me concentrate."
        natural = answer.replace("make", "do")
        self.assertEqual(confirmed_usage_pairs(answer, natural), (("make my homework", "do my homework"),))
        self.assertFalse(confirmed_usage_pairs(answer, answer + " I do my homework too."))
        self.assertFalse(supported_pair("I make my homework easier.", "make", "do"))
        self.assertFalse(supported_pair("It was ten pounds cheap.", "cheap", "cheaper"))
        self.assertTrue(supported_pair("It was ten pounds cheap than mine.", "cheap", "cheaper"))
        self.assertTrue(supported_pair("I would borrow her my umbrella.", "borrow", "lend"))
        self.assertTrue(supported_pair("Several child were waiting.", "child", "children"))
        self.assertFalse(supported_pair("Several child care centres opened.", "child", "children"))

    def test_story_evidence_and_morphology(self):
        for answer, old, new in (
            ("It was my first day last October. I leave early because I wanted to walk.", "leave", "left"),
            ("Last spring we start a small business.", "start", "started"),
            ("We didn't arrived until six.", "didn't arrived", "didn't arrive"),
            ("The delay can make you losing interest.", "losing", "lose"),
            ("We waited for three bus.", "three bus", "three buses"),
            ("It need about ten minutes to get there by train.", "It need", "It takes"),
        ):
            with self.subTest(answer=answer):
                self.assertTrue(supported_pair(answer, old, new))
        self.assertFalse(supported_pair("I left yesterday. I live here now.", "live", "lived"))
        self.assertFalse(supported_pair("It needs about ten minutes to cool.", "needs", "takes"))

    def test_long_fallback_keeps_logic_and_participants(self):
        answer = "I clean the kitchen with my brother and my sister."
        for changed in ("I tidy the kitchen for my brother and my sister.",
                        "I tidy the kitchen with my brother or my sister."):
            self.assertFalse(local_paraphrase(answer, changed))


class MorphologyEvidenceTests(unittest.TestCase):
    def test_embedded_perfect_and_verb_complements_need_context_in_both_directions(self):
        for answer, old, new in (
            ("I wondered when had they left the party.", "when had they", "when they had"),
            ("She asked him why had we cancelled.", "why had we", "why we had"),
            ("I forgot where had I stored the notes.", "where had I", "where I had"),
            ("I can't remember where have I put my glasses.", "where have I", "where I have"),
            ("I asked the nurse on the ward whether had somebody called.", "whether had somebody", "whether somebody had"),
            ("I wondered if has everyone arrived.", "if has everyone", "if everyone has"),
            ("I asked if has someone else arrived.", "if has someone else", "if someone else has"),
            ("She asked if had anything changed.", "if had anything", "whether anything had"),
            ("She asked if could anyone help us.", "if could anyone", "if anyone could"),
            ("He knows how to drove a van.", "drove", "drive"),
            ("We discussed what to brought.", "what to brought", "what to bring"),
            ("She showed us where to bought tickets.", "bought", "buy"),
            ("First aid must be teach at every college.", "must be teach", "must be taught"),
            ("A summary could be write in class.", "write", "written"),
            ("The bridge will be build before winter.", "build", "built"),
            ("We had difficulty write a reply.", "write", "writing"),
            ("He has trouble focus on long films.", "focus", "focusing"),
            ("I have trouble concentrate during exams.", "concentrate", "concentrating"),
            ("I'm used to wake early.", "wake", "waking"),
            ("I wasn't used to share an office.", "share", "sharing"),
            ("We're getting used to get up early.", "get up", "getting up"),
            ("They got used to swim alone.", "swim", "swimming"),
            ("She can't get used to do the laundry.", "do", "doing"),
            ("He forgot to went upstairs.", "went", "go"),
            ("We wanted to took a break.", "took", "take"),
            ("The hire car might have costed more.", "costed", "cost"),
            ("A taxi would have costed less than the train.", "costed", "cost"),
            ("We had very few space to move.", "few", "little"),
        ):
            with self.subTest(answer=answer):
                revised = answer.replace(old, new)
                self.assertTrue(supported_pair(answer, old, new))
                self.assertEqual(grounded_correction_candidate(answer, old, new), revised)
                self.assertEqual(corrected_text(answer, confirmed_usage_pairs(answer, revised)), revised)
                self.assertFalse(confirmed_usage_pairs(answer, answer))
                self.assertFalse(supported_pair(revised, new, old))
                self.assertIsNone(grounded_correction_candidate(revised, new, old))

    def test_question_order_habits_purpose_and_price_estimates_are_protected(self):
        for answer, old, new in (
            ("Where have you put the tent?", "have you", "you have"),
            ("She asked, 'Where had we parked?'", "had we", "we had"),
            ("I know where they had parked.", "they had", "had they"),
            ("He asked where had she stayed.", "had she", "he had"),
            ("They wondered why had he left.", "had he", "he has"),
            ("Had somebody already told her?", "Had somebody", "Somebody had"),
            ("She asked, 'Had anybody called?'", "Had anybody", "Anybody had"),
            ("I wondered if had someone left?", "had someone", "someone had"),
            ("I asked whether had someone bought it.", "had someone", "someone has"),
            ("I wondered if had anybody called.", "had anybody", "somebody had"),
            ("I asked if have everybody finished.", "have everybody", "everybody have"),
            ("I asked if had they brought a gift.", "if had they brought", "if they had bought"),
            ("We asked whether could someone opened the door.", "could someone", "someone could"),
            ("I wondered if had someone ate it.", "had someone", "someone had"),
            ("I know how to saw wood.", "saw", "see"),
            ("They know where to found a school.", "found", "find"),
            ("He knows what to brought.", "brought", "borrow"),
            ("He should be teaching in college.", "teaching", "taught"),
            ("That could be wear on the hinge.", "wear", "worn"),
            ("We should be teach children.", "teach", "taught"),
            ("It could be teach in college.", "could be teach", "should be taught"),
            ("It could not be teach in college.", "could not be teach", "could be taught"),
            ("We had trouble seeing the sign.", "seeing", "see"),
            ("I have trouble focusing.", "focusing", "focuses"),
            ("They had trouble focus.", "focus", "focuses"),
            ("He has trouble focus at school.", "focus", "sleeping"),
            ("My alarm is used to wake me up.", "wake", "waking"),
            ("That key is used to open the gate.", "open", "opening"),
            ("I have two keys. They are used to open the gate.", "open", "opening"),
            ("I used to wake up at six.", "wake", "waking"),
            ("We forgot to saw the wood.", "saw", "see"),
            ("I wanted to found a club.", "found", "find"),
            ("She forgot to pick him up.", "to pick", "picking"),
            ("I forgot to went upstairs.", "went", "going"),
            ("We have costed more projects this year.", "costed", "cost"),
            ("The architects had costed the work.", "costed", "cost"),
            ("A taxi would have costed less.", "costed less", "cost more"),
            ("We have a few room dividers.", "few", "little"),
        ):
            with self.subTest(answer=answer):
                self.assertFalse(supported_pair(answer, old, new))
                self.assertIsNone(grounded_correction_candidate(answer, old, new))
                self.assertFalse(confirmed_usage_pairs(answer, answer.replace(old, new)))

    def test_negated_familiarity_can_be_repaired_alongside_a_possessive(self):
        answer = "We weren't used to share a flat. Only one bedroom was our."
        revised = "We weren't used to sharing a flat. Only one bedroom was ours."
        pairs = confirmed_usage_pairs(answer, revised)
        self.assertEqual(corrected_text(answer, pairs), revised)
        self.assertEqual(corrections(answer, revised, pairs), [
            ("replace", "share", "sharing"), ("replace", "our", "ours"),
        ])
        self.assertFalse(supported_pair(answer, "weren't used to share", "were used to sharing"))

    def test_past_habit_needs_same_subject_and_local_past_events(self):
        answer = "He often visited when we called, and he usually bring flowers."
        self.assertTrue(supported_pair(answer, "bring", "brought"))
        self.assertEqual(grounded_correction_candidate(answer, "bring", "brought"),
                         answer.replace("bring", "brought"))
        for original, before, after in (
            (answer.replace("bring", "brings"), "brings", "brought"),
            (answer.replace("bring", "brought"), "brought", "bring"),
            (answer.replace("and he", "and she"), "bring", "brought"),
            (answer.replace(" when we called", ""), "bring", "brought"),
            (answer.replace("flowers.", "flowers now."), "bring", "brought"),
            (answer.replace("bring flowers", "go home"), "go", "gone"),
        ):
            with self.subTest(original=original):
                self.assertFalse(supported_pair(original, before, after))
                self.assertIsNone(grounded_correction_candidate(original, before, after))

    def test_open_class_repairs_require_a_matching_rewrite_and_direction(self):
        for answer, old, new in (
            ("The price didn't included breakfast.", "included", "include"),
            ("That didn't included it.", "included", "include"),
            ("We didn't prepared the meal.", "prepared", "prepare"),
            ("They didn't completed the form.", "completed", "complete"),
            ("I used to collected shells.", "collected", "collect"),
            ("She didn't hurried home.", "hurried", "hurry"),
            ("I might dropped the phone.", "dropped", "drop"),
            ("I chose the book because she had recommend it.", "recommend", "recommended"),
            ("We went to a little restaurant that my cousin had recommend.", "recommend", "recommended"),
            ("My friend had reserve a table before I arrived.", "reserve", "reserved"),
            ("He had already collect the tickets.", "collect", "collected"),
            ("One of my neighbour was a chef.", "neighbour", "neighbours"),
            ("Two of my neighbour stayed until midnight.", "neighbour", "neighbours"),
            ("Two of our battery were flat.", "battery", "batteries"),
            ("One of my child told me about it.", "child", "children"),
            ("I can't remember where was the station.", "where was the station", "where the station was"),
            ("He knows where is it.", "where is it", "where it is"),
            ("I'm not sure how can I get there.", "how can I", "how I can"),
            ("My room is more quieter now.", "more quieter", "quieter"),
            ("The bus is more noisier than the train.", "more noisier", "noisier"),
        ):
            with self.subTest(answer=answer):
                revised = answer.replace(old, new)
                self.assertEqual(grounded_correction_candidate(answer, old, new), revised)
                self.assertFalse(supported_pair(revised, new, old))
                self.assertFalse(confirmed_usage_pairs(answer, answer))
                self.assertEqual(corrected_text(answer, confirmed_usage_pairs(answer, revised)), revised)

    def test_ambiguous_inflections_and_nominal_complements_are_protected(self):
        for answer, old, new in (
            ("I didn't included it.", "included", "includ"),
            ("I used to collected stamps.", "collected", "collecte"),
            ("I can feed the dog.", "feed", "fe"),
            ("I did guided tours.", "guided", "guide"),
            ("I was used to collecting stamps.", "collecting", "collect"),
            ("I had recommend the book.", "recommend", "recommended"),
            ("I had already recommend.", "recommend", "recommended"),
            ("I had lunch the day before I left.", "lunch", "lunched"),
            ("I was told a story that she had lunch.", "lunch", "lunched"),
            ("I had already shown the book.", "shown", "showned"),
            ("She had already hidden it.", "hidden", "hiddened"),
            ("When I was young, I had money the bank lent me.", "money", "moneyed"),
            ("If I had recommend it, she would agree.", "recommend", "recommended"),
            ("One of my bicycle wheels was loose.", "bicycle", "bicycles"),
            ("One of my sister-in-law's bags was missing.", "sister", "sisters"),
            ("One of my family was there.", "family", "families"),
            ("One of my Alex is here.", "Alex", "Alexes"),
            ("Two of my neighbour was a chef.", "neighbour", "neighbours"),
            ("I know which child was the winner.", "was the winner", "the winner was"),
            ("I remember, 'Where was the station?'", "Where was the station", "Where the station was"),
            ("They want more quieter rooms.", "more quieter", "quieter"),
            ("We need more water.", "more water", "water"),
        ):
            with self.subTest(answer=answer):
                self.assertFalse(supported_pair(answer, old, new))
                self.assertFalse(confirmed_usage_pairs(answer, answer.replace(old, new)))

    def test_contextual_repairs_need_evidence_for_each_mark(self):
        answer = ("One of my tyre was flat. I cycle at least twice week. "
                  "I was afraid from deep water. He's never play in front of an audience before.")
        pairs = (("one of my tyre", "one of my tyres"), ("twice week", "twice a week"),
                 ("afraid from", "afraid of"), ("He's never play", "He's never played"))
        expected = [("replace", "tyre", "tyres"), ("insert", "a", None),
                    ("replace", "from", "of"), ("replace", "play", "played")]
        self.assertEqual(accepted_pairs(answer, pairs), pairs)
        self.assertEqual(corrections(answer, None, pairs), expected)
        self.assertEqual(corrections(answer, None, pairs[:2]), expected[:2])
        self.assertFalse(build_edits(answer, None, (), include_single=True))
        self.assertFalse(confirmed_usage_pairs(answer, answer))
        corrected = corrected_text(answer, pairs)
        self.assertEqual(corrections(answer, corrected, confirmed_usage_pairs(answer, corrected)), expected)
        self.assertFalse(accepted_pairs(corrected, tuple((new, old) for old, new in pairs)))

    def test_wrong_articles_inflections_and_aspect_are_not_repairs(self):
        for answer, before, after in (
            ("I swim twice week.", "twice week", "twice the week"),
            ("I swim twice week.", "twice week", "twice weeks"),
            ("He's never play tennis before.", "play", "plays"),
            ("He's never play tennis before.", "play", "playing"),
            ("He's never late.", "never late", "never been late"),
        ):
            with self.subTest(answer=answer, after=after):
                self.assertFalse(supported_pair(answer, before, after))
                self.assertIsNone(grounded_correction_candidate(answer, before, after))

    def test_supported_inflections_are_one_way(self):
        examples = (
            ("We couldn't even drove home.", "drove", "drive"),
            ("They couldn't found him.", "couldn't found", "couldn't find"),
            ("I can played the piano.", "can played", "can play"),
            ("She used to drew cartoons.", "used to drew", "used to draw"),
            ("We didn't led the discussion.", "led", "lead"),
            ("It made him felt nervous.", "felt", "feel"),
            ("I had bring my camera.", "had bring", "had brought"),
            ("I haven't even try yet.", "try", "tried"),
            ("I’ve wore it twice.", "wore", "worn"),
            ("She asked if I'd already sign it.", "already sign", "already signed"),
            ("He hated being tell to hurry.", "being tell", "being told"),
            ("Offices are convert into flats.", "are convert", "are converted"),
            ("I putted the keys in my bag.", "putted", "put"),
            ("They asked where was the bus station.", "where was the bus station", "where the bus station was"),
            ("I wondered how far could we go.", "how far could we", "how far we could"),
            ("I'll explain them the rules.", "explain them the rules", "explain the rules to them"),
            ("I can't tell which coat is my.", "is my", "is mine"),
            ("It was far more useful then the old one.", "more useful then", "more useful than"),
            ("That room was more brighter.", "more brighter", "brighter"),
            ("She asked how much tickets to buy.", "how much tickets", "how many tickets"),
            ("They enjoy to write music.", "enjoy to write", "enjoy writing"),
            ("One of our friend is here.", "friend", "friends"),
            ("She calls three times month.", "times month", "times a month"),
            ("She is afraid from spiders.", "from", "of"),
            ("He’s never try skiing before.", "try", "tried"),
            ("She's never play tennis before.", "She's never play", "She has never played"),
            ("We could be invite to join.", "be invite", "be invited"),
            ("I haven't saw her for years.", "haven't saw", "have not seen"),
            ("The water level has rose sharply.", "has rose", "has risen"),
            ("He could have learn the song.", "have learn", "have learnt"),
            ("They lent me a bike. I'd never use one before.", "I'd never use", "I'd never used"),
            ("He said he got confuse.", "got confuse", "got confused"),
            ("I was really satisfying with my score.", "satisfying", "satisfied"),
            ("She found the film a bit bored.", "a bit bored", "a bit boring"),
            ("The room gets too noise.", "too noise", "too noisy"),
            ("The bus gets quite crowd.", "quite crowd", "quite crowded"),
            ("There were too much children.", "too much", "too many"),
            ("I added too many water.", "too many", "too much"),
            ("The homework was much more easier.", "more easier", "easier"),
            ("They asked the guide where was the hotel.", "where was the hotel", "where the hotel was"),
            ("I wondered what colour was it.", "what colour was it", "what colour it was"),
            ("She made two scarf for me.", "two scarf", "two scarves"),
            ("I did a decision.", "did", "made"),
            ("I am familiar to the rules.", "familiar to", "familiar with"),
        )
        for answer, before, after in examples:
            with self.subTest(answer=answer):
                corrected = answer.replace(before, after)
                self.assertTrue(supported_pair(answer, before, after))
                self.assertEqual(grounded_correction_candidate(answer, before, after), corrected)
                self.assertFalse(supported_pair(corrected, after, before))
                self.assertIsNone(grounded_correction_candidate(corrected, after, before))

    def test_do_not_change_roles_time_conditions_or_valid_wording(self):
        for answer, changed in (
            ("I might found a club.", "I might find a club."),
            ("I did saw wood.", "I did see wood."),
            ("We have work to do.", "We have worked to do."),
            ("I could have work on Sunday.", "I could have worked on Sunday."),
            ("She asked if I'd sign it.", "She asked if I'd signed it."),
            ("If I'd already signed it, I'd know.", "If I'd already sign it, I'd know."),
            ("He putted the ball into the hole.", "He put the ball into the hole."),
            ("The tin can costs more.", "The tin can cost more."),
            ("I am used to playing there.", "I am used to play there."),
            ("I pay for my brother.", "I pay my brother."),
            ("I have Rose in my class.", "I have risen in my class."),
            ("I am visiting my friends.", "I visit my friends."),
            ("We rented a car for a day.", "We rented a car a day."),
            ("I did call him.", "I did called him."),
            ("I thought that bus was late.", "I thought that the bus was late."),
            ("It cost more then.", "It cost more than."),
            ("I asked how much tickets cost.", "I asked how many tickets cost."),
            ("I tried half the dishes.", "I tried half of the dishes."),
            ("Both of my brothers came.", "Both my brothers came."),
            ("I asked, 'How far could we go?'", "I asked, 'How far we could go?'"),
            ("My tyre was flat.", "My tyres were flat."),
            ("One of my tyre shops was closed.", "One of my tyres shops was closed."),
            ("One of my tyre was flat.", "One of my tyres were flat."),
            ("I called twice week after week.", "I called twice a week after week."),
            ("I swim twice week.", "I swim once a week."),
            ("I swim twice week.", "I swim twice a month."),
            ("I was afraid from childhood.", "I was afraid of childhood."),
            ("I was afraid from the moment I arrived.", "I was afraid of the moment I arrived."),
            ("I was afraid from deep water.", "I was afraid for deep water."),
            ("She's never live on TV before.", "She's never lived on TV before."),
            ("He's never play before lunch.", "He's never played before lunch."),
            ("He's never play tennis before.", "He had never played tennis before."),
            ("He's never play tennis before.", "He's played tennis before."),
            ("I would never use a phone before lunch.", "I had never used a phone before lunch."),
            ("I would have learned a lot.", "I have learned a lot."),
            ("He should be allowed to go.", "He could be allowed to go."),
            ("I found her a bit bored.", "I found her a bit boring."),
            ("I bought more easier books.", "I bought easier books."),
            ("We ate too many filling meals.", "We ate too much filling meals."),
            ("This song is familiar to me.", "This song is familiar with me."),
            ("I have saw blades.", "I have seen blades."),
            ("My garden has rose bushes.", "My garden has risen bushes."),
            ("I asked her where was the bus.", "I asked her where the bus is."),
            ("I asked her where was the bus.", "I asked him where the bus was."),
            ("I asked, 'Where was the car?'", "I asked, 'Where the car was?'"),
            ("We haven't saw him.", "We have seen him."),
            ("It depends what day it is.", "It depends on what day it is."),
            ("It depends on how I feel.", "It depends how I feel."),
        ):
            with self.subTest(answer=answer, changed=changed):
                self.assertFalse(supported_pair(answer, answer, changed))
                self.assertIsNone(grounded_correction_candidate(answer, answer, changed))
        self.assertTrue(supported_pair("It depends of where I am.", "depends of", "depends on"))


class ContextualMorphologyTests(unittest.TestCase):
    def test_only_the_proposed_direction_is_confirmed(self):
        for answer, old, new in (
            ("Safety is far important than cost.", "important", "more important"),
            ("This chair is even comfortable than mine.", "comfortable", "more comfortable"),
            ("I invited a couple of colleague.", "colleague", "colleagues"),
            ("We had a couple of battery in the bag.", "battery", "batteries"),
            ("We need to discuss about something.", "discuss about", "discuss"),
            ("They discussed about the schedule.", "discussed about", "discussed"),
            ("We sit and discuss about whatever we read.", "discuss about", "discuss"),
            ("I'm getting used to live in town.", "live", "living"),
            ("Getting used to live on my own was hard.", "live", "living"),
            ("I'm still getting used to live abroad.", "live", "living"),
            ("My friend suggested have a BBQ.", "have", "having"),
            ("Time could be save if we shared a car.", "save", "saved"),
            ("We were pleasantly surprise.", "surprise", "surprised"),
            ("There was plenty of places to visit.", "was", "were"),
            ("There was plenty of people there.", "was", "were"),
            ("I would probably got lost.", "got", "get"),
            ("We didn’t got home until ten.", "got", "get"),
            ("I didn't threw it away.", "threw", "throw"),
        ):
            with self.subTest(answer=answer):
                revised = answer.replace(old, new)
                self.assertTrue(supported_pair(answer, old, new))
                self.assertEqual(grounded_correction_candidate(answer, old, new), revised)
                self.assertEqual(corrected_text(answer, confirmed_usage_pairs(answer, revised)), revised)
                self.assertFalse(confirmed_usage_pairs(answer, answer))
                self.assertFalse(supported_pair(revised, new, old))
                self.assertIsNone(grounded_correction_candidate(revised, new, old))

    def test_ambiguous_or_already_valid_uses_do_not_license_repairs(self):
        for answer, old, new in (
            ("It's far more important than cost.", "important", "more important"),
            ("It's even less comfortable than mine.", "comfortable", "more comfortable"),
            ("It's not even comfortable than mine.", "comfortable", "more comfortable"),
            ("It's far cheaper than mine.", "cheaper", "more cheaper"),
            ("We passed a couple of ticket machines.", "ticket", "tickets"),
            ("They discuss about ten cases a day.", "discuss about", "discuss"),
            ("What should we discuss about the trip?", "discuss about", "discuss"),
            ("I used to live here.", "live", "living"),
            ("I'm getting used to live music.", "live", "living"),
            ("Getting used to live music took time.", "live", "living"),
            ("This key is used to open a door.", "open", "opening"),
            ("The rooms she suggested have a balcony.", "have", "having"),
            ("The gate can be open if you like.", "open", "opened"),
            ("It was a pleasant surprise.", "surprise", "surprised"),
            ("There was plenty of news.", "was", "were"),
            ("There was plenty of time.", "was", "were"),
            ("There was plenty of sports equipment.", "was", "were"),
            ("It would probably got lost.", "probably got", "get"),
            ("I didn't got home.", "didn't got", "got"),
        ):
            with self.subTest(answer=answer):
                self.assertFalse(supported_pair(answer, old, new))
                self.assertIsNone(grounded_correction_candidate(answer, old, new))
                self.assertFalse(confirmed_usage_pairs(answer, answer.replace(old, new)))


if __name__ == "__main__":
    unittest.main()
