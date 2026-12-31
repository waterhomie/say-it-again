import { useCallback, useRef, useState } from "react";
import { sendTelemetryEvent, synthesizeSpeech } from "../api.js";
import { isLikelyIOSDevice } from "../utils/browser.js";
import { VOICE_UNAVAILABLE_MESSAGE } from "../utils/errors.js";
import { speechCacheKey } from "../utils/format.js";
import { speechChunks } from "../utils/sessionView.js";

const MAX_SPEECH_CACHE_ITEMS = 24;
const SILENT_WAV_DATA_URI =
  "data:audio/wav;base64,UklGRiQCAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQACAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==";

export function useSpeechPlayback({ audioEnabled, onErrorChange }) {
  const [pendingSpeechUrl, setPendingSpeechUrl] = useState("");
  const [speechState, setSpeechState] = useState({ text: "", status: "" });
  const speechRequestRef = useRef(0);
  const audioRef = useRef(null);
  const audioUrlRef = useRef("");
  const audioUnlockedRef = useRef(false);
  const unlockPromiseRef = useRef(null);
  const speechBlobCacheRef = useRef(new Map());
  const pendingBlobsRef = useRef(new Map());
  const pendingSpeechUrlRef = useRef("");
  const pendingRetry = useRef(null);

  const getAudioElement = useCallback(() => {
    if (!audioRef.current) {
      const audio = new Audio();
      audio.playsInline = true;
      audio.preload = "auto";
      audioRef.current = audio;
    }
    return audioRef.current;
  }, []);

  const stopCurrentAudio = useCallback(({ preserveUnlock = false } = {}) => {
    speechRequestRef.current += 1;
    setSpeechState({ text: "", status: "" });
    if (audioRef.current && !(preserveUnlock && unlockPromiseRef.current)) {
      audioRef.current.onended = null;
      audioRef.current.onerror = null;
      audioRef.current.pause();
      audioRef.current.removeAttribute("src");
      audioRef.current.load();
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
    }
    audioUrlRef.current = "";
  }, []);

  const clearPendingSpeech = useCallback(() => {
    if (pendingSpeechUrlRef.current) {
      URL.revokeObjectURL(pendingSpeechUrlRef.current);
    }
    pendingSpeechUrlRef.current = "";
    pendingRetry.current = null;
    setPendingSpeechUrl("");
  }, []);

  const unlockAudio = useCallback((manual = false) => {
    if ((!audioEnabled && !manual) || audioUnlockedRef.current || !isLikelyIOSDevice()) return;
    if (unlockPromiseRef.current) return unlockPromiseRef.current;
    const audio = getAudioElement();
    const previousMuted = audio.muted;
    const previousVolume = audio.volume;
    audio.muted = true;
    audio.volume = 0;
    audio.src = SILENT_WAV_DATA_URI;
    const unlockAttempt = audio.play();
    unlockPromiseRef.current = Promise.resolve(unlockAttempt)
      .then(() => {
        audio.pause();
        audio.currentTime = 0;
        audio.removeAttribute("src");
        audio.load();
        audio.muted = previousMuted;
        audio.volume = previousVolume;
        audioUnlockedRef.current = true;
      })
      .catch(() => {
        audio.muted = previousMuted;
        audio.volume = previousVolume;
      }).finally(() => { unlockPromiseRef.current = null; });
    return unlockPromiseRef.current;
  }, [audioEnabled, getAudioElement]);

  const playAudioUrl = useCallback(async (url, text, onComplete) => {
    const audio = getAudioElement();
    audio.pause();
    audio.src = url;
    audioUrlRef.current = url;
    audio.onended = () => {
      if (audioUrlRef.current === url) {
        URL.revokeObjectURL(url);
        audioUrlRef.current = "";
        audio.removeAttribute("src");
        audio.load();
        if (onComplete) onComplete();
        else setSpeechState({ text: "", status: "" });
      }
    };
    const failed = () => {
      if (audioUrlRef.current !== url) return;
      // A decode error must not pin an unplayable clip in the replay cache.
      speechBlobCacheRef.current.delete(speechCacheKey(text));
      stopCurrentAudio();
      onErrorChange(VOICE_UNAVAILABLE_MESSAGE);
    };
    audio.onerror = failed;
    try {
      await audio.play();
      audioUnlockedRef.current = true;
    } catch (error) {
      if (error?.name === "NotSupportedError" || audio.error) failed();
      else throw error; // A gesture block can reuse the downloaded clip.
    }
  }, [getAudioElement, onErrorChange, stopCurrentAudio]);

  const fetchSpeechBlob = useCallback(async (text, sessionId, prefetch = false) => {
    const key = speechCacheKey(text);
    const cache = speechBlobCacheRef.current;
    if (key && cache.has(key)) {
      sendTelemetryEvent("tts", {
        source: "cache",
        chars: text.length,
        durationMs: 0,
      });
      return cache.get(key);
    }
    const startedAt = Date.now();
    let blob;
    try {
      blob = await synthesizeSpeech(text, sessionId, prefetch);
      if (prefetch && blob === null) return null;
      sendTelemetryEvent("tts", {
        source: "server",
        chars: text.length,
        durationMs: Date.now() - startedAt,
        tts_duration_ms: Date.now() - startedAt,
        bytes: blob.size || 0,
      });
    } catch (err) {
      sendTelemetryEvent("tts-error", {
        source: "server",
        chars: text.length,
        durationMs: Date.now() - startedAt,
        tts_duration_ms: Date.now() - startedAt,
        kind: err?.name === "TimeoutError" ? "timeout" : err?.status ? "http" : "network",
        status: err?.status,
        outcome: "failed",
      });
      throw err;
    }
    if (key) {
      cache.set(key, blob);
      while (cache.size > MAX_SPEECH_CACHE_ITEMS) {
        const oldestKey = cache.keys().next().value;
        cache.delete(oldestKey);
      }
    }
    return blob;
  }, []);

  const getSpeechBlob = useCallback(async (text, sessionId, requestId) => {
    const prefetch = requestId == null;
    const key = speechCacheKey(text);
    const pending = pendingBlobsRef.current;
    // The server accepts one synthesis per session. Share a matching warm-up,
    // otherwise wait for it without playing a cancelled or superseded request.
    while (!speechBlobCacheRef.current.has(key) && pending.has(sessionId)) {
      const current = pending.get(sessionId);
      if (current.key === key && (!current.prefetch || prefetch)) return current.promise;
      try {
        const clip = await current.promise;
        // Only a deliberately skipped prefetch (204) is safe to replace.
        if (current.key === key && clip !== null) return clip;
      } catch (err) {
        if (current.key === key) throw err;
      }
      if (requestId != null && requestId !== speechRequestRef.current) return null;
    }
    if (speechBlobCacheRef.current.has(key)) return fetchSpeechBlob(text, sessionId);
    const promise = fetchSpeechBlob(text, sessionId, prefetch).finally(() => pending.delete(sessionId));
    pending.set(sessionId, { key, promise, prefetch });
    return promise;
  }, [fetchSpeechBlob]);

  const playSpeech = useCallback(
    async (text, sessionId = "", options = {}) => {
      if ((!audioEnabled && !options.manual) || !text) return;
      // Keep a user-gesture unlock alive until its play() promise settles.
      // Explicit stop/recording actions still cancel it and invalidate this request.
      stopCurrentAudio({ preserveUnlock: true });
      clearPendingSpeech();
      const requestId = speechRequestRef.current;
      const chunks = speechChunks(text);
      const unlock = options.manual ? unlockAudio(true) : unlockPromiseRef.current;
      const active = () => requestId === speechRequestRef.current;

      // Warm at most one clip ahead. Keep failures with their clip, including
      // the server's retry delay, so a cancelled player never starts another request.
      function load(index) {
        return getSpeechBlob(chunks[index], sessionId, requestId)
          .then(blob => ({ blob }), error => ({ error, failedAt: Date.now() }));
      }

      async function playChunk(index, warm) {
        if (!active()) return;
        const state = { text, part: index + 1, total: chunks.length };
        setSpeechState({ ...state, status: "loading" });
        let url = "";
        try {
          await unlock;
          if (!active()) return;
          let clip = await (warm || load(index));
          if (!active()) return;
          if (chunks.length > 1 && clip.error?.status === 429 && clip.error.retryAfterMs) {
            const delay = Math.max(0, clip.failedAt + clip.error.retryAfterMs - Date.now());
            setSpeechState({ ...state, status: "waiting" });
            await new Promise(resolve => setTimeout(resolve, delay));
            if (!active()) return;
            setSpeechState({ ...state, status: "loading" });
            clip = await load(index);
          }
          if (!active()) return;
          if (clip.error) throw clip.error;
          url = URL.createObjectURL(clip.blob);
          let nextClip;
          const next = index + 1 < chunks.length ? () => playChunk(index + 1, nextClip) : null;
          await playAudioUrl(url, chunks[index], next);
          if (active() && audioUrlRef.current === url) {
            setSpeechState({ ...state, status: "playing" });
            if (next) nextClip = load(index + 1);
          }
        } catch (err) {
          if (!active()) return;
          if (!url) {
            setSpeechState({ text: "", status: "" });
            onErrorChange(VOICE_UNAVAILABLE_MESSAGE);
            return;
          }
          audioRef.current?.pause();
          audioRef.current?.removeAttribute("src");
          audioRef.current?.load();
          audioUrlRef.current = "";
          pendingSpeechUrlRef.current = url;
          pendingRetry.current = { text, sessionId, index };
          setPendingSpeechUrl(url);
          setSpeechState({ ...state, status: "pending" });
          onErrorChange("Tap Replay to hear Clara.");
        }
      }
      if (chunks.length) await playChunk(options.index ?? 0);
    },
    [audioEnabled, clearPendingSpeech, getSpeechBlob, onErrorChange, playAudioUrl, stopCurrentAudio, unlockAudio],
  );

  // Warm the next question in the background. Playback shares any pending request.
  const prefetchSpeech = useCallback(async (text, sessionId = "") => {
    if (!audioEnabled || !text) return false;
    try {
      await getSpeechBlob(speechChunks(text)[0], sessionId);
      return true;
    } catch (_) {
      return false;
    }
  }, [audioEnabled, getSpeechBlob]);

  const playPendingSpeech = useCallback(async () => {
    const pending = pendingRetry.current;
    if (!pending) return;
    onErrorChange("");
    await playSpeech(pending.text, pending.sessionId, { manual: true, index: pending.index });
  }, [onErrorChange, playSpeech]);

  return {
    speechState,
    clearPendingSpeech,
    pendingSpeechUrl,
    playPendingSpeech,
    playSpeech,
    prefetchSpeech,
    unlockAudio,
    stopCurrentAudio,
  };
}
