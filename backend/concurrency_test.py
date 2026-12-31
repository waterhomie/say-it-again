"""Deterministic contention, overload and recovery checks. No network or credentials."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier, BoundedSemaphore, Event, Lock
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException, Response
from fastapi.testclient import TestClient
import httpx

from . import ai_provider, audio_services
from .app import app
from .concurrency_benchmark import payload
from .core import config, rate_limit
from .core.overload import RequestCapacity
from .core.scheduler import Busy, Scheduler
from .routes import audio


def until(condition):
    end = time.monotonic() + 3
    while not condition():
        if time.monotonic() >= end:
            raise AssertionError("Worker did not reach the expected state")
        time.sleep(.003)


class SchedulerTests(unittest.TestCase):
    def start_pool(self, limit=1, queued=10, seconds=3):
        self.gate = Scheduler(limit, queued, seconds)
        self.addCleanup(self.gate.close)
        self.workers = ThreadPoolExecutor(20)
        self.addCleanup(self.workers.shutdown)
        self.release = Event()
        self.addCleanup(self.release.set)

    def hold(self, operation="feedback"):
        entered = Event()

        def block(_budget):
            entered.set()
            self.assertTrue(self.release.wait(5))

        task = self.workers.submit(self.gate.run, operation, block, 6)
        self.assertTrue(entered.wait(2))
        return task

    def test_priority_fifo_and_remaining_time(self):
        self.start_pool()
        blocked = self.hold()
        order = []
        waiting = []
        for i, name in enumerate(["report", "feedback", "retake", "coach_turn", "transcribe"]):
            def begin(seconds, tag=name):
                order.append(tag)
                return seconds

            waiting.append(self.workers.submit(self.gate.run, name, begin, 6))
            until(lambda: self.gate.snapshot()["waiting"] == i + 1)
        self.release.set()
        blocked.result()
        for result in waiting:
            self.assertTrue(0 < result.result() < 6)
        self.assertEqual(order, ["coach_turn", "transcribe", "feedback", "retake", "report"])

    def test_live_reserve_and_no_prefetch_backlog(self):
        self.start_pool(limit=4, queued=0)
        tasks = [self.hold("report"), self.hold("coach_note")]
        with self.assertRaises(Busy):
            self.gate.run("report", self.fail, 1)
        tasks.append(self.hold())
        with self.assertRaises(Busy):
            self.gate.run("part3_followup", self.fail, 1)
        self.assertEqual(self.gate.run("coach_help", lambda _: "ok", 2), "ok")
        with self.assertRaises(Busy):
            self.gate.run("prefetch", self.fail, 1)
        self.assertEqual(self.gate.snapshot()["peak"], 4)
        self.release.set()
        for task in tasks:
            task.result()

    def test_queue_full_expiration_and_exception_recovery(self):
        self.start_pool(queued=1, seconds=.2)
        blocked = self.hold()
        waiting = self.workers.submit(self.gate.run, "feedback", self.fail, 1)
        until(lambda: self.gate.snapshot()["waiting"] == 1)
        with self.assertRaisesRegex(Busy, "queue_full"):
            self.gate.run("report", self.fail, 1)
        with self.assertRaisesRegex(Busy, "queue_timeout"):
            waiting.result(timeout=2)
        self.assertEqual(self.gate.snapshot()["waiting"], 0)
        self.release.set()
        blocked.result()
        with self.assertRaises(ZeroDivisionError):
            self.gate.run("feedback", lambda _: 1 / 0, 1)
        self.assertTrue(self.gate.run("feedback", lambda _: True, 1))

    def test_late_sdk_result_holds_its_slot_until_it_really_stops(self):
        self.start_pool(queued=0)
        entered = Event()
        def slow(_):
            entered.set()
            self.release.wait(4)
        with self.assertRaisesRegex(Busy, "upstream_timeout"):
            self.gate.run("report", slow, .12)
        self.assertTrue(entered.is_set())
        with self.assertRaisesRegex(Busy, "queue_full"):
            self.gate.run("coach_turn", self.fail, 1)
        self.release.set()
        until(lambda: self.gate.snapshot()["active"] == 0)
        self.assertTrue(self.gate.run("feedback", lambda _: True, 1))

    def test_twenty_simultaneous_calls_never_exceed_five(self):
        self.start_pool(limit=5, queued=20)
        peak = active = 0
        lock = Lock()

        def work(_):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(active, peak)
            try:
                self.assertTrue(self.release.wait(4))
            finally:
                with lock:
                    active -= 1

        jobs = [self.workers.submit(self.gate.run, name, work, 6)
                for name in ["report", "feedback", "coach_turn", "transcribe", "retake"] * 4]
        until(lambda: self.gate.snapshot()["waiting"] == 15 and peak == 5)
        self.release.set()
        for task in jobs:
            task.result()
        self.assertEqual(peak, 5)
        self.assertEqual(self.gate.snapshot()["started"], 20)
        self.assertEqual(self.gate.snapshot()["waiting"], 0)

    def test_throttled_model_releases_queued_callers_and_recovers_in_steps(self):
        self.start_pool(limit=2)
        entered = Event()

        def throttle(_):
            entered.set()
            self.assertTrue(self.release.wait(4))
            exc = RuntimeError("limited")
            exc.status_code = 429
            exc.response = httpx.Response(429, headers={"Retry-After": "17"})
            raise exc

        with patch("backend.core.scheduler.monotonic", return_value=100) as clock:
            first = self.workers.submit(self.gate.run, "feedback", throttle, 5)
            self.assertTrue(entered.wait(2))
            queued = self.workers.submit(self.gate.run, "feedback", self.fail, 5)
            until(lambda: self.gate.snapshot()["waiting"] == 1)
            self.release.set()
            with self.assertRaisesRegex(RuntimeError, "limited"):
                first.result()
            with self.assertRaises(Busy) as error:
                queued.result(timeout=2)
            self.assertEqual(error.exception.retry_after, 17)
            self.assertEqual(self.gate.snapshot()["model_limit"], 1)
            clock.return_value = 115
            with self.assertRaises(Busy) as retry:
                self.gate.run("coach_turn", self.fail, 3)
            self.assertEqual(retry.exception.retry_after, 2)
            self.assertEqual(self.gate.run("tts", lambda _: "played", 3), "played")
            self.assertEqual(self.gate.snapshot()["model_limit"], 1)
            clock.return_value = 118
            self.assertTrue(self.gate.run("feedback", lambda _: True, 3))
            self.assertEqual(self.gate.snapshot()["model_limit"], 2)

    def test_one_backoff_per_burst_and_no_chat_penalty_for_speech_failures(self):
        self.start_pool(limit=10)
        def timeout(_):
            raise TimeoutError()
        with patch("backend.core.scheduler.monotonic", return_value=100) as clock:
            for name in ("tts", "transcribe"):
                with self.assertRaises(TimeoutError):
                    self.gate.run(name, timeout, 3)
            self.assertEqual(self.gate.snapshot()["model_limit"], 10)
            for name in ("feedback", "coach_turn", "report"):
                with self.assertRaises(TimeoutError):
                    self.gate.run(name, timeout, 3)
            self.assertEqual(self.gate.snapshot()["model_limit"], 5)
            clock.return_value += 11
            for _ in range(5):
                self.gate.run("coach_turn", lambda _: True, 3)
            self.assertEqual(self.gate.snapshot()["model_limit"], 6)

    def test_speech_cannot_consume_the_only_model_recovery_slot(self):
        self.start_pool(limit=2, queued=0)
        def timeout(_):
            raise TimeoutError()

        with self.assertRaises(TimeoutError):
            self.gate.run("feedback", timeout, 3)
        self.assertEqual(self.gate.snapshot()["model_limit"], 1)
        playback = self.hold("tts")
        self.assertTrue(self.gate.run("feedback", lambda _: True, 1))
        self.release.set()
        playback.result()
        until(lambda: self.gate.snapshot()["active"] == 0)
        self.release.clear()
        recovering = self.hold("coach_turn")
        with self.assertRaisesRegex(Busy, "queue_full"):
            self.gate.run("coach_turn", self.fail, 1)
        self.release.set()
        recovering.result()
        self.assertEqual(self.gate.snapshot()["peak"], 2)


class RouteTests(unittest.TestCase):
    def setUp(self):
        rate_limit.clear_rate_limit_log()
        self.addCleanup(rate_limit.clear_rate_limit_log)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_regular_and_streaming_busy_can_be_retried(self):
        path, options = payload("answer", "fixture", 0, None)
        with patch.object(ai_provider.provider_jobs, "run", side_effect=Busy("private detail", 3)):
            response = self.client.post(path, **options)
            lines = [json.loads(line) for line in response.text.splitlines()]
            self.assertEqual(lines[-1], {"error": "busy", "retry_after": 3})
            self.assertFalse(any("answer" in event for event in lines))
            for kind in ("coach", "report", "answer"):
                url, body = payload(kind, "fixture", 0, None)
                response = self.client.post(url, json=body["json"])
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.headers["Retry-After"], "3")
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertNotIn("private", response.text)
                self.assertNotIn("session", response.json())
        from .feedback_stream_test import FOCUSED
        with patch("backend.feedback_service.call_model", return_value=FOCUSED):
            response = self.client.post(path, **options)
            final = json.loads(response.text.splitlines()[-1])["answer"]
            self.assertEqual(len(final["session"]["candidate_answers"]), 1)

    def test_provider_throttle_is_safe_bounded_and_not_automatically_retried(self):
        for code, header, delay, kind in (
            (429, "7", 7, "coach"), (503, "900", 60, "answer"), (429, "invalid", 2, "report"),
        ):
            failure = RuntimeError("private provider details")
            failure.status_code = code
            failure.response = httpx.Response(code, headers={"Retry-After": header})
            path, options = payload(kind, "overloaded", 0, None)
            gate = Scheduler(2, 1, 1)
            self.addCleanup(gate.close)
            with (self.subTest(kind=kind), patch.object(ai_provider, "provider_jobs", gate),
                  patch.object(ai_provider, "_complete", side_effect=failure) as call):
                response = self.client.post(path, **options)
                if kind == "answer":
                    self.assertEqual(json.loads(response.text.splitlines()[-1]),
                                     {"error": "busy", "retry_after": delay})
                else:
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.headers["Retry-After"], str(delay))
                self.assertNotIn("private", response.text)
                call.assert_called_once()
        with (
            patch.object(config, "LOCAL_WHISPER_DIR", ""),
            patch.object(audio_services, "_remote_transcript", side_effect=failure),
        ):
            response = self.client.post("/api/transcribe", files={"file": ("test.wav", b"0" * 2048, "audio/wav")})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.headers["Retry-After"], "2")

    def test_part3_counts_both_calls_but_mock_skips_coaching(self):
        from .feedback_stream_test import REVIEW
        from .engine import start_session
        operations = []
        def respond(_messages, operation, *_):
            operations.append(operation)
            return REVIEW if operation == "feedback" else "How could cities support public libraries?"
        with patch.object(ai_provider, "_complete", side_effect=respond):
            for practice in (True, False):
                operations.clear()
                session = start_session(practice_type="part3", practice_mode=practice)
                with patch("backend.exam_flow_service.generate_next_part3_question_with_source",
                           side_effect=lambda current: (ai_provider.call_model([], operation="part3_followup"), "dynamic")):
                    response = self.client.post("/api/answer", json={
                        "session": session.model_dump(mode="json"), "answer": "People need somewhere quiet to study.",
                    })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(operations.count("feedback"), int(practice))
                self.assertEqual(operations.count("part3_followup"), 1)

    def test_busy_stt_uses_local_without_tripping_remote_cooldown(self):
        with (
            patch.multiple(config, API_KEY="fake", LOCAL_WHISPER_DIR="mock", STT_REMOTE_FIRST=True),
            patch.object(audio_services, "_stt_retry_at", 0.0),
            patch.object(audio_services.provider_jobs, "run", side_effect=Busy("queue_full")),
            patch.object(audio_services, "transcribe_locally", return_value="ok") as local,
        ):
            response = self.client.post("/api/transcribe", files={"file": ("test.wav", b"0" * 2048, "audio/wav")})
            self.assertEqual(response.status_code, 200)
            local.assert_called_once()
            self.assertEqual(audio_services._stt_retry_at, 0.0)
            with patch.object(config, "LOCAL_WHISPER_DIR", ""):
                response = self.client.post("/api/transcribe", files={"file": ("test.wav", b"0" * 2048, "audio/wav")})
                self.assertEqual(response.status_code, 503)
                self.assertIn("Retry-After", response.headers)

    def test_only_prefetch_skipped_before_synthesis_returns_no_content(self):
        audio._reset_tts_admission_state_for_tests()
        self.addCleanup(audio._reset_tts_admission_state_for_tests)
        body = {"text": "Next question", "session_id": "preload", "prefetch": True}
        with (
            patch.multiple(config, TTS_MAX_CONCURRENCY=2, TTS_RATE_LIMIT_PER_MINUTE=1),
            patch.object(audio, "cached_speech", return_value=None),
            patch.object(audio, "synthesize_speech", side_effect=Busy("queue_full")) as speak,
        ):
            response = self.client.post("/api/tts", json=body)
            self.assertEqual(response.status_code, 204)
            self.assertEqual(response.content, b"")
            speak.assert_not_called()
            with patch.object(config, "TTS_RATE_LIMIT_PER_MINUTE", 30):
                self.assertEqual(self.client.post("/api/tts", json=body).status_code, 204)
                speak.side_effect = Busy("upstream_timeout")
                self.assertEqual(self.client.post("/api/tts", json=body).status_code, 503)
                speak.side_effect = Busy("queue_full")
                body["prefetch"] = False
                self.assertEqual(self.client.post("/api/tts", json=body).status_code, 503)

    def test_first_stt_burst_shares_status_only_and_healthy_calls_run_together(self):
        failed = RuntimeError()
        failed.status_code = 503
        samples = [bytes([i]) for i in range(5)]
        with (
            patch.multiple(config, API_KEY="fake", LOCAL_WHISPER_DIR="mock", STT_REMOTE_FIRST=True),
            patch.object(audio_services, "_stt_retry_at", None),
            patch.object(audio_services, "_remote_transcript", side_effect=failed) as remote,
            patch.object(audio_services, "transcribe_locally", side_effect=lambda b, _: b.hex()) as local,
            ThreadPoolExecutor(5) as pool,
        ):
            self.assertEqual(list(pool.map(audio_services.transcribe_audio, samples)), [b.hex() for b in samples])
            self.assertEqual(remote.call_count, 1)
            self.assertEqual(local.call_count, 5)
            audio_services._stt_retry_at = None
            all_entered = Barrier(4, timeout=3)
            def healthy(data, _):
                if data != b"probe":
                    all_entered.wait()
                return data.hex()
            remote.side_effect = healthy
            audio_services.transcribe_audio(b"probe")
            self.assertEqual(list(pool.map(audio_services.transcribe_audio, samples[:4])),
                             [b.hex() for b in samples[:4]])
            self.assertEqual(local.call_count, 5)
            self.assertFalse(audio_services._stt_recovery.locked())

    def test_same_ip_limit_is_atomic_and_retires_inactive_keys(self):
        request = SimpleNamespace(headers={}, client=None)
        def hit(_):
            try:
                rate_limit.enforce_rate_limit(request)
                return 200
            except HTTPException as exc:
                self.assertGreater(int(exc.headers["Retry-After"]), 0)
                return exc.status_code
        with patch.object(config, "RATE_LIMIT_PER_MINUTE", 5), ThreadPoolExecutor(12) as pool:
            codes = list(pool.map(hit, range(40)))
            self.assertEqual(codes.count(200), 5)
            self.assertEqual(codes.count(429), 35)
            with patch.object(rate_limit.time, "monotonic", return_value=time.monotonic() + 61):
                rate_limit.record_hit(rate_limit.REQUEST_LOG, "new", 5)
            self.assertEqual(list(rate_limit.REQUEST_LOG), ["new"])

    def test_sdk_resources_resolve_once_before_any_caller_can_see_client(self):
        accessed = set()

        class LazyResources:
            def __getattr__(self, name):
                accessed.add(name)
                return object()

        client = SimpleNamespace(chat=LazyResources(), audio=LazyResources())

        def read(_):
            self.assertIs(ai_provider.get_client(), client)
            self.assertEqual(accessed, {"completions", "transcriptions", "speech"})

        with (
            patch.multiple(ai_provider, _CLIENT=None, API_KEY="test"),
            patch("openai.OpenAI", return_value=client) as create,
            patch("httpx.Client") as connection,
            ThreadPoolExecutor(6) as pool,
        ):
            list(pool.map(read, range(12)))
            create.assert_called_once()
            connection.assert_called_once()
            limits = connection.call_args.kwargs["limits"]
            self.assertEqual(limits.keepalive_expiry, 60)
            self.assertEqual(limits.max_connections, config.AI_MAX_CONCURRENCY)
            self.assertEqual(limits.max_keepalive_connections, config.AI_MAX_CONCURRENCY)
            self.assertIs(create.call_args.kwargs["http_client"], connection.return_value)

    def test_failed_sdk_setup_releases_connection_pool(self):
        with patch("httpx.Client") as connection, patch("openai.OpenAI", side_effect=ValueError):
            with self.assertRaises(ValueError):
                ai_provider._new_client("test", "https://test.invalid")
            connection.return_value.close.assert_called_once()


class BenchmarkTests(unittest.IsolatedAsyncioTestCase):
    async def test_first_anchored_hint_does_not_make_a_failed_turn_successful(self):
        from .concurrency_benchmark import streamed_sample
        from time import perf_counter

        correction = {"quote_in_answer": True, "replacement": "sample fix"}
        preview = {"partial": True, "review": {"correction": correction}}
        for final, ok in (
            ({"error": "busy"}, False),
            ({"answer": {"session": {"session_id": "wrong"}, "feedback": {"available": True}}}, False),
            ({"answer": {"session": {"session_id": "s", "candidate_answers": ["one"]},
                         "feedback": {"available": True, "correction": correction}}}, True),
        ):
            with self.subTest(ok=ok):
                def respond(_request):
                    return httpx.Response(200, text=json.dumps(preview) + "\n" + json.dumps(final))
                async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
                    result = await streamed_sample(client, "http://local", {}, "s", perf_counter())
                self.assertEqual(result["ok"], ok)
                self.assertFalse(result["review_complete"])
                self.assertLessEqual(result["first_fix_ms"], result["ms"])
                self.assertNotIn("sample fix", str(result))

    def test_missing_feedback_is_counted_separately_from_delivery(self):
        from .concurrency_benchmark import check_answer
        review = {"available": True, "natural_version": "I have two bags."}
        turn = {"session": {"session_id": "s", "candidate_answers": ["one"]}, "feedback": review}
        self.assertTrue(check_answer(turn, "s")["ok"])
        self.assertFalse(check_answer(turn, "s")["review_complete"])
        review["correction"] = {"quote_in_answer": True, "quote": "bag", "replacement": "bags"}
        self.assertTrue(check_answer(turn, "s")["review_complete"])
        review["natural_version"] = ""
        self.assertFalse(check_answer(turn, "s")["review_complete"])

    async def test_second_coach_turn_uses_its_own_reply_and_a_new_request_id(self):
        from .concurrency_benchmark import BURST_START, sample
        chat = []
        with patch("backend.coach_service.respond") as reply:
            reply.return_value = {"reply": "Synthetic response.", "cue": "none"}
            for trial in range(2):
                row = await sample("coach", 0, BURST_START, trial, None, conversation=chat)
                self.assertTrue(row["ok"])
                self.assertNotIn("Synthetic response.", str(row))
        first, second = (call.args[0] for call in reply.call_args_list)
        self.assertEqual(first.session_id, second.session_id)
        self.assertNotEqual(first.request_id, second.request_id)
        self.assertEqual(second.messages[:2], first.messages)
        self.assertEqual(second.messages[-2].text, "Synthetic response.")
        self.assertEqual(second.messages[-1].role, "user")


class CapacityTests(unittest.IsolatedAsyncioTestCase):
    async def test_excess_requests_exit_before_provider_and_can_be_retried(self):
        from .app import create_app
        gate = Scheduler(6, 12, 3)
        self.addCleanup(gate.close)
        rate_limit.clear_rate_limit_log()
        self.addCleanup(rate_limit.clear_rate_limit_log)
        release = Event()

        def respond(*_args):
            self.assertTrue(release.wait(5))
            return '{"reply":"Tell me a little more.","cue":"none"}'

        with (
            patch.multiple(config, AI_MAX_CONCURRENCY=6, AI_MAX_QUEUED=12, RATE_LIMIT_PER_MINUTE=120),
            patch.object(ai_provider, "provider_jobs", gate),
            patch.object(ai_provider, "_complete", side_effect=respond) as provider,
        ):
            transport = httpx.ASGITransport(app=create_app())
            async with httpx.AsyncClient(transport=transport, base_url="http://local") as client:
                async def post(index):
                    path, options = payload("coach", f"burst-{index}", index % 4, None)
                    return await client.post(path, **options)

                tasks = [asyncio.create_task(post(i)) for i in range(40)]
                done = asyncio.Queue()
                for task in tasks:
                    task.add_done_callback(done.put_nowait)
                try:
                    for _ in range(22):
                        finished = await asyncio.wait_for(done.get(), 2)
                        response = finished.result()
                        self.assertEqual(response.status_code, 503)
                        self.assertEqual(response.headers["Retry-After"], "2")
                    self.assertEqual(gate.snapshot()["active"], 6)
                    self.assertEqual(gate.snapshot()["waiting"], 12)
                    self.assertEqual((await client.get("/api/health")).status_code, 200)
                finally:
                    release.set()
                    rows = await asyncio.gather(*tasks)
                self.assertEqual(sum(row.status_code == 200 for row in rows), 18)
                self.assertEqual(provider.call_count, 18)
                self.assertEqual(gate.snapshot()["waiting"], 0)
                self.assertEqual((await post(tasks.index(finished))).status_code, 200)
                self.assertEqual(provider.call_count, 19)

    async def test_full_upload_capacity_rejects_before_read_and_recovers_after_disconnect(self):
        entered = asyncio.Event()
        unblock = asyncio.Event()

        async def handle(scope, receive, send):
            if scope["method"] == "POST":
                entered.set()
                await unblock.wait()
            await Response(status_code=200)(scope, receive, send)

        limited = RequestCapacity(handle)
        limited.uploads = BoundedSemaphore(1)

        async def body():
            self.fail("Rejected uploads must not be read")
            yield b""

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=limited), base_url="http://local") as client:
            uploading = asyncio.create_task(client.post("/api/transcribe"))
            await asyncio.wait_for(entered.wait(), 2)
            try:
                response = await client.post("/api/transcribe", content=body())
                self.assertEqual(response.status_code, 503)
                self.assertIn("retry-after", response.headers)
                self.assertEqual((await client.get("/api/health")).status_code, 200)
            finally:
                uploading.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await uploading
                unblock.set()
            self.assertEqual((await client.post("/api/transcribe")).status_code, 200)

    async def test_skipped_prefetch_shared_clip_and_cache_preserve_manual_quota(self):
        audio._reset_tts_admission_state_for_tests()
        self.addCleanup(audio._reset_tts_admission_state_for_tests)
        clip = audio_services.TTSResult(b"audio", "audio/mpeg", "test")
        release = Event()

        def delayed(_text, **_kwargs):
            self.assertTrue(release.wait(3))
            return clip

        with (
            patch.multiple(config, TTS_MAX_CONCURRENCY=2, TTS_RATE_LIMIT_PER_MINUTE=2),
            patch.object(audio, "normalize_tts_provider_name", return_value="test"),
            patch.dict(audio_services.TTS_CACHE, {("test", "cached"): clip}, clear=True),
            patch.object(audio, "synthesize_speech", side_effect=delayed) as synth,
        ):
            first, _ = await audio._tts_job("one", "Question", prefetch=True)
            try:
                self.assertIs(first, (await audio._tts_job("two", "Question"))[0])
                hit, _ = await audio._tts_job("two", "cached")
                self.assertIs(hit.result(), clip)
                self.assertEqual((await audio._tts_job("two", "Later", prefetch=True))[1], "prefetch_skipped")
                second, _ = await audio._tts_job("two", "Manual")
                self.assertIsNotNone(second)
            finally:
                release.set()
                await asyncio.wrap_future(first)
            await asyncio.wrap_future(second)
            self.assertEqual((await audio._tts_job("one", "Later", prefetch=True))[1], "prefetch_skipped")
            last, _ = await audio._tts_job("one", "Manual play")
            await asyncio.wrap_future(last)
            with self.assertRaises(HTTPException) as limited:
                await audio._tts_job("one", "Too soon")
            self.assertEqual(limited.exception.status_code, 429)
            self.assertEqual(synth.call_count, 3)

    async def test_twenty_real_routes_with_delayed_providers_and_concurrent_health(self):
        from .feedback_stream_test import FOCUSED
        from .concurrency_benchmark import sample
        gate = Scheduler(5, 20, 3)
        self.addCleanup(gate.close)
        rate_limit.clear_rate_limit_log()
        self.addCleanup(rate_limit.clear_rate_limit_log)
        release = Event()

        def fake(_messages, operation, *_):
            self.assertTrue(release.wait(5))
            if operation == "report":
                return "## Skill breakdown\n- Grammar: One point to practise."
            if operation == "coach_turn":
                return '{"reply":"Tell me a little more.","cue":"none"}'
            return FOCUSED

        with patch.object(ai_provider, "provider_jobs", gate), patch.object(ai_provider, "_complete", side_effect=fake):
            tasks = [asyncio.create_task(sample(kind, i, 0, 1, None))
                     for i, kind in enumerate(["coach", "report", "answer", "answer"] * 5)]
            try:
                await asyncio.to_thread(until, lambda: gate.snapshot()["waiting"] == 15)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local") as client:
                    health = await asyncio.wait_for(client.get("/api/health"), timeout=1)
                    self.assertEqual(health.status_code, 200)
            finally:
                release.set()
                rows = await asyncio.gather(*tasks)
            self.assertTrue(all(row["ok"] for row in rows), rows)
            self.assertEqual(gate.snapshot()["peak"], 5)
            self.assertEqual(gate.snapshot()["started"], 20)
            self.assertEqual(gate.snapshot()["waiting"], 0)
