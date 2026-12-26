"""Deterministic rewrite selection checks. No model calls or credentials."""

import unittest

from .feedback_guard import confirmed_usage_pairs, supported_pair
from .natural_version import rewrite_guard_reason, select_natural
from .spoken_register import optional_simplification, reduce_wordiness


class NaturalVersionTests(unittest.TestCase):
    def test_collocations_require_real_evidence_and_keep_the_same_roles(self):
        for original, fixed in (
            ("They did too many mistakes.", "They made too many mistakes."),
            ("Our garden looks really wonderfully.", "Our garden looks really wonderful."),
            ("He was delighted of that.", "He was delighted with that."),
            ("They finished by their own.", "They finished on their own."),
            ("We asked for a few advices on transport.", "We asked for a bit of advice on transport."),
            ("I introduced pupils with stories they would never hear.",
             "I introduced pupils to stories they would never hear."),
        ):
            with self.subTest(original=original):
                self.assertTrue(confirmed_usage_pairs(original, fixed))
                self.assertIsNone(rewrite_guard_reason(original, fixed))
                self.assertFalse(supported_pair(fixed, fixed, original))
        for original, wrong in (
            ("I stood by my own car.", "I stood on my own car."),
            ("She looked sweetly.", "She looked sweet."),
            ("I introduced students with tickets.", "I introduced students to tickets."),
            ("They made fewer mistakes.", "They made more mistakes."),
            ("We asked for two pieces of advice.", "We asked for a bit of advice."),
            ("Has anybody ever made it?", "Anybody has ever made it?"),
            ("Art should be taught at school.", "Art should teach at school."),
        ):
            with self.subTest(original=original):
                self.assertFalse(supported_pair(original, original, wrong))
                self.assertIsNotNone(rewrite_guard_reason(original, wrong))

    def test_spoken_reductions_leave_tense_and_the_strength_of_a_claim_intact(self):
        for sentence, expected in (
            ("She has made frequent use of it.", "She has often used it."),
            ("I paid a visit to my aunt in May.", "I visited my aunt in May."),
            ("They could provide us with assistance in the use of maps.", "They could help us use maps."),
            ("We meet on a less regular basis.", "We meet less regularly."),
            ("I do it for the purpose of helping the children.", "I do it to help the children."),
        ):
            self.assertEqual(reduce_wordiness(sentence), expected)
            self.assertIsNone(rewrite_guard_reason(sentence, expected))
        for sentence in (
            "They bought it for two friends.", "I acquired it for two years.",
            "I do it for the purpose of helping the children and learning from them.",
            "They might make a difficult decision to sell it.",
        ):
            self.assertEqual(reduce_wordiness(sentence), sentence)

    def test_spoken_alternatives_preserve_routine_reasons_and_focus(self):
        for original, spoken in (
            ("I carry out a check of our bikes each morning.", "I check our bikes each morning."),
            ("I could have a conversation with them.", "I could talk with them."),
            ("They can give us some help with the use of technology.",
             "They can help us use technology."),
            ("She liked it a lot. I could tell she liked it a lot because she laughed.",
             "She liked it a lot. I could tell because she laughed."),
            ("I prefer walking. The main reason for this preference is that I can think.",
             "I prefer walking mainly because I can think."),
        ):
            with self.subTest(original=original):
                self.assertEqual(reduce_wordiness(original), spoken)
                self.assertIsNone(rewrite_guard_reason(original, spoken))
                self.assertFalse(supported_pair(original, original, spoken))
        for distinct in (
            "She liked it a lot. I could tell he liked it a lot because he laughed.",
            "He liked it. I could tell he didn't like it because he left.",
            "They want to carry out a check on the brakes.",
            "I prefer reading. The main reason he reads is that he can learn.",
        ):
            self.assertEqual(reduce_wordiness(distinct), distinct)
        answer = "I go running twice a week."
        self.assertIsNone(rewrite_guard_reason(answer, "I run twice a week."))
        for wrong in ("I run once a week.", "I swim twice a week.", "I ran twice a week."):
            self.assertIsNotNone(rewrite_guard_reason(answer, wrong))

    def test_rewrite_can_corroborate_indirect_questions_and_agreement(self):
        for original, corrected in (
            ("We wanted to know where did they go.", "We wanted to know where they went."),
            ("I found out how much time did my friends spend there.",
             "I found out how much time my friends spent there."),
            ("It made me wonder. My neighbour still walk to work.",
             "It made me wonder. My neighbour still walks to work."),
        ):
            with self.subTest(original=original):
                self.assertTrue(confirmed_usage_pairs(original, corrected))
                self.assertIsNone(rewrite_guard_reason(original, corrected))
                self.assertIsNotNone(rewrite_guard_reason(corrected, original))
        for original, proposed in (
            ('She asked, "Where did they go?"', 'She asked, "Where they went?"'),
            ("We wanted to know where did he go.", "We wanted to know where they went."),
            ("They asked when did we leave.", "They asked when we arrived."),
            ("They asked why did we leave.", "They asked why we leave."),
            ("My friends still work here.", "My friends still works here."),
            ("I suggest my friend still work there.", "I suggest my friend still works there."),
            ("My friend still work there last summer.", "My friend still works there last summer."),
        ):
            with self.subTest(original=original):
                self.assertFalse(confirmed_usage_pairs(original, proposed))

    def test_quantifiers_keep_their_head_noun(self):
        self.assertFalse(supported_pair("They had a couple of ticket machines.", "ticket", "tickets"))
        for noun in ("time", "news", "space"):
            self.assertFalse(supported_pair(f"There was plenty of {noun}.", "was", "were"))

    def test_regular_contact_can_use_either_noun_without_changing_who(self):
        answer = "They often contact with each other after work."
        for noun in ("contact", "touch"):
            phrase = f"keep in {noun} with each other"
            self.assertTrue(supported_pair(answer, "contact with each other", phrase))
            spoken = answer.replace("contact with each other", phrase)
            self.assertIsNone(rewrite_guard_reason(answer, spoken))
            self.assertFalse(supported_pair(spoken, phrase, "contact with each other"))
            self.assertIsNotNone(rewrite_guard_reason(answer, spoken.replace("often", "rarely")))
        self.assertFalse(supported_pair("We keep in contact with each other.", "contact", "touch"))

    def test_repeated_frames_preserve_the_speaker_purpose_and_strength(self):
        pairs = (
            ("We drink tea. The main reason we like tea is that it helps us relax.",
             "We drink tea. We like it mainly because it helps us relax."),
            ("I often go running in the morning, and the reason I prefer the morning is that it's cooler.",
             "I often go running in the morning because it's cooler."),
            ("The part we liked most was the part when we skated together.",
             "What we liked most was when we skated together."),
            ("One thing schools might do to help parents is to offer evening classes.",
             "To help parents, schools might offer evening classes."),
            ("If I had the chance to choose the course again, I would choose the same course again.",
             "If I could choose again, I would choose the same course."),
            ("I enjoy making videos of birds because when I watch those videos of birds later, I can relax.",
             "I enjoy making videos of birds because when I watch them later, I can relax."),
        )
        for original, concise in pairs:
            with self.subTest(original=original):
                self.assertEqual(optional_simplification(original), concise)
                self.assertEqual(select_natural(original, concise, None, "text")[0], concise)
        for answer in (
            "I drink coffee. The main reason we like coffee is that it helps us relax.",
            "We drink tea. The main reason we like green tea is that it helps us relax.",
            "I work in the morning, and the reason I prefer the afternoon is that it's quieter.",
            "The part I liked most was the moment when we skated together.",
            "One thing schools might do to help parents and teachers is to offer evening classes.",
            "If I had the chance to choose the course again, we would choose the same course again.",
            "I enjoy making videos of birds because when I watch those videos of cats later, I can relax.",
        ):
            self.assertIsNone(optional_simplification(answer))
        for index, before, change in ((0, "mainly", "only"), (1, "often", "always"),
                                       (2, "we", "they"), (3, "might", "must"),
                                       (4, "same", "other"), (5, "birds", "bikes")):
            original, concise = pairs[index]
            self.assertIsNotNone(rewrite_guard_reason(original, concise.replace(before, change)))

    def test_grammatical_evidence_is_directional_and_local(self):
        for answer, old, new in (
            ("We didn't had a spare key.", "didn't had", "didn't have"),
            ("We've known him since almost five years.", "since", "for"),
            ("I had fewer space to move.", "fewer", "less"),
            ("He gave me three useful advices.", "three useful advices", "three useful pieces of advice"),
            ("She left without have to explain.", "without have", "without having"),
            ("The tickets costed us £30.", "costed", "cost"),
            ("They plan to rise their prices.", "rise", "raise"),
            ("My teacher suggested us to read more.", "suggested us to read", "suggested that we read"),
            ("A colleague of him called me.", "of him", "of his"),
            ("He has moved to Bristol last April.", "has moved", "moved"),
            ("We are familiar to the software.", "familiar to", "familiar with"),
            ("They are disappointed with the cost. I am scared from heights.", "scared from", "scared of"),
        ):
            revised = answer.replace(old, new)
            with self.subTest(answer=answer):
                self.assertTrue(supported_pair(answer, old, new))
                self.assertIsNone(rewrite_guard_reason(answer, revised))
                self.assertFalse(supported_pair(revised, new, old))
                self.assertIsNotNone(rewrite_guard_reason(revised, answer))

    def test_similar_words_cannot_change_the_subject_timeline_or_action(self):
        for answer, old, new in (
            ("I've lived here since two years ago.", "since", "for"),
            ("I asked, 'Where was it?'", "Where was it", "Where it was"),
            ("My two train tickets were expensive.", "two train", "two trains"),
            ("I have worked there since last March.", "have worked", "worked"),
            ("I have worked at a shop that closed last week.", "have worked", "worked"),
            ("You should have finished last week.", "have finished", "finished"),
            ("I practise fewer times than my brother.", "fewer", "less"),
            ("She sent me a picture of him.", "of him", "of his"),
            ("She suggested me to her manager.", "me to her", "that I her"),
            ("The tune sounds familiar to her.", "familiar to", "familiar with"),
            ("She suggested us to read.", "us to read", "that he read"),
            ("I was scared from childhood.", "from", "of"),
        ):
            with self.subTest(answer=answer):
                self.assertFalse(supported_pair(answer, old, new))
                self.assertIsNotNone(rewrite_guard_reason(answer, answer.replace(old, new)))

    def test_morning_does_not_decide_an_unrelated_time(self):
        answer = "I work in the morning. The party starts at seven."
        self.assertIsNotNone(rewrite_guard_reason(answer, answer.replace("seven", "7am")))

    def test_framing_reductions_keep_degree_ownership_and_reasons(self):
        original = "Speaking in public is something I find quite difficult to do."
        spoken = "I find speaking in public quite difficult."
        self.assertEqual(optional_simplification(original), spoken)
        self.assertEqual(select_natural(original, spoken, None, "text")[0], spoken)
        for change in ("We find speaking in public quite difficult.", "I find speaking in public difficult.",
                       "I find speaking in public quite easy."):
            self.assertNotEqual(select_natural(original, change, None, "text")[0], change)
        reason = "I hardly ever drive. The main reason is that the buses run late."
        self.assertEqual(reduce_wordiness(reason), "I hardly ever drive, mainly because the buses run late.")
        self.assertNotEqual(reduce_wordiness(reason.replace("main reason", "only reason")), reduce_wordiness(reason))
        for original in ("Learning and teaching is something I find hard to do.",
                         "Studying in Madrid is something I find hard to do.",
                         "Playing chess is something I find difficult not to do."):
            self.assertIsNone(optional_simplification(original))

    def test_a_time_reference_cannot_import_an_unrelated_quantity(self):
        answer = "Two hours wasn't enough for finish the test."
        repaired = "Two hours wasn't enough to finish the test."
        candidate = "Two hours wasn't enough time to finish the test."
        self.assertEqual(select_natural(answer, candidate, None, "text", baseline=repaired)[0], candidate)
        money = "Two pounds wasn't enough to buy it."
        self.assertIsNone(select_natural(money, money.replace("enough", "enough time"), None, "text")[0])

    def test_independently_retain_a_supported_sentence_only_for_style(self):
        answer = "I usually go to work by bike. My aunt lives in Paris."
        proposal = "I usually cycle to work. My aunt lives in Rome."
        self.assertIsNone(select_natural(answer, proposal, None, "text")[0])
        result, method, _ = select_natural(
            answer, proposal, None, "text", allow_original_sentences=True,
        )
        self.assertEqual(method, "sentence_fallback")
        self.assertEqual(result, "I usually cycle to work. My aunt lives in Paris.")
        for altered in ("We usually cycle to work. My aunt lives in Rome.",
                        "I usually cycle to work in Rome."):
            self.assertIsNone(select_natural(
                answer, altered, None, "text", allow_original_sentences=True,
            )[0])

    def test_keep_degree_and_possession_when_simplifying(self):
        answer = "I still make use of my bike on a fairly regular basis."
        expected = "I still use my bike fairly regularly."
        self.assertEqual(reduce_wordiness(answer), expected)
        self.assertEqual(select_natural(answer, expected, None, "text")[0], expected)
        for unsafe in (expected.replace("my bike", "his bike"),
                       expected.replace("fairly", "very"), expected.replace("still ", "")):
            self.assertIsNotNone(rewrite_guard_reason(answer, unsafe))

    def test_single_sentence_fallback_keeps_the_reason_and_connector(self):
        answer = "I usually go to work by bike because my office is near my house."
        spoken = "I usually cycle to work because my office is far from my house."
        self.assertEqual(select_natural(answer, spoken, None, "text", allow_original_sentences=True)[0],
                         "I usually cycle to work because my office is near my house.")
        for altered in (spoken.replace("because", "if"), spoken.replace("I usually", "We usually"),
                        spoken.replace("I usually", "I never"), spoken.replace("because", "because in May")):
            self.assertIsNone(select_natural(answer, altered, None, "text", allow_original_sentences=True)[0])

    def test_a_repair_never_licenses_the_wrong_direction(self):
        for original, altered in (
            ("I depend on my family.", "I depend of my family."),
            ("I arrived at the airport.", "I arrived to the airport."),
            ("She asked him to help.", "She asked him help."),
            ("She asked him to help.", "She asked him to helping."),
            ("I encouraged students to read more.", "I encouraged students read more."),
            ("They made me go.", "They made me to go."),
            ("I did go home.", "I did went home."),
            ("It might open in July.", "It might to open in July."),
            ("I met her twice a week.", "I met her twice a weeks."),
            ("I live with my younger sister.", "I live with my younger sisters."),
            ("I have a younger sister.", "I have a younger sisters."),
            ("One of my friends is a teacher.", "One of my friends are a teacher."),
        ):
            with self.subTest(original=original, altered=altered):
                self.assertFalse(supported_pair(original, original, altered))
                self.assertIsNotNone(rewrite_guard_reason(original, altered))
        for subject in ("A quiet room", "A good teacher", "A child"):
            self.assertTrue(supported_pair(subject + " help me.", "help", "helps"))
        self.assertTrue(supported_pair("I stopped smoking, but I forgot buy milk.", "forgot buy", "forgot to buy"))

    def test_shortening_cannot_break_a_noun_phrase_or_parallel_complement(self):
        for answer in (
            "What I wanted to do was not to disturb anyone.",
            "What I want to do is a bit more complicated than that.",
            "I make a visit to see my grandmother.",
            "The one thing we can do is to keep trying.",
            "I have the ability to read but not to write.",
            "They have the ability to cook and also to teach.",
            "We have a preference for tea rather than for coffee.",
            "We engage in speaking practice sessions.",
            "We check the availability of seating on the train.",
            "I was under the impression that shop was closed.",
            "It would be of great assistance to have more help.",
            "I came two days following the cancellation of the flight to London.",
        ):
            with self.subTest(answer=answer):
                self.assertEqual(reduce_wordiness(answer), answer)
                self.assertEqual(reduce_wordiness(answer, "An unsafe simplification."), answer)
                # One applicable reduction plus a second, inapplicable one
                # must not trigger a rewrite after an explicit clean verdict.
                self.assertIsNone(optional_simplification(answer + " I became a member of a group."))

    def test_a_retirement_plan_does_not_become_a_memory(self):
        plan = "I would like to travel shortly after my retirement."
        memory = "I joined the group shortly after my retirement."
        for proposed in ("I hope to travel next week.", "I'd like to travel soon after I retire."):
            self.assertNotIn("retired", select_natural(plan, proposed, None, "text")[0] or "")
        self.assertIsNotNone(rewrite_guard_reason(plan, plan.replace("my retirement", "I retired")))
        self.assertEqual(reduce_wordiness(memory), "I joined the group shortly after I retired.")

    def test_an_inflection_can_change_the_intended_action(self):
        for original, altered in (
            ("I stopped to take photos.", "I stopped taking photos."),
            ("I remember calling him.", "I remember to call him."),
            ("We try to travel by train.", "We try travelling by train."),
            ("I would love to work outside.", "I would love working outside."),
            ("I share a flat with a friend.", "I share a flat with friends."),
            ("I like the items of furniture.", "I like the piece of furniture."),
            ("I still live in the flat my parents bought last spring.",
             "I still lived in the flat my parents bought last spring."),
            ("They asked us which animal was the fastest.", "They asked us which animal the fastest was."),
            ("She asks us which song is the best.", "She asks us which song the best is."),
        ):
            with self.subTest(original=original):
                self.assertFalse(supported_pair(original, original, altered))
                self.assertIsNotNone(rewrite_guard_reason(original, altered))
                self.assertNotEqual(select_natural(original, altered, None, "audio")[0], altered)

    def test_equivalent_forms_of_preference_are_never_red(self):
        for verb in ("love", "like", "prefer", "hate"):
            original = f"I {verb} to read at night."
            proposed = f"I {verb} reading at night."
            self.assertFalse(supported_pair(original, original, proposed))
            self.assertFalse(supported_pair(proposed, proposed, original))
        self.assertTrue(supported_pair("She stop playing at five.", "She stop", "She stops"))

    def test_repeated_formal_phrases_keep_each_speaker_and_object(self):
        answer = "I have a preference for coffee. They have a preference for tea."
        self.assertEqual(select_natural(answer, "We all love coffee.", None, "text")[0],
                         "I prefer coffee. They prefer tea.")

    def test_spoken_style_keeps_people_frequency_and_time(self):
        for original, spoken, changed in (
            ("We engage in guitar practice on a regular basis.", "We practise guitar regularly.",
             "We practise guitar every day."),
            ("I was employed by a bank in May.", "I worked for a bank in May.",
             "I worked for a bank in March."),
            ("They get up at the same time on Sundays as they get up during the week.",
             "They get up at the same time on Sundays as they do during the week.",
             "They get up at the same time on Sundays as I do during the week."),
            ("I received a partial refund within two weeks.", "I got a partial refund within two weeks.",
             "I got a full refund within two weeks."),
        ):
            with self.subTest(original=original):
                self.assertEqual(select_natural(original, spoken, None, "text")[0], spoken)
                self.assertFalse(supported_pair(original, original, spoken))
                self.assertIsNotNone(rewrite_guard_reason(original, changed))
                self.assertNotEqual(select_natural(original, changed, None, "text")[0], changed)
        self.assertIsNone(select_natural("I engage in legal practice.", "I practise guitar.", None, "text")[0])

    def test_alternative_only_preserves_independently_supported_speech(self):
        answer = "I attempted to call my uncle. I had the opportunity to visit him in June."
        minimal = answer.replace("attempted", "tried")
        proposed = "I tried to call my aunt. I got the chance to visit her in June."
        self.assertEqual(select_natural(answer, proposed, minimal, "text")[0],
                         "I tried to call my uncle. I got the chance to visit him in June.")

    def test_phrase_fallback_does_not_split_parallel_complements_or_result_clauses(self):
        for original, proposal in (
            ("I have the ability to swim and to dive.", "I can swim, dive and surf."),
            ("I give priority to my family and to my health.", "My health and my family come first."),
            ("I continue to use the site and to share advice.", "I still share advice and use the site."),
            ("I use it for the purpose of improving my English and meeting new people.",
             "I use it to improve my English and make new friends."),
            ("I derive so much enjoyment from painting that I lose track of time.",
             "I enjoy painting so much that I forget the time."),
            ("I am looking at present trends in music.", "I'm following music trends right now."),
        ):
            with self.subTest(original=original):
                self.assertIsNone(select_natural(original, proposal, None, "text")[0])

    def test_number_and_degree_survive_a_style_suggestion(self):
        for original, proposal in (
            ("I have a younger sister.", "I have younger sisters."),
            ("There is a bus stop in close proximity to my flat.", "There are bus stops near my flat."),
            ("I work from home due to the fact that I have a young baby.",
             "I work from home because I have young babies."),
            ("I was so tired that I stayed home instead.", "I was tired. I stayed home instead."),
        ):
            with self.subTest(original=original):
                self.assertIsNotNone(rewrite_guard_reason(original, proposal))
                self.assertNotEqual(select_natural(original, proposal, None, "text")[0], proposal)
                self.assertFalse(supported_pair(original, original, proposal))

    def test_two_valid_purpose_clauses_can_describe_the_same_fix(self):
        for verb, gerund in (("listen", "listening"), ("write", "writing"), ("plan", "planning")):
            with self.subTest(verb=verb):
                answer = f"I use it for {verb} every morning."
                fixed = answer.replace(f"for {verb}", f"for {gerund}")
                alternative = answer.replace("for ", "to ")
                self.assertEqual(select_natural(answer, alternative, None, "text", baseline=fixed)[0], fixed)
                wrong = alternative.replace("morning", "weekend")
                self.assertIsNone(select_natural(answer, wrong, None, "text", baseline=fixed)[0])

    def test_a_regional_variant_alone_does_not_warrant_an_upgrade(self):
        self.assertIsNone(select_natural("It depends how busy we are.", "It depends on how busy we are.",
                                         None, "text")[0])
        self.assertFalse(supported_pair("It depends how busy we are.", "depends how", "depends on how"))
        self.assertTrue(supported_pair("It depends the weather.", "depends the weather", "depends on the weather"))

    def test_local_style_simplification_keeps_the_actors_time_and_conditions(self):
        for original, unsafe, expected in (
            ("We had originally intended to meet on Monday.",
             "We planned to meet on Friday.", "We had originally planned to meet on Monday."),
            ("There was insufficient time for a second game.",
             "There wasn't enough money for a second game.", "There wasn't enough time for a second game."),
            ("I purchased the tickets for my parents. I continue to visit them in March.",
             "I bought the tickets with my parents. I visit them in May.",
             "I bought the tickets for my parents. I still visit them in March."),
            ("I have a preference for tea, primarily due to the fact that it's cheap.",
             "I prefer tea because it's delicious.", "I prefer tea, mainly because it's cheap."),
        ):
            with self.subTest(original=original):
                self.assertIsNotNone(rewrite_guard_reason(original, unsafe))
                self.assertEqual(select_natural(original, unsafe, None, "text")[0], expected)
                self.assertFalse(supported_pair(original, original, expected))
                self.assertIsNone(select_natural(original, None, None, "text")[0])

    def test_adjacent_and_missing_words_must_all_be_repaired(self):
        for original, complete, partial in (
            ("She go in Monday. They go in April.", "She goes on Monday. They go in April.",
             "She goes in Monday. They go in April."),
            ("She walk. They bought bike.", "She walks. They bought a bike.",
             "She walks. They bought bike."),
        ):
            with self.subTest(original=original):
                self.assertIsNone(select_natural(original, partial, None, "text", baseline=complete)[0])
                self.assertEqual(select_natural(original, partial, complete, "text", baseline=complete)[0], complete)

    def test_spoken_sentence_can_survive_a_different_sentence_being_unsafe(self):
        original = "I have a tendency to drive to work. My brother walk there."
        complete = original.replace("brother walk", "brother walks")
        expected = "I tend to drive to work. My brother walks there."
        for second in ("My sister walks there.", "My brother walk there.", "My brother never walks there."):
            with self.subTest(second=second):
                proposal = "I tend to drive to work. " + second
                self.assertIsNone(select_natural(original, proposal, None, "text", baseline=complete)[0])
                self.assertEqual(select_natural(original, proposal, complete, "text", baseline=complete)[:2],
                                 (expected, "sentence_fallback"))

    def test_recovery_keeps_frequency_preference_and_traveller(self):
        for original, proposed, expected in (
            ("In my leisure time, I have a preference for rowing on a weekly basis.",
             "In my free time, I love rowing once a week.", "In my free time, I prefer rowing every week."),
            ("The amount of time it takes her to drive home is approximately ten minutes.",
             "It's a ten-minute drive home.", "It takes her about ten minutes to drive home."),
        ):
            with self.subTest(original=original):
                self.assertIsNotNone(rewrite_guard_reason(original, proposed))
                self.assertEqual(select_natural(original, proposed, None, "text")[:2], (expected, "phrase_fallback"))
                self.assertFalse(supported_pair(original, original, expected))
        self.assertIsNone(select_natural("She photographs boats.", "She takes photos of cars.", None, "text")[0])

    def test_restore_omitted_destination_only_if_every_other_word_is_verified(self):
        original = "We go there in nine. He come with us."
        verified = "We go there at nine. He comes with us."
        proposal = verified.replace(" there", "")
        self.assertEqual(select_natural(original, proposal, None, "text", baseline=verified)[0], verified)
        for changed in ("around nine", "at noon"):
            self.assertIsNone(select_natural(original, proposal.replace("at nine", changed), None, "text",
                                             baseline=verified)[0])

    def test_only_the_same_destination_can_be_replaced_with_there(self):
        original = ("There is a park in close proximity to our flat. "
                    "The time it takes us to walk to the park is approximately six minutes.")
        expected = "There is a park near our flat. It takes us about six minutes to walk there."
        self.assertEqual(select_natural(original, "It's a six-minute walk.", None, "text")[0], expected)
        for other in (original.replace("to the park", "to the school"), original.replace("takes us", "takes her"),
                      original.replace("approximately ", ""), original.replace("to walk", "to cycle")):
            with self.subTest(other=other):
                self.assertIsNotNone(rewrite_guard_reason(other, expected))

    def test_long_answer_alternatives_pass_all_other_checks(self):
        original = "I talk every day. My sister go to school."
        complete = original.replace("go to", "goes to")
        proposed = complete.replace("talk", "speak")
        self.assertIsNone(select_natural(original, proposed, None, "text", baseline=complete)[0])

        def choose(candidate):
            return select_natural(original, candidate, None, "text", baseline=complete, allow_local_paraphrase=True)[0]

        self.assertEqual(choose(proposed), proposed)
        self.assertIsNone(choose(proposed.replace("goes", "go")))
        self.assertIsNone(choose(proposed.replace("sister", "brother")))
        self.assertIsNone(choose(proposed + " ALREADY_NATURAL"))

    def test_spoken_alternatives_keep_scope_and_modality(self):
        for original, proposed, wrong in (
            ("The introduction of a tram could result in a reduction in waiting time for travellers.",
             "Introducing a tram could reduce travellers’ waiting time.",
             "Introducing a tram will reduce travellers’ waiting time."),
            ("I play the guitar for the purpose of relaxing.", "I play the guitar to relax.",
             "I play the guitar because I relax."),
            ("I visit my aunt two times a week.", "I visit my aunt twice a week.", "I visit my aunt once a week."),
        ):
            with self.subTest(original=original):
                self.assertEqual(select_natural(original, proposed, None, "text")[0], proposed)
                self.assertIsNotNone(rewrite_guard_reason(original, wrong))
        self.assertIsNotNone(rewrite_guard_reason("I was late. I missed the train.", "I was late, so I missed the train."))
        self.assertIsNotNone(rewrite_guard_reason("I moved from 杭州 to 成都.", "I moved from 成都 to 杭州."))

    def test_light_verb_changes_keep_the_activity_and_are_not_mistakes(self):
        original = "In the evenings, I usually engage in a short walk around the lake after dinner."
        for verb in ("go for", "take"):
            proposed = original.replace("engage in", verb)
            with self.subTest(verb=verb):
                self.assertEqual(select_natural(original, proposed, None, "text")[0], proposed)
                self.assertFalse(supported_pair(original, original, proposed))
                for old, new in (("usually", "always"), ("short", "long"), ("walk", "swim"), ("after", "before")):
                    self.assertIsNotNone(rewrite_guard_reason(original, proposed.replace(old, new)))
