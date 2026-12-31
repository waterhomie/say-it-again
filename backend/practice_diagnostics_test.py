"""Synthetic offline checks for delivery, timing, diagnostics and privacy."""
from concurrent.futures import Future, ThreadPoolExecutor
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import sleep
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from . import ai_provider, local_transcription, meaning_model, telemetry_service
from .app import app
from .core import answer_retry as delivery, inflight
from .core.measurements import current, measure, recognition_source
from .core.rate_limit import clear_rate_limit_log
from .core.scheduler import Busy, Scheduler
from .feedback_stream_test import FOCUSED, submission
from .routes import answer, audio, health
from .schemas import AnswerFeedback, AnswerResponse, ChatMessage


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        delivery.purge(all_packets=True)
        self.addCleanup(delivery.purge, all_packets=True)
        self.body = submission()
        self.key = os.urandom(32)
        self.ready = AnswerResponse(
            session=self.body.session, assistant_message=ChatMessage(role="assistant", content="next"),
            spoken_text="next", model_calls=1, feedback=AnswerFeedback(coaching=True, available=True),
        )

    def run_delivery(self, work, body=None, key=None):
        return delivery.deliver_once(body or self.body, key or self.key, work)

    def test_receipt_works_across_wire_formats_but_not_for_an_intentional_new_turn(self):
        ring = []
        self.enterContext(patch.object(telemetry_service, "TELEMETRY_EVENTS", ring))
        clear_rate_limit_log()
        self.addCleanup(clear_rate_limit_log)
        headers = {"X-Submission-Id": self.key.hex()}
        packet = self.body.model_dump(mode="json")
        with TestClient(app) as client, patch.object(ai_provider, "_complete", return_value=FOCUSED) as model:
            def post(**fields):
                return client.post("/api/answer", json=packet, headers={**headers, **fields})

            self.assertEqual(post(**{"X-Submission-Id": "invalid"}).status_code, 400)
            frames = post(Accept="application/x-ndjson").text.splitlines()
            original = json.loads(frames[-1])["answer"]
            self.assertFalse(original["replayed"])
            self.assertEqual(original["model_calls"], 1)
            self.assertEqual(original["natural_proposal"], "provided")
            self.assertEqual(original["natural_selection"], "shown")
            response = post()
            self.assertNotIn(self.key.hex(), response.text)
            retry = response.json()
            self.assertTrue(retry["replayed"])
            self.assertEqual(retry["session"], original["session"])
            self.assertEqual(retry["feedback"], original["feedback"])
            self.assertEqual(retry["model_calls"], 0)
            model.assert_called_once()
            telemetry_service.record_telemetry_event("answer-server", {"kind": "generic"})
            decisions = [e for e in ring if e["event"] == "answer-server"]
            self.assertEqual(len(decisions), 1)
            details = decisions[0]["details"]
            self.assertTrue(details["correction_proposed"] and details["correction_shown"])
            self.assertEqual(details["natural_form"], "primary")
            self.assertNotIn(self.body.answer, json.dumps(ring))
            self.assertFalse(post(**{"X-Submission-Id": os.urandom(32).hex()}).json()["replayed"])
            self.assertEqual(model.call_count, 2)
            for _ in range(2):
                self.assertFalse(client.post("/api/answer", json=packet).json()["replayed"])
            self.assertEqual(model.call_count, 4)

    def test_payload_session_and_key_are_bound_and_only_ciphertext_is_kept(self):
        original = self.ready.model_copy(update={"spoken_text": self.body.answer})
        work = Mock(return_value=original)
        self.run_delivery(work)
        self.assertTrue(self.run_delivery(work).replayed)
        digest, (_, encrypted) = next(iter(delivery._packets.items()))
        for secret in (self.body.answer.encode(), self.key, self.body.session.session_id.encode()):
            self.assertNotIn(secret, digest + encrypted)
        for body in (self.body.model_copy(update={"answer": "Different."}), submission()):
            self.assertFalse(self.run_delivery(work, body=body).replayed)
        self.assertFalse(self.run_delivery(work, key=os.urandom(32)).replayed)
        self.assertEqual(work.call_count, 4)

    def test_concurrent_joiners_share_one_successful_operation(self):
        joined = Event()

        class Pending(Future):
            def result(self, timeout=None):
                joined.set()
                return super().result(timeout=3)

        def compute():
            self.assertTrue(joined.wait(2))
            sleep(.025)
            return self.ready

        work = Mock(side_effect=compute)
        with patch.object(inflight, "Future", Pending), ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(self.run_delivery, work) for _ in range(2)]
            results = [job.result(timeout=4) for job in jobs]
        work.assert_called_once()
        self.assertEqual(sum(response.model_calls for response in results), 1)
        self.assertCountEqual([response.replayed for response in results], [False, True])
        retry = next(response for response in results if response.replayed)
        self.assertGreaterEqual(retry.total_duration_ms, 20)
        self.assertEqual((retry.llm_duration_ms, retry.queue_ms), (0, 0))

    def test_busy_unavailable_oversize_and_expired_results_are_not_replayed(self):
        failed = self.ready.model_copy(update={"feedback": AnswerFeedback(coaching=True, available=False)})
        work = Mock(side_effect=[Busy("queue_full"), failed, self.ready, self.ready, self.ready])
        with self.assertRaises(Busy):
            self.run_delivery(work)
        self.assertFalse(self.run_delivery(work).feedback.available)
        with patch.object(delivery, "MAX_RESPONSE_BYTES", 1):
            self.run_delivery(work)
        self.assertFalse(delivery._packets)
        with patch.object(delivery, "monotonic", return_value=0):
            self.run_delivery(work)
            self.assertTrue(self.run_delivery(work).replayed)
        with patch.object(delivery, "monotonic", return_value=delivery.WINDOW_SECONDS):
            self.assertFalse(self.run_delivery(work).replayed)
        self.assertEqual(work.call_count, 5)
        with patch.object(delivery, "MAX_ENTRIES", 2):
            for _ in range(3):
                self.run_delivery(lambda: self.ready, key=os.urandom(32))
            self.assertEqual(len(delivery._packets), 2)


class DiagnosticsTests(unittest.TestCase):
    def test_model_clock_excludes_other_processing_and_audio(self):
        scheduler = Scheduler(1, 2, 1)
        self.addCleanup(scheduler.close)
        body = submission()
        original = answer.process_answer_detailed

        def handle(*args, **kwargs):
            sleep(0.018)
            value = original(*args, **kwargs)
            sleep(0.018)
            return value

        def model(*_):
            sleep(0.025)
            return FOCUSED

        with patch.object(ai_provider, "provider_jobs", scheduler), patch.object(
            ai_provider, "_complete", side_effect=model
        ), patch.object(answer, "process_answer_detailed", side_effect=handle):
            response = answer._process_answer(body, body.answer)
        self.assertGreaterEqual(response.llm_duration_ms, 20)
        self.assertGreaterEqual(response.total_duration_ms - response.llm_duration_ms, 30)
        self.assertEqual(response.model_calls, 1)
        self.assertIsNone(current.get())

        def transcribe(*args):
            recognition_source("local")
            return scheduler.run("transcribe", lambda _: "fixture", 3)

        with measure() as outer, patch.object(audio, "transcribe_audio", side_effect=transcribe):
            self.assertEqual(audio._transcribe_once(b"fixture", "audio/wav", "listener"), ("fixture", "local", 0))
            self.assertIsNone(outer.recognition)
            self.assertEqual(outer.model_calls, 0)
            self.assertIs(outer, current.get())

    def test_real_queue_wait_is_distinct_from_model_execution(self):
        scheduler = Scheduler(1, 2, 2)
        self.addCleanup(scheduler.close)
        entered, release = Event(), Event()

        def blocker(_):
            entered.set()
            release.wait(3)

        def queued():
            with measure() as timing:
                scheduler.run("feedback", lambda _: 1, 5)
            return timing

        with ThreadPoolExecutor(2) as pool:
            blocking = pool.submit(scheduler.run, "feedback", blocker, 5)
            self.assertTrue(entered.wait(2))
            waiting = pool.submit(queued)
            try:
                for _ in range(200):
                    if scheduler.snapshot()["waiting"]:
                        break
                    sleep(.005)
                self.assertEqual(scheduler.snapshot()["waiting"], 1)
                sleep(.025)
            finally:
                release.set()
            blocking.result(timeout=3)
            timing = waiting.result(timeout=3)
        self.assertGreaterEqual(timing.queue_seconds, .020)
        self.assertEqual(timing.model_calls, 1)

    def test_local_decoder_wait_is_counted_even_on_busy(self):
        with patch.object(local_transcription, "_inference") as slots, patch.object(
            local_transcription, "monotonic", side_effect=[5, 5.5]
        ), measure() as timing:
            slots.acquire.return_value = False
            with self.assertRaises(TimeoutError):
                local_transcription.transcribe_locally(b"fixture", "fake")
            slots.release.assert_not_called()
            self.assertEqual(timing.queue_seconds, .5)
            self.assertEqual(timing.model_calls, 0)

    def test_queue_timeout_records_wait_without_inference(self):
        scheduler = Scheduler(1, 2, 2)
        self.addCleanup(scheduler.close)
        entered, release = Event(), Event()

        def block(_):
            entered.set()
            release.wait(3)

        with ThreadPoolExecutor(1) as pool:
            running = pool.submit(scheduler.run, "feedback", block, 5)
            try:
                self.assertTrue(entered.wait(2))
                with measure() as timing, self.assertRaises(Busy):
                    scheduler.run("feedback", lambda _: self.fail("called model"), .06)
            finally:
                release.set()
            running.result(timeout=3)
        self.assertGreaterEqual(timing.queue_seconds, .020)
        self.assertEqual(timing.model_calls, 0)

    def test_summary_counts_only_safe_fields_and_excludes_replays_from_fresh_timings(self):
        record = telemetry_service.record_telemetry_event
        with patch.object(telemetry_service, "TELEMETRY_EVENTS", []):
            record("answer", {"total_duration_ms": 1800, "first_feedback_ms": 500, "llm_duration_ms": 1000,
                              "queue_ms": 0, "natural_proposal": "provided", "natural_selection": "shown",
                              "natural_display": "available", "retry": False, "kind": ["secret"],
                              "status": True, "message": "secret", "nested": {"key": "secret"},
                              "surface": "secret", "submissionId": "secret", "complete_feedback_ms": -1})
            record("answer", {"total_duration_ms": 10, "llm_duration_ms": 0, "replayed": True,
                              "natural_proposal": "provided", "retry": True})
            record("transcription", {"stt_duration_ms": 142, "recognition": "remote", "outcome": "success"})
            record("transcription", {"total_duration_ms": 600, "kind": "timeout", "outcome": "failed"})
            record("transcription", {"total_duration_ms": 100, "outcome": "cancelled"})
            record("secret", {})
            result = telemetry_service.get_telemetry_summary()
        self.assertEqual(result["total_events"], 5)
        self.assertNotIn("secret", json.dumps(result))
        item = result["by_event"]["answer"]
        self.assertEqual(item["timings"]["llm_duration_ms"]["median_ms"], 1000)
        self.assertEqual(item["timings"]["queue_ms"]["avg_ms"], 0)
        self.assertNotIn("complete_feedback_ms", item["timings"])
        self.assertNotIn("status", item["counts"])
        self.assertEqual(item["counts"]["natural_proposal"], {"provided": 1})
        stt = result["by_event"]["transcription"]
        self.assertEqual(stt["timings"]["stt_duration_ms"]["p95_ms"], 142)
        self.assertEqual(stt["counts"]["outcome"], {"success": 1, "failed": 1, "cancelled": 1})
        self.assertEqual(stt["counts"]["recognition"], {"remote": 1})

    def test_verified_model_discovery_status_and_legacy_fallback(self):
        with TemporaryDirectory() as temp, patch.dict(os.environ, LOCAL_MEANING_DIR=""):
            root = Path(temp)
            shared, legacy = root / "shared", root / "legacy"
            with patch.object(meaning_model, "SHARED_DIR", shared), patch.object(
                meaning_model, "LEGACY_DIR", legacy
            ), patch.object(meaning_model, "MODEL_DIR", shared):
                self.addCleanup(meaning_model._load.cache_clear)
                meaning_model._load.cache_clear()
                self.assertEqual(meaning_model.model_directory(), shared)
                self.assertEqual(health.runtime_diagnostics().meaning_model_status, "missing")
                for directory in (legacy, shared):
                    for name in meaning_model.FILES:
                        path = directory / name
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(b"incomplete")
                    self.assertEqual(meaning_model.model_directory(), directory)
                self.assertEqual(meaning_model.model_status(), "loading")
                meaning_model.warmup()
                self.assertEqual(meaning_model.model_status(), "unavailable")
                os.environ["LOCAL_MEANING_DIR"] = str(root / "custom")
                self.assertEqual(meaning_model.model_directory(), root / "custom")
