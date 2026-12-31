"""Synthetic recordings and delayed workers only. No network or model downloads."""

import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from backend import ai_provider, audio_services as audio, local_transcription as local
from backend.core import config, inflight
from backend.routes import audio as routes
from backend.schemas import TTSRequest


class TranscriptionTests(unittest.TestCase):
    def setUp(self):
        state = patch.multiple(audio, _stt_retry_at=None, _stt_failures=0)
        state.start()
        self.addCleanup(state.stop)
        channel = patch.multiple(config, STT_BASE_URL="", STT_API_KEY="", STT_REMOTE_FIRST=True)
        channel.start()
        self.addCleanup(channel.stop)

    def test_dedicated_speech_provider_never_borrows_chat_credentials(self):
        with (
            patch.multiple(ai_provider, _STT_CLIENT=None, _CLIENT=None, API_KEY="chat", BASE_URL="chat-url"),
            patch.object(ai_provider, "_new_client", side_effect=[object(), object()]) as create,
        ):
            chat = ai_provider.get_client()
            self.assertIs(ai_provider.get_client(transcription=True), chat)
            for key, base in (
                ("speech", ""), ("", "https://voice.example/v1"), ("speech", "voice.example"),
                ("speech", "http://voice.example"), ("speech", "https://name@voice.example"),
                ("speech", "https://voice.example:bad"), ("speech", "https://voice.example?a=1"),
                ("speech", "https://[broken"), ("bad\nkey", "https://voice.example"),
            ):
                with patch.multiple(config, STT_API_KEY=key, STT_BASE_URL=base):
                    self.assertFalse(config.remote_stt_configured())
                    with self.assertRaises(RuntimeError):
                        ai_provider.get_client(transcription=True)
                    self.assertEqual(create.call_count, 1)
            with patch.multiple(config, STT_API_KEY="speech", STT_BASE_URL="http://127.0.0.1:9001/v1"):
                self.assertTrue(config.remote_stt_configured())
            with patch.multiple(config, STT_API_KEY="speech", STT_BASE_URL="https://voice.example/v1"):
                voice = ai_provider.get_client(transcription=True)
                create.assert_called_with("speech", "https://voice.example/v1")
                self.assertIsNot(voice, chat)
                self.assertIs(ai_provider.get_client(transcription=True), voice)
                self.assertIs(ai_provider.get_client(), chat)
                self.assertEqual(create.call_count, 2)

    def test_local_first_no_probes_or_uploads_for_good_quiet_invalid_or_busy_audio(self):
        with (
            patch.multiple(config, API_KEY="test", LOCAL_WHISPER_DIR="fixture", STT_REMOTE_FIRST=False),
            patch.object(audio, "_remote_transcript") as remote,
            patch.object(audio, "transcribe_locally", side_effect=lambda data, _: data.hex()) as recognise,
            ThreadPoolExecutor(5) as pool,
        ):
            clips = [bytes([i]) for i in range(5)]
            self.assertEqual(list(pool.map(audio.transcribe_audio, clips)), [c.hex() for c in clips])
            recognise.side_effect = ["", local.RecordingTooLong(), ValueError(), TimeoutError()]
            self.assertEqual(audio.transcribe_audio(b"silent"), "")
            for error in (local.RecordingTooLong, ValueError, TimeoutError):
                with self.assertRaises(error):
                    audio.transcribe_audio(b"clip")
            self.assertEqual(recognise.call_count, 9)
            remote.assert_not_called()
            self.assertIsNone(audio._stt_retry_at)

    def test_local_first_missing_installation_falls_back_once_and_respects_cooldown(self):
        unavailable = RuntimeError()
        unavailable.status_code = 503
        with (
            patch.multiple(config, API_KEY="test", LOCAL_WHISPER_DIR="fixture", STT_REMOTE_FIRST=False),
            patch.object(local, "_decode", return_value=SimpleNamespace(size=3, any=lambda: True)),
            patch.object(local, "local_model", side_effect=FileNotFoundError()) as load,
            patch.object(audio, "_remote_transcript", side_effect=["ok", "", unavailable]) as remote,
            patch.object(audio.logger, "warning"),
        ):
            self.assertEqual(audio.transcribe_audio(b"one"), "ok")
            self.assertEqual(audio.transcribe_audio(b"two"), "")
            with self.assertRaises(audio.Busy):
                audio.transcribe_audio(b"three")
            with self.assertRaises(audio.Busy):
                audio.transcribe_audio(b"four")
            self.assertEqual(load.call_count, 4)
            self.assertEqual(remote.call_count, 3)
            self.assertGreater(audio._stt_retry_at, time.monotonic())
            self.assertFalse(audio._stt_recovery.locked())

    def test_dedicated_stt_has_priority_and_incomplete_pair_stays_local(self):
        with (
            patch.multiple(config, API_KEY="test", LOCAL_WHISPER_DIR="fixture", STT_REMOTE_FIRST=False,
                           STT_BASE_URL="https://speech.example/v1", STT_API_KEY="speech"),
            patch.object(audio, "_remote_transcript", return_value="dedicated") as remote,
            patch.object(audio, "transcribe_locally", return_value="local") as recognise,
        ):
            self.assertEqual(audio.transcribe_audio(b"one"), "dedicated")
            with patch.object(config, "STT_API_KEY", ""):
                self.assertEqual(audio.transcribe_audio(b"two"), "local")
            remote.assert_called_once_with(b"one", "audio/wav")
            recognise.assert_called_once_with(b"two", "fixture")

    def test_cold_probe_does_not_block_another_recording(self):
        entered, release = Event(), Event()

        def probe(*_):
            entered.set()
            self.assertTrue(release.wait(3))
            return "first"

        with (
            patch.multiple(config, API_KEY="test", LOCAL_WHISPER_DIR="fixture"),
            patch.object(audio, "_remote_transcript", side_effect=probe) as remote,
            patch.object(audio, "transcribe_locally", return_value="second") as fallback,
            ThreadPoolExecutor(2) as pool,
        ):
            first = pool.submit(audio.transcribe_audio, b"first")
            try:
                self.assertTrue(entered.wait(2))
                other = pool.submit(audio.transcribe_audio, b"second")
                self.assertEqual(other.result(timeout=1), "second")
                fallback.assert_called_once_with(b"second", "fixture")
                remote.assert_called_once()
            finally:
                release.set()
            self.assertEqual(first.result(), "first")
            self.assertEqual(audio.transcribe_audio(b"more"), "first")
            self.assertEqual(remote.call_count, 2)

    def test_long_outage_backs_off_once_per_window_and_resets_after_success(self):
        with patch.object(audio.time, "monotonic", return_value=1000) as now:
            for delay in (120, 240, 480, 900, 900):
                audio._remote_failed()
                expected = now.return_value + delay
                self.assertEqual(audio._stt_retry_at, expected)
                audio._remote_failed()
                self.assertEqual(audio._stt_retry_at, expected)
                now.return_value = expected + 1
            audio._remote_ready()
            self.assertEqual((audio._stt_retry_at, audio._stt_failures), (0, 0))
            audio._remote_failed()
            self.assertEqual(audio._stt_retry_at, now.return_value + 120)

    def test_late_success_and_bad_upload_cannot_cancel_a_new_outage(self):
        entered, release = Event(), Event()

        def remote(data, _mime):
            if data == b"older":
                entered.set()
                self.assertTrue(release.wait(3))
                return "done"
            raise TimeoutError()

        with (
            patch.multiple(config, API_KEY="test", LOCAL_WHISPER_DIR="fixture"),
            patch.object(audio, "_stt_retry_at", 0.0),
            patch.object(audio, "_remote_transcript", side_effect=remote) as upstream,
            patch.object(audio, "transcribe_locally", side_effect=["local", ValueError(), "ok"]),
            patch.object(audio.logger, "warning"),
            ThreadPoolExecutor(1) as pool,
        ):
            first = pool.submit(audio.transcribe_audio, b"older")
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(audio.transcribe_audio(b"newer"), "local")
                deadline = audio._stt_retry_at
                self.assertGreater(deadline, time.monotonic())
            finally:
                release.set()
            self.assertEqual(first.result(), "done")
            with self.assertRaises(ValueError):
                audio.transcribe_audio(b"invalid")
            self.assertEqual(audio._stt_retry_at, deadline)
            self.assertEqual(audio.transcribe_audio(b"third"), "ok")
            self.assertEqual(upstream.call_count, 2)

    def test_unknown_channel_has_short_budget_only_with_a_local_alternative(self):
        with (
            patch.object(audio, "get_client") as factory,
            patch.object(audio.provider_jobs, "run", side_effect=lambda _, job, budget: job(budget)),
        ):
            options = factory.return_value.with_options
            options.return_value.audio.transcriptions.create.return_value = SimpleNamespace(text="fine")
            for directory, status, length, expected in (
                ("model", None, 8, 3), ("model", None, 300000, 10), ("model", 0.0, 8, 10), ("", None, 8, 35),
            ):
                with patch.object(config, "LOCAL_WHISPER_DIR", directory), patch.object(audio, "_stt_retry_at", status):
                    audio._remote_transcript(b"0" * length, "audio/wav")
                    factory.assert_called_with(transcription=True)
                    options.assert_called_with(timeout=expected, max_retries=0)

    def test_local_silence_skips_model_but_quiet_speech_reaches_it(self):
        samples = SimpleNamespace(size=12, any=lambda: False)
        with patch.object(local, "_decode", return_value=samples), patch.object(local, "_load_model") as load:
            self.assertEqual(local.transcribe_locally(b"sample", "fake"), "")
            load.assert_not_called()
            samples.any = lambda: True
            load.return_value.transcribe.return_value = ([SimpleNamespace(text=" quiet ")], None)
            self.assertEqual(local.transcribe_locally(b"sample", "fake"), "quiet")

    def test_unavailable_then_only_one_recovery_probe(self):
        unavailable = RuntimeError()
        unavailable.status_code = 503
        for failure in (unavailable, TimeoutError()):
            entered, resume = Event(), Event()

            def recovering(*_):
                entered.set()
                self.assertTrue(resume.wait(2))
                return "recovered"

            with (
                self.subTest(error=type(failure)),
                patch.multiple(config, LOCAL_WHISPER_DIR="fake", API_KEY="test"),
                patch.object(audio, "TRANSCRIPTION_MODEL", "test"),
                patch.object(audio, "_stt_retry_at", 0.0),
                patch.object(audio, "_remote_transcript", side_effect=failure) as remote,
                patch.object(audio, "transcribe_locally", return_value="local"),
                patch.object(audio.logger, "warning"),
                ThreadPoolExecutor(1) as pool,
            ):
                self.assertEqual(audio.transcribe_audio(b"a"), "local")
                self.assertGreater(audio._stt_retry_at, time.monotonic())
                self.assertEqual(audio.transcribe_audio(b"b"), "local")
                self.assertEqual(remote.call_count, 1)
                audio._stt_retry_at = time.monotonic() - 1
                self.assertEqual(audio.transcribe_audio(b"c"), "local")
                self.assertFalse(audio._stt_recovery.locked())
                audio._stt_retry_at = time.monotonic() - 1
                remote.side_effect = recovering
                probe = pool.submit(audio.transcribe_audio, b"d")
                try:
                    self.assertTrue(entered.wait(2))
                    with patch.object(audio, "transcribe_locally", side_effect=TimeoutError()):
                        with self.assertRaises(TimeoutError):
                            audio.transcribe_audio(b"busy")
                    self.assertNotEqual(audio._stt_retry_at, 0)
                    self.assertEqual(audio.transcribe_audio(b"e"), "local")
                    self.assertEqual(remote.call_count, 3)
                finally:
                    resume.set()
                self.assertEqual(probe.result(timeout=2), "recovered")
                self.assertEqual(audio._stt_retry_at, 0)
                self.assertFalse(audio._stt_recovery.locked())

    def test_remote_only_never_waits_for_local_cooldown(self):
        with (
            patch.object(config, "LOCAL_WHISPER_DIR", ""),
            patch.object(audio, "_stt_retry_at", time.monotonic() + 120),
            patch.object(audio, "_remote_transcript", side_effect=[TimeoutError(), "ok"]),
            patch.object(audio.logger, "warning"),
            patch.object(audio, "transcribe_locally") as fallback,
        ):
            with self.assertRaises(TimeoutError):
                audio.transcribe_audio(b"a")
            self.assertEqual(audio.transcribe_audio(b"b"), "ok")
            fallback.assert_not_called()

    def test_duplicate_transcription_shared_only_while_pending(self):
        joined = Event()

        class Pending(Future):
            def result(self, timeout=None):
                joined.set()
                return super().result(timeout=2)

        def recognise(*_):
            self.assertTrue(joined.wait(2))
            return "ok"

        args = b"synthetic", "audio/webm", "one"
        with patch.object(inflight, "Future", Pending), patch.object(
            routes, "transcribe_audio", side_effect=recognise,
        ) as worker, ThreadPoolExecutor(2) as pool:
            tasks = [pool.submit(routes._transcribe_once, *args) for _ in range(2)]
            self.assertEqual([task.result(timeout=3) for task in tasks], [("ok", None, 0)] * 2)
            worker.assert_called_once()
            routes._transcribe_once(*args)
            self.assertEqual(worker.call_count, 2)
            self.assertFalse(inflight._pending)


class PlaybackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.request = Request({"type": "http", "client": ("test", 1), "headers": []})
        self.result = audio.TTSResult(b"synthetic", "audio/mpeg", "fake")
        self.settings = patch.multiple(config, TTS_MAX_CONCURRENCY=1, TTS_MAX_CONCURRENCY_PER_SESSION=1,
                                       TTS_QUEUE_TIMEOUT_SECONDS=0.02, TTS_TIMEOUT_SECONDS=0.02,
                                       TTS_RATE_LIMIT_PER_MINUTE=0, RATE_LIMIT_PER_MINUTE=0)
        self.settings.start()
        self.addCleanup(self.settings.stop)
        routes._reset_tts_admission_state_for_tests()
        self.addCleanup(routes._reset_tts_admission_state_for_tests)

    async def test_repeat_joins_timed_out_playback_and_cancelled_queue_releases(self):
        release = Event()

        def delayed(_):
            self.assertTrue(release.wait(3))
            return self.result

        with (
            patch.object(routes, "synthesize_speech", side_effect=delayed) as synth,
            patch.object(routes, "_log_tts_failure"),
        ):
            try:
                first, _ = await routes._tts_job("one", "Hello")
                with self.assertRaises(HTTPException) as timeout:
                    await routes.tts(TTSRequest(text="Hello", session_id="one"), self.request)
                self.assertEqual(timeout.exception.status_code, 504)
                self.assertIs(first, (await routes._tts_job("two", "Hello"))[0])
                self.assertEqual((await routes._tts_job("one", "Different"))[1], "session_busy")
                queued = asyncio.create_task(routes._tts_job("two", "Different"))
                await asyncio.sleep(0)
                queued.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await queued
                with self.assertRaises(HTTPException) as busy:
                    await routes.tts(TTSRequest(text="Different", session_id="two"), self.request)
                self.assertEqual(busy.exception.status_code, 503)
                synth.assert_called_once()
            finally:
                release.set()
            self.assertEqual(await asyncio.wrap_future(first), self.result)
            second, _ = await routes._tts_job("two", "Different")
            self.assertEqual(await asyncio.wrap_future(second), self.result)
            self.assertFalse(routes.TTS_PENDING)

    def test_gateway_errors_do_not_poison_replay_cache(self):
        for body in (b"\xef\xbb\xbf \n<!DOCTYPE html><html>bad</html>", b"<html lang='en'>",
                     b' { "error": {"message": "temporary failure"}}'):
            with (
                self.subTest(body=body),
                patch.object(audio, "get_tts_provider") as provider,
                patch.dict(audio.TTS_CACHE, clear=True),
            ):
                generate = provider.return_value.synthesize
                clip = audio.TTSResult(b"ID3\x00<html>metadata", "audio/mpeg", "fake")
                pcm = audio.TTSResult(b"<html>\x00\x01", "application/octet-stream", "fake")
                generate.side_effect = [audio.TTSResult(body, "audio/mpeg", "fake"), clip, pcm]
                with self.assertRaises(audio.TTSProviderError) as failure:
                    audio.synthesize_speech("Hello")
                self.assertEqual(failure.exception.error_code, "TTS_INVALID_AUDIO")
                self.assertFalse(audio.TTS_CACHE)
                self.assertEqual(audio.synthesize_speech("Hello"), clip)
                self.assertEqual(audio.synthesize_speech("Hello"), clip)
                self.assertEqual(audio.synthesize_speech("Other"), pcm)
                self.assertEqual(generate.call_count, 3)

    async def test_failure_releases_capacity_and_empty_audio_never_enters_cache(self):
        with patch.object(routes, "synthesize_speech", side_effect=[RuntimeError(), self.result]):
            failed, _ = await routes._tts_job("one", "Hello")
            with self.assertRaises(RuntimeError):
                await asyncio.wrap_future(failed)
            again, _ = await routes._tts_job("one", "Hello")
            self.assertEqual(await asyncio.wrap_future(again), self.result)
        with patch.object(audio, "get_tts_provider") as provider, patch.dict(audio.TTS_CACHE, clear=True):
            generate = provider.return_value.synthesize
            generate.side_effect = [audio.TTSResult(b"", "audio/mpeg", "fake"), self.result]
            with self.assertRaises(audio.TTSProviderError):
                audio.synthesize_speech("Hello")
            self.assertFalse(audio.TTS_CACHE)
            self.assertEqual(audio.synthesize_speech("Hello"), self.result)
            self.assertEqual(audio.synthesize_speech("Hello"), self.result)
            self.assertEqual(generate.call_count, 2)
