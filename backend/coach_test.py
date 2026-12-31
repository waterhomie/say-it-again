"""Offline Coach API and evidence invariants. Uses invented messages only."""

import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from .app import app
from .core import config
from .core.rate_limit import clear_rate_limit_log


def user(text, source="typed"):
    return {"role": "user", "text": text, "source": source}


def clara(text, cue="none"):
    return {"role": "assistant", "text": text, "cue": cue}


def payload(*messages, **fields):
    return {
        "session_id": "session-private", "request_id": "request-private",
        "messages": [{**m, "id": f"turn-{i}"} for i, m in enumerate(messages, 1)],
        **fields,
    }


class CoachTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        model = patch("backend.coach_service.ai_provider.call_model")
        self.model = model.start()
        self.addCleanup(model.stop)
        clear_rate_limit_log()
        self.addCleanup(clear_rate_limit_log)

    def call(self, endpoint, body, output):
        self.model.reset_mock()
        self.model.return_value = json.dumps(output)
        response = self.client.post("/api/coach/" + endpoint, json=body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        self.assertEqual(self.model.call_count, 1)
        self.assertEqual(self.model.call_args.kwargs, {"operation": "coach_" + endpoint})
        return response.json()

    def note(self, body, quote, **fields):
        return self.call("note", body, {
            "summary": "We talked about your day.", "turn_id": 1, "quote": quote,
            "skill": "agreement", "kind": "observation", "result": "used", "context": "music", **fields,
        })

    def test_opener_is_a_single_invitation_without_the_answer(self):
        for skill, prompt in [
            ("story", "How did it end?"), ("reason", "Why do you think so?"),
            ("story", "Tell me about a surprise and how you dealt with it."),
            ("agreement", "What helps you relax?"),
        ]:
            with self.subTest(skill=skill):
                turn = self.call("turn", payload(intent="start", focus=skill), {
                    "reply": prompt, "cue": "none", "topic": "self-reported name",
                })
                self.assertEqual(turn["cue"], "none")
                self.assertTrue(turn["opener_fallback"])
                self.assertTrue(turn["release_focus"])
                self.assertNotEqual(turn["reply"], prompt)
                self.assertFalse(turn["topic"])
                self.assertIsNone(turn["candidate_id"])

    def test_learner_can_decline_corrections_even_if_model_suggests_one(self):
        text = "She walk to work."
        body = payload(user(text), conversation_only=True, focus="agreement")
        note = self.note(body, text, kind="fix", suggestion="She walks to work.",
                         result="needs_work", summary="You made a grammar mistake.")
        self.assertEqual((note["kind"], note["skill"], note["result"]), ("observation", None, "none"))
        self.assertEqual((note["quote"], note["suggestion"], note["explanation"]), (text, "", ""))
        self.assertNotIn("mistake", note["summary"])
        self.assertNotIn("focus", self.model.call_args.args[0][1]["content"])
        data = {"quote": text}
        opt_out = [user("No corrections, please."), clara("Of course."), user(text)]
        note = self.call("note", payload(*opt_out, conversation_only=True), data)
        self.assertEqual((note["turn_id"], note["skill"], note["result"]), ("turn-3", None, "none"))
        split = payload(user("She works in a bakery on Sundays. We often cook together."), conversation_only=True)
        note = self.call("note", split, {"quote": "We often cook together.", "summary": "You cook on Sundays."})
        self.assertNotIn("Sundays", note["summary"])
        for messages in [opt_out + [clara(text)], [user("Hi."), clara(text)], opt_out + [user(text)]]:
            self.assertIsNone(self.call("note", payload(*messages, conversation_only=True), data)["turn_id"])

    def test_user_owns_first_turn_and_ids_are_local(self):
        turn = self.call("turn", payload(user("I'm taking the bus."), intent="reply"), {
            "reply": "Where are you going? Is it far?", "candidate": True, "topic": "transport",
        })
        self.assertEqual(turn["reply"], "Where are you going?")
        self.assertEqual(turn["candidate_id"], "turn-1")
        self.assertEqual(turn["cue"], "other")  # No reliable cue metadata.
        self.assertTrue(turn["topic"])
        prompt = self.model.call_args.args[0]
        self.assertEqual([m["role"] for m in prompt], ["system", "user"])
        for identifier in ("session-private", "request-private", "turn-1"):
            self.assertNotIn(identifier, prompt[-1]["content"])

    def test_private_help_does_not_modify_conversation(self):
        original = payload(user("I like going to the cinema alone."))
        hint = self.call("help", {**original, "question": "不用迁就别人怎么说？"}, {
            "hint": "without worrying about what anyone else wants to watch", "cue": "none",
        })
        self.assertEqual(set(hint), {"hint", "cue"})
        self.assertEqual(hint["cue"], "other")
        self.call("turn", {**original, "intent": "reply"}, {"reply": "What do you like about that?"})
        self.assertNotIn("迁就", self.model.call_args.args[0][-1]["content"])

    def test_help_is_plain_text_for_reading_and_listening(self):
        request = payload(question="这里用 **help** 还是 helps？")
        hint = self.call("help", request, {
            "hint": "**It helps me relax.** 主语是 *it*，所以用 __helps__。", "cue": "agreement",
        })
        self.assertEqual(hint["hint"], "It helps me relax. 主语是 it，所以用 helps。")
        system, content = self.model.call_args.args[0]
        self.assertIn("short Chinese explanation", system["content"])
        self.assertIn("**help**", content["content"])
        phrase = self.call("help", request, {
            "hint": "** It helps. ** 主语是 _it_，用 ```helps```。", "cue": "agreement",
        })
        self.assertEqual(phrase["hint"], "It helps. 主语是 it，用 helps。")
        arithmetic = self.call("help", payload(question="How do I say 2 * 3 * 4?"), {
            "hint": "2 * 3 * 4 is two times three times four.", "cue": "other",
        })
        self.assertIn("2 * 3 * 4", arithmetic["hint"])

    def test_release_focus_even_if_model_misses_refusal(self):
        for text in [
            "I’d rather not get into it.", "Can we chat about plants instead?",
            "Let's move on.", "换个话题吧。",
        ]:
            turn = self.call("turn", payload(user(text), intent="reply", focus="story"), {
                "reply": "Of course.", "cue": "none", "release_focus": False,
            })
            self.assertTrue(turn["release_focus"])
            self.assertNotIn("Private aim", self.model.call_args.args[0][0]["content"])
        turn = self.call("turn", payload(user("I don't want to talk to my boss."), intent="reply", focus="story"), {
            "reply": "That can be uncomfortable.", "cue": "none", "release_focus": False,
        })
        self.assertFalse(turn["release_focus"])

    def test_conversation_allows_space_without_imposing_a_script(self):
        for messages, expect_pause in [
            ([clara("What happened?"), user("I missed the train, so I cycled home.")], True),
            ([clara("How are you?"), user("Good."), clara("Busy day?"), user("Very.")], True),
            ([clara("What are you making?"), user("Pizza.")], False),
            ([user("I finally bought a guitar and started taking lessons.")], False),
        ]:
            turn = self.call("turn", payload(*messages, intent="reply"), {
                "reply": "I'm listening.", "cue": "none",
            })
            self.assertEqual(turn["reply"], "I'm listening.")
            policy = self.model.call_args.args[0][0]["content"]
            self.assertEqual("No follow-up question" in policy, expect_pause)

    def test_direct_question_takes_priority_over_the_private_aim_and_pacing(self):
        for ending in ("?", "？"):
            body = payload(clara("What were you reading?"),
                           user("Can you explain the difference between lend and borrow" + ending),
                           intent="reply", focus="story")
            self.call("turn", body, {"reply": "You lend a book to a friend.", "cue": "none"})
            policy = self.model.call_args.args[0][0]["content"]
            self.assertIn("direct question", policy)
            self.assertNotIn("Private aim", policy)
            self.assertNotIn("You've just asked", policy)

    def test_a_change_of_subject_does_not_supply_a_reason_or_feeling(self):
        for question, text, claim in [
            ("How would you spend a free hour?", "Could we talk about cooking instead? I make dinner more often.",
             "You explained why you chose cooking."),
            ("What small pleasure have you enjoyed?", "I'd like to talk about sport. I started swimming again.",
             "You shared a small pleasure."),
        ]:
            note = self.note(payload(clara(question), user(text)), text, turn_id=2, summary=claim, skill="reason")
            self.assertEqual(note["quote"], text)
            self.assertNotEqual(note["summary"], claim)
            self.assertIsNone(note["skill"])
        text = "Could we talk about cooking? I prefer to cook because I can choose the ingredients."
        note = self.note(payload(user(text)), text, summary="You explained your preference.", skill="reason")
        self.assertEqual((note["skill"], note["result"]), ("reason", "used"))

    def test_user_owns_the_evidence_and_the_original_case_is_preserved(self):
        body = payload(clara("It helps me relax."), user("it helps me focus."))
        for quote, turn in [("It helps me relax.", 1), ("I love jazz.", 2), ("it help", 2), ("it helps", 9)]:
            with self.subTest(turn=turn, quote=quote):
                note = self.note(body, quote, turn_id=turn)
                self.assertEqual((note["turn_id"], note["quote"], note["result"]), (None, "", "none"))
        note = self.note(body, "It helps me focus.", turn_id=2)
        self.assertEqual(note["quote"], "it helps me focus.")

    def test_correction_needs_local_evidence(self):
        body = payload(user("I listen to music. It help me relax."))
        note = self.note(body, "It help me relax.", kind="fix", suggestion="It helps me relax.")
        self.assertEqual((note["kind"], note["skill"], note["result"]), ("fix", "agreement", "needs_work"))
        self.assertTrue(note["explanation"])
        for before, after in [
            ("It helps me.", "It help me."), ("I love cats.", "I love dogs."),
            ("I like taking walks.", "I enjoy taking walks."), ("I enjoy it.", "I enjoyed it."),
        ]:
            with self.subTest(before=before):
                note = self.note(payload(user(before)), before, kind="fix", suggestion=after, result="needs_work")
                self.assertNotEqual(note["kind"], "fix")
                self.assertEqual(note["result"], "none")

    def test_optional_wording_is_not_a_weakness(self):
        text = "I like taking walks."
        note = self.note(payload(user(text)), text, kind="wording", suggestion="I enjoy taking walks.", result="needs_work")
        self.assertEqual((note["kind"], note["skill"], note["result"]), ("wording", None, "none"))
        for before, after in [
            ("I sometimes go out.", "I always go out."), ("It costs £20.", "It costs £30."),
            ("I don't like tea.", "I like tea."), ("We play outside.", "I play outside."),
        ]:
            with self.subTest(before=before):
                note = self.note(payload(user(before)), before, kind="wording", suggestion=after, skill=None)
                self.assertFalse(note["suggestion"])

    def test_fragment_needs_the_whole_grammatical_context(self):
        for text, quote, wrong in [
            ("Does it help?", "it help", "it helps"),
            ("Would she come?", "she come", "she comes"),
            ("I suggest she go home.", "she go", "she goes"),
            ("I let it go.", "it go", "it goes"),
            ("I take a bus.", "take a bus", "take the bus"),
            ("I arrived on time.", "on time", "in time"),
        ]:
            with self.subTest(text=text):
                note = self.note(payload(user(text)), quote, kind="fix", suggestion=wrong, result="needs_work")
                self.assertFalse(note["suggestion"])
                self.assertEqual(note["result"], "none")

    def test_alternatives_and_quotations_are_not_transfer(self):
        for text in ["Swimming clears my head.", "I feel calmer.", "Helps me relax."]:
            self.assertEqual(self.note(payload(user(text)), text)["result"], "none")
        text = "The captions said 'it help me relax' but I said something different."
        note = self.note(payload(user(text)), "it help me relax", kind="fix", suggestion="it helps me relax")
        self.assertEqual(note["result"], "none")
        for source in ("edited", "speech"):
            note = self.note(payload(user("It help me.", source)), "It help me.", kind="fix", suggestion="It helps me.")
            self.assertEqual(note["result"], "none")

    def test_opening_has_one_aim_and_is_not_an_exercise(self):
        for skill, reply in [
            ("story", "What do you like doing on Saturdays?"),
            ("agreement", "What do you do after work, and how does it feel?"),
            ("reason", "How are you?"),
        ]:
            turn = self.call("turn", payload(intent="start", focus=skill), {"reply": reply})
            self.assertTrue(turn["opener_fallback"])
            self.assertNotEqual(turn["reply"], reply)
        invitation = "Tell me about a time your plans changed suddenly."
        turn = self.call("turn", payload(intent="start", focus="story"), {"reply": invitation})
        self.assertFalse(turn["opener_fallback"])
        self.assertEqual(turn["reply"], invitation)

    def test_focus_is_observed_in_user_quote_not_in_claras_prompt(self):
        sentence = "I go swimming because it helps me relax."
        body = payload(clara("What do you do at the weekend?"), user(sentence), focus="agreement")
        note = self.note(body, sentence, turn_id=2, result="used", skill="reason",
                         summary="You shared that you swim at the weekend.")
        self.assertEqual((note["skill"], note["result"]), ("agreement", "used"))
        self.assertNotIn("weekend", note["summary"])
        alternative = "Swimming clears my head."
        note = self.note(payload(user(alternative), focus="agreement"), alternative, skill=None, result="none")
        self.assertEqual(note["result"], "none")

    def test_effect_in_second_sentence_of_same_turn_is_still_evidence(self):
        first = "I often go swimming in the evening."
        def check(ending, cue="none"):
            body = payload(clara("How do you unwind?", cue), user(first + " " + ending), focus="agreement")
            return self.note(body, first, turn_id=2, result="none", skill=None)

        effect = "It helps me switch off."
        note = check(effect)
        self.assertEqual((note["result"], note["quote"]), ("used", first + " " + effect))
        self.assertEqual(check(effect, "agreement")["result"], "supported")
        for ending in ["Does it help?", "Swimming clears my head.", 'She said "It helps me."',
                       "Clara says it helps.", "Then I read. He works late."]:
            self.assertEqual(check(ending)["result"], "none")

    def test_asking_for_a_preference_and_asking_for_its_reason_differ(self):
        text = "I sometimes prefer the office because it's quieter."
        for question, outcome in [
            ("What do you prefer now?", "used"), ("What changed your mind?", "supported"),
            ("What’s changed your mind about it?", "supported"), ("Why do you prefer it?", "supported"),
        ]:
            body = payload(clara(question), user(text), focus="reason")
            note = self.note(body, text, turn_id=2, skill="reason", result="used")
            self.assertEqual(note["result"], outcome)

    def test_only_earlier_help_counts(self):
        text = "I swim because it helps me relax."
        for cue, turn, result in [
            ("agreement", 1, "supported"), ("other", 1, "supported"),
            ("agreement", 2, "used"), ("story", 1, "used"),
        ]:
            body = payload(user(text), user("I like it."), helps=[{"before_id": f"turn-{turn}", "cue": cue}])
            self.assertEqual(self.note(body, text)["result"], result)
        echo = payload(clara("You could say ‘It helps me relax.’"), user("it helps me relax!"))
        self.assertEqual(self.note(echo, "it helps me relax!", turn_id=2)["result"], "supported")

    def test_discourse_skills_require_evidence_and_credit_the_cue(self):
        for skill, first, cue, ending, whole in [
            ("story", "The train was late.", "What happened next?", "I called a taxi.",
             "It rained, so we took our picnic indoors."),
            ("reason", "I prefer the bus.", "Why?", "It is cheaper.", "I prefer the bus because it is cheaper."),
        ]:
            with self.subTest(skill=skill):
                assisted = payload(user(first), clara(cue), user(ending))
                self.assertEqual(self.note(assisted, ending, skill=skill, turn_id=3)["result"], "supported")
                self.assertEqual(self.note(payload(user(first)), first, skill=skill)["result"], "none")
                note = self.note(payload(user(whole), clara(cue)), whole, skill=skill)
                self.assertEqual(note["result"], "used")

    def test_history_is_not_the_models_to_claim(self):
        text = "It helps me relax."
        note = self.note(payload(user(text)), text, summary="You improved since our last lesson.", context="private-name")
        self.assertNotIn("improved", note["summary"])
        self.assertEqual(note["context"], "other")

    def test_focus_can_recover_an_exact_complete_thought(self):
        for focus, opener, answer, fragment in [
            ("story", "Tell me about a surprise.", "The bus broke down, so I walked home.", "I walked home."),
            ("reason", "Tea or coffee?", "I’d pick tea because it tastes better.", "it tastes better."),
        ]:
            with self.subTest(focus=focus):
                body = payload(clara(opener), user(answer), focus=focus)
                note = self.note(body, fragment, turn_id=2, skill=None, result="none")
                self.assertEqual((note["skill"], note["result"], note["quote"]), (focus, "used", answer))
                note = self.note(body, fragment, turn_id=2, skill=focus, result="supported")
                self.assertNotEqual(note["result"], "used")
                body["helps"] = [{"before_id": "turn-2", "cue": "other"}]
                note = self.note(body, fragment, turn_id=2, skill=None, result="none")
                self.assertEqual(note["result"], "supported")

    def test_an_invitation_alone_does_not_ask_for_the_ending(self):
        text = "It started raining during our picnic, so we moved it indoors."
        for opener, expected in [
            ("Tell me about a time your plans changed unexpectedly.", "used"),
            ("Tell me about a surprise and how you dealt with it.", "supported"),
            ("Tell me about a change and what you did next.", "supported"),
            ("How did you deal with it?", "supported"),
        ]:
            with self.subTest(opener=opener):
                body = payload(clara(opener), user(text), focus="story")
                note = self.note(body, text, turn_id=2, skill="story", result="used")
                self.assertEqual(note["result"], expected)

    def test_follow_up_cue_controls_whether_the_outcome_was_volunteered(self):
        for cue, result in [
            ("Did you find anything else to do?", "supported"),
            ("What happened afterwards?", "supported"),
            ("Oh, that’s a shame.", "used"),
        ]:
            ending = "We ended up taking a walk instead."
            body = payload(user("The park was closed."), clara(cue), user(ending), focus="story")
            note = self.note(body, ending, turn_id=3, skill=None, result="none")
            self.assertEqual((note["skill"], note["result"]), ("story", result))

    def test_a_broad_rewrite_can_yield_only_the_evidenced_verb(self):
        original = "She walk to work even when it is raining."
        candidate = "She walks to work even when it rains really hard."
        note = self.note(payload(user(original)), original, kind="fix", suggestion=candidate,
                         explanation="An unrelated difference.", result="needs_work")
        self.assertEqual((note["kind"], note["quote"], note["suggestion"]), ("fix", "She walk", "She walks"))
        self.assertNotIn("unrelated", note["explanation"])
        for text, quote in [("I suggest she walk home.", "she walk"), ("She walk home last week.", "She walk")]:
            proposed = self.note(payload(user(text)), quote, kind="fix", suggestion="She walks", result="needs_work")
            self.assertNotEqual(proposed["kind"], "fix")

    def test_a_story_citing_the_setup_can_credit_only_the_next_verified_outcome(self):
        first = "The station was closed."
        last = "We ended up taking a taxi."
        for question, result in [
            ("That must have been awkward.", "used"),
            ("What happened next?", "supported"),
            ("Would you like to talk about a different trip?", "none"),
        ]:
            body = payload(user(first), clara(question), user(last), focus="story")
            note = self.note(body, first, skill="story")
            self.assertEqual(note["result"], result)
            if result != "none":
                self.assertEqual((note["turn_id"], note["quote"]), ("turn-3", last))
        body = payload(user(first), clara("Oh dear."), user(last), focus="story",
                       helps=[{"before_id": "turn-3", "cue": "story"}])
        self.assertEqual(self.note(body, first, skill="story")["result"], "supported")

    def test_a_linking_word_alone_does_not_prove_a_skill(self):
        for focus, answer in [
            ("reason", "The train was late because of the snow."),
            ("story", "I love tea, so I drink it every morning."),
            ("story", "I was so hungry."),
            ("story", "If it snowed, we would stay home."),
        ]:
            note = self.note(payload(user(answer), focus=focus), answer, skill=None, result="none")
            self.assertEqual(note["result"], "none")

    def test_bad_requests_are_private_and_never_billed(self):
        item = user("private text")
        duplicate = payload(item, item, intent="reply")
        duplicate["messages"][1]["id"] = duplicate["messages"][0]["id"]
        for endpoint, body in [
            ("turn", duplicate), ("turn", payload(intent="reply")),
            ("turn", payload(item, intent="start")), ("turn", payload(item, intent="reply", focus="private text")),
            ("turn", payload(item, intent="reply", prior_lesson="private text")),
            ("turn", payload(clara("private text"), intent="reply")),
            ("turn", payload(*([item] * 15), intent="reply")),
            ("note", payload(clara("private text"))),
            ("note", payload(item, helps=[{"before_id": "missing", "cue": "other"}])),
            ("help", payload(item, question="  ")), ("help", payload(item, question="a" * 1001)),
        ]:
            response = self.client.post("/api/coach/" + endpoint, json=body)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("private text", response.text)
        self.model.assert_not_called()

    def test_aggregate_limits_and_rate_limit(self):
        body = payload(*([user("a" * 3500)] * 6))
        self.assertEqual(self.client.post("/api/coach/note", json=body).status_code, 413)
        clear_rate_limit_log()
        with patch.object(config, "RATE_LIMIT_PER_MINUTE", 1):
            self.call("turn", payload(intent="start"), {"reply": "How was your day?"})
            response = self.client.post("/api/coach/help", json=payload(question="One more?"))
            self.assertEqual(response.status_code, 429)
            self.assertEqual(self.model.call_count, 1)

    def test_failure_is_retryable_and_never_contains_private_output(self):
        body = payload(intent="start")
        self.model.side_effect = [TimeoutError("private detail"), '{"private detail":true}', "bad: private detail",
                                  '{"reply":"What do you do on Sundays?"}']
        for status in [503, 503, 503, 200]:
            response = self.client.post("/api/coach/turn", json=body)
            self.assertEqual(response.status_code, status)
            self.assertNotIn("private detail", response.text)


if __name__ == "__main__":
    unittest.main()
