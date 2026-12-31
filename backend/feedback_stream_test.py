"""Offline tests of provider streaming, early correction gates and the wire contract."""

import asyncio
from contextlib import closing
import json
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from . import ai_provider as provider
from .core import config
from .core.scheduler import Scheduler
from .engine import start_session
from .feedback_preview import preview_observer
from .routes.answer import _stream_answer
from .schemas import AnswerRequest


ANSWER = "My friend bought two ticket for the concert."
PREFIX = (
    "COVERAGE: direct\nCONTENT_TIP: NONE\n"
    'CORRECTION: Change "two ticket" to "two tickets".\n'
    "WHY: Use a plural noun.\n"
    'ERROR_PAIRS: [["two ticket","two tickets"]]\n'
)
NATURAL = "My friend bought two tickets for the concert."
REVIEW = PREFIX + f"EXPRESSION_TIP: NONE\nUPGRADED_ANSWER: {NATURAL}\nMINIMAL_REWRITE: NONE"
FOCUSED = REVIEW + "\nANSWER_KIND: relevant\nGROUNDED: YES"


def submission(part="part1", answer=ANSWER, source="text"):
    session = start_session(practice_type=part, practice_mode=True, answer_expansion_mode=True)
    return AnswerRequest(session=session, answer=answer, source=source)


def chunk(text=None, reason=None):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=reason)])


def completion(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


def fake_client():
    client = MagicMock()
    client.with_options.return_value = client
    return client


class ProviderTests(unittest.TestCase):
    def test_provider_preserves_text_and_options_and_only_publishes_whole_lines(self):
        client = fake_client()
        closed = Event()

        def generate():
            try:
                yield SimpleNamespace(choices=[])
                yield chunk()
                yield chunk("COVER")
                yield chunk("AGE: direct\nCORRE")
                yield chunk("CTION: NONE\nUPGRADED_")
                yield chunk("ANSWER: It’s time.\n")
                yield chunk("Done.", "stop")
            finally:
                closed.set()

        inputs = [{"role": "user", "content": "fixture"}]
        request = client.chat.completions.create
        request.return_value = closing(generate())
        seen = []

        def observe(prefix):
            seen.append(prefix)
            return len(seen) == 2

        with patch.object(provider, "get_client", return_value=client):
            text = provider.call_model(inputs, operation="feedback", on_prefix=observe)
        self.assertEqual(text, "COVERAGE: direct\nCORRECTION: NONE\nUPGRADED_ANSWER: It’s time.\nDone.")
        self.assertEqual(seen, ["COVERAGE: direct", "COVERAGE: direct\nCORRECTION: NONE"])
        self.assertTrue(closed.is_set())
        client.with_options.assert_called_once_with(max_retries=0)
        self.assertEqual(set(request.call_args.kwargs), {"model", "messages", "stream", "timeout"})
        self.assertIs(request.call_args.kwargs["messages"], inputs)
        self.assertTrue(request.call_args.kwargs["stream"])

    def test_benchmark_replays_the_same_review_in_both_modes(self):
        from .feedback_benchmark import review

        case = dict(id="fixture", phase="part1", source="text", question="What did your friend buy?",
                    answer=ANSWER, expect="fix", error="two ticket")
        client = fake_client()
        request = client.chat.completions.create
        request.side_effect = [completion(FOCUSED), closing(iterable([
            chunk(PREFIX), chunk(FOCUSED[len(PREFIX):], "stop")
        ]))]
        with patch.object(provider, "get_client", return_value=client):
            plain, stream = review(case), review(case, stream=True)
        self.assertFalse(plain["received_prefix"])
        self.assertTrue(stream["received_prefix"])
        self.assertEqual(plain["feedback"], stream["feedback"])
        self.assertEqual(plain["feedback"]["natural_version"], NATURAL)
        self.assertEqual(request.call_args_list[0].kwargs["messages"], request.call_args_list[1].kwargs["messages"])

    def test_non_progressive_and_other_operations_stay_non_streaming(self):
        client = fake_client()
        request = client.chat.completions.create
        request.return_value = completion(" Normal response ")
        with patch.object(provider, "get_client", return_value=client):
            for operation in ("feedback", "report", "part3_followup", "retake", "question_rephrase"):
                observe = None if operation == "feedback" else self.fail
                result = provider.call_model([], operation=operation, on_prefix=observe)
                self.assertEqual(result, "Normal response")
                self.assertNotIn("stream", request.call_args.kwargs)

    def test_no_second_completion_after_disconnect_truncation_or_empty_response(self):
        def disconnected():
            yield chunk(PREFIX)
            raise ConnectionError

        for stream in (iter([chunk(PREFIX)]), iter([chunk(REVIEW, "length")]), iter([chunk(None, "stop")]),
                       iter([chunk(REVIEW, "content_filter")]), disconnected()):
            client = fake_client()
            request = client.chat.completions.create
            request.return_value.__enter__.return_value = stream
            with patch.object(provider, "get_client", return_value=client), self.assertRaises(
                    (provider.IncompleteFeedback, ConnectionError)):
                provider.call_model([], operation="feedback", on_prefix=lambda prefix: False)
            request.assert_called_once()
            request.return_value.__exit__.assert_called_once()

    def test_only_explicit_unsupported_stream_rejections_fall_back(self):
        # The last case deliberately pauses chat admission. Give it a private window.
        gate = Scheduler(2, 1, 1)
        self.addCleanup(gate.close)
        self.enterContext(patch.object(provider, "provider_jobs", gate))
        for code, param, retry in ((400, "stream", True), (400, "model", False), (429, "stream", False)):
            exc = RuntimeError()
            exc.status_code = code
            exc.body = {"param": param, "code": "unsupported_parameter"}
            client = fake_client()
            request = client.chat.completions.create
            request.side_effect = [exc, completion(REVIEW)]
            with patch.object(provider, "get_client", return_value=client):
                if retry:
                    self.assertEqual(provider.call_model([], operation="feedback", on_prefix=self.fail), REVIEW)
                    self.assertEqual(request.call_count, 2)
                    self.assertNotIn("stream", request.call_args.kwargs)
                    self.assertLessEqual(request.call_args.kwargs["timeout"], 60)
                else:
                    with self.assertRaises(RuntimeError):
                        provider.call_model([], operation="feedback", on_prefix=self.fail)
                    request.assert_called_once()

    def test_unsupported_upstream_or_other_parameters_are_not_stream_errors(self):
        exc = RuntimeError()
        exc.status_code = 400
        for message, expected in (("Unsupported upstream", False), ("Streaming is not supported", True)):
            exc.body = {"error": {"message": message}}
            self.assertEqual(provider._stream_unsupported(exc), expected)
        exc.body = {"param": "temperature", "message": "Unsupported temperature on stream"}
        self.assertFalse(provider._stream_unsupported(exc))

    def test_stream_deadline_and_broken_observer(self):
        with self.assertRaises(TimeoutError):
            provider._read_feedback(closing(iterable([chunk(PREFIX)])), self.fail, 0)
        data = [chunk(PREFIX), chunk(REVIEW[len(PREFIX):], "stop")]
        with self.assertLogs(provider.logger, level="WARNING") as logs:
            result = provider._read_feedback(closing(iterable(data)), lambda _: 1 / 0, float("inf"))
        self.assertEqual(result, REVIEW)
        self.assertNotIn("ticket", str(logs.output))


def iterable(items):
    yield from items


@patch.object(config, "FEEDBACK_STREAMING", True)
class ProgressiveTests(unittest.TestCase):
    def test_part1_waits_for_the_answer_kind_and_does_not_publish_a_rewrite(self):
        body = submission()
        seen = []
        accept = preview_observer(body, ANSWER, seen.append)
        self.assertFalse(accept(REVIEW))
        self.assertFalse(seen)
        self.assertTrue(accept(FOCUSED.split("\nGROUNDED:")[0]))
        self.assertEqual(seen[0].correction.replacement, "two tickets")
        self.assertIsNone(seen[0].natural_version)
        self.assertIsNone(seen[0].coverage)
        self.assertFalse(seen[0].edits)

    def test_reject_uncertain_unanchored_or_unsafe_previews(self):
        for answer, prefix in (
            (ANSWER, FOCUSED.replace("relevant", "off_topic")),
            (ANSWER, FOCUSED.replace("direct", "insufficient")),
            (ANSWER, FOCUSED.replace("direct", "off_topic")),
            (ANSWER, FOCUSED.replace("tickets", "taxis")),
            (ANSWER, FOCUSED.replace('tickets"]]', 'ticket"]]')),
            (ANSWER, FOCUSED.replace("two tickets", "three tickets")),
            (ANSWER, "COVERAGE: direct\n" + FOCUSED),
            (ANSWER + " Another two ticket.", FOCUSED),
            ("[inaudible] " + ANSWER, FOCUSED),
            ("I work and study.", FOCUSED.replace("two tickets", "or").replace("two ticket", "and")),
        ):
            body = submission(answer=answer, source="audio")
            seen = []
            preview_observer(body, answer, seen.append)(prefix)
            self.assertEqual(seen, [])

    def test_part3_receives_one_fix_then_full_review_then_single_turn(self):
        body = submission("part3")
        finish_review, finish_question = Event(), Event()

        def chunks():
            yield chunk(PREFIX)
            if not finish_review.wait(4):
                raise AssertionError("No preview before the complete review")
            yield chunk(REVIEW[len(PREFIX):], "stop")

        def followup(_session):
            if not finish_question.wait(4):
                raise AssertionError("Review blocked on the next question")
            return "Who else helped?", "bank"

        async def read():
            frames = _stream_answer(body, body.answer)
            try:
                first = json.loads(await anext(frames))
                self.assertTrue(first["partial"])
                self.assertNotIn("answer", first)
                self.assertIsNone(first["review"]["natural_version"])
                finish_review.set()
                review = json.loads(await anext(frames))["review"]
                self.assertEqual(review["natural_version"], NATURAL)
                finish_question.set()
                final = json.loads(await anext(frames))["answer"]
                self.assertEqual(review, final["feedback"])
                self.assertEqual(len(final["session"]["candidate_answers"]), 1)
                self.assertEqual(final["session"]["current_question"], "Who else helped?")
                with self.assertRaises(StopAsyncIteration):
                    await anext(frames)
            finally:
                finish_review.set()
                finish_question.set()
                await frames.aclose()

        client = fake_client()
        client.chat.completions.create.return_value = closing(chunks())
        with patch.object(provider, "get_client", return_value=client), patch(
                "backend.exam_flow_service.generate_next_part3_question_with_source", side_effect=followup) as ask:
            asyncio.run(read())
        client.chat.completions.create.assert_called_once()
        ask.assert_called_once()

    def test_interrupted_stream_without_local_hint_never_advances(self):
        async def run(body):
            return [json.loads(line) async for line in _stream_answer(body, body.answer)]

        for partial in ("", FOCUSED.split("GROUNDED:")[0]):
            client = fake_client()
            client.chat.completions.create.return_value = closing(iterable([chunk(partial)]))
            with patch.object(provider, "get_client", return_value=client):
                events = asyncio.run(run(submission()))
            self.assertEqual(events[-1], {"error": "answer_failed"})
            self.assertFalse(any("answer" in event for event in events))

    def test_local_hint_and_disabled_switch_use_the_original_completion(self):
        async def read(body):
            return [json.loads(line) async for line in _stream_answer(body, body.answer)]

        for enabled, text in ((True, "She work at the library."), (False, ANSWER)):
            with patch.object(config, "FEEDBACK_STREAMING", enabled), patch(
                    "backend.feedback_service.call_model", return_value=FOCUSED) as model:
                events = asyncio.run(read(submission(answer=text)))
            self.assertEqual(model.call_args.kwargs, {"operation": "feedback"})
            self.assertIn("answer", events[-1])
            self.assertEqual(sum(e.get("partial", False) for e in events), int(enabled))


if __name__ == "__main__":
    unittest.main()
