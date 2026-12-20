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

from backend import audio_services as audio, local_transcription as local
from backend.core import config, inflight
from backend.routes import audio as routes
from backend.schemas import TTSRequest


class TranscriptionTests(unittest.TestCase):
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
            self.assertEqual([task.result(timeout=3) for task in tasks], ["ok", "ok"])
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
