import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { sendTelemetryEvent, transcribeAudio } from "../api.js";
import { createBrowserSpeechTranscriber } from "../browserSpeechTranscriber.js";
import { createAnswerRecorder, transcriptionBlob, WavRecorder } from "../recorder.js";
import { recordingIsClearlySilent } from "../utils/audioSilence.js";
import { transcriptionRecovery } from "../utils/errors.js";
import {
  countTranscriptWords, recordingActivity, shouldCheckServerTranscript, shouldTrustBrowserTranscript,
} from "../utils/transcriptCompleteness.js";
import { usePagehideCleanup, useRecordingTimer } from "./useBrowserEffects.js";

export { shouldTrustBrowserTranscript };

// Recording pipeline (kept from V3, proven on iOS / Android / WeChat):
//   recorder (MediaRecorder → WAV fallback)
//   + browser SpeechRecognition fast path (not on iOS)
//   → silence check → trust check → server transcription fallback.
// Only ask before marking if the full recording still appears incomplete.

function recordTranscriptionDiagnostic(details) {
  if (typeof window === "undefined") return;
  const diagnostic = { at: new Date().toISOString(), ...details };
  window.__victoriaLastTranscription = diagnostic;
  window.__victoriaTranscriptionHistory = [...(window.__victoriaTranscriptionHistory || []), diagnostic].slice(-10);
  sendTelemetryEvent("transcription", diagnostic);
}

async function startPreferredRecorder(attempt) {
  const signal = attempt.controller.signal;
  attempt.recorder = createAnswerRecorder({ targetSampleRate: 16000 });
  try {
    await attempt.recorder.start(signal);
  } catch (error) {
    attempt.recorder.cleanup();
    if (signal.aborted || attempt.recorder.kind !== "media" || !String(error?.message || "").includes("compressed audio")) {
      throw error;
    }
    attempt.recorder = new WavRecorder({ targetSampleRate: 16000 });
    await attempt.recorder.start(signal);
    recordTranscriptionDiagnostic({ stage: "recorder-fallback", from: "media", to: "wav" });
  }
}

async function serverTranscribe(attempt, source) {
  const { result, controller: { signal } } = attempt;
  const started = Date.now();
  const upload = result.uploadBlob || result.blob;
  attempt.transcriptionMetrics = null;
  const transcription = await transcribeAudio(upload, signal);
  if (signal.aborted) return "";
  if (typeof transcription?.text !== "string") throw new Error("Incomplete transcription response.");
  // Keep source and latency even when the completeness check rejects a transcript.
  attempt.transcriptionMetrics = {
    serverTotalMs: Date.now() - started, recognition: transcription.recognition,
    stt_duration_ms: transcription.stt_duration_ms ?? transcription.elapsed_ms, queue_ms: transcription.queue_ms,
  };
  const text = transcription.text.trim();
  const words = countTranscriptWords(text);
  // Coach inserts into an editable draft. Exam answers would go directly
  // to marking, so check every server result, including a manual retry.
  if (!attempt.draftOnly && shouldCheckServerTranscript(words, result)) {
    if (attempt.practice && words) attempt.candidateText = text;
    const error = new Error("The recording may only be partly transcribed.");
    error.name = "IncompleteTranscriptError";
    throw error;
  }
  if (!text) throw new Error("No clear speech was detected.");
  recordTranscriptionDiagnostic({
    stage: "transcription-completed", source, ...attempt.transcriptionMetrics, outcome: "success",
    total_duration_ms: Date.now() - attempt.stoppedAt,
    recorderType: result.recorderType || "unknown", blobSize: upload.size, duration: result.duration,
  });
  return text;
}

export function useAnswerRecording({ session, retakeTurnId, onTranscribed, onError, maxSeconds = 0, draftOnly = false }) {
  const [phase, setPhase] = useState("idle");
  const [elapsed, setElapsed] = useState(0);
  const [liveCaption, setLiveCaption] = useState("");
  const [canRetry, setCanRetry] = useState(false);
  const [candidateText, setCandidateText] = useState("");
  const [lastRecordingUrl, setLastRecordingUrl] = useState("");
  const active = useRef(null);
  const playbackUrl = useRef("");
  const startedAtRef = useRef(0);
  const recording = phase === "recording";
  useRecordingTimer(recording, startedAtRef, setElapsed);

  const discard = useCallback(() => {
    const attempt = active.current;
    active.current = null;
    if (attempt) {
      if (attempt.phase === "transcribing") recordTranscriptionDiagnostic({
        stage: "transcription-cancelled", outcome: "cancelled", total_duration_ms: Date.now() - attempt.stoppedAt,
      });
      attempt.controller.abort();
      attempt.speech?.cancel();
      attempt.recorder?.cleanup();
    }
    if (playbackUrl.current) URL.revokeObjectURL(playbackUrl.current);
    playbackUrl.current = "";
  }, []);

  const resetRecording = useCallback(() => {
    discard();
    setLastRecordingUrl("");
    setCanRetry(false);
    setCandidateText("");
    setPhase("idle");
    setElapsed(0);
    setLiveCaption("");
  }, [discard]);

  // Each submitted question gets a new session object. A retake has its own owner.
  useLayoutEffect(() => {
    resetRecording();
    return discard;
  }, [session, retakeTurnId, discard, resetRecording]);
  usePagehideCleanup(resetRecording);

  const fail = (attempt, error, stage) => {
    if (attempt.controller.signal.aborted) return;
    attempt.speech?.cancel();
    attempt.recorder?.cleanup();
    setPhase("idle");
    const recovery = transcriptionRecovery(error);
    recordTranscriptionDiagnostic({
      stage: "transcription-failed", source: stage, status: error?.status, kind: recovery.kind, outcome: "failed",
      ...attempt.transcriptionMetrics,
      total_duration_ms: attempt.stoppedAt ? Date.now() - attempt.stoppedAt : undefined,
    });
    const retry = Boolean(attempt.result?.blob && recovery.retryAudio);
    attempt.phase = retry ? "retryable" : "idle";
    setCanRetry(retry);
    setCandidateText(retry ? attempt.candidateText || "" : "");
    onError({ ...recovery, canRetry: retry });
  };

  async function start() {
    if (!session || (active.current && !["idle", "retryable"].includes(active.current.phase))) return false;
    resetRecording();
    const attempt = {
      controller: new AbortController(), phase: "starting", deliver: onTranscribed,
      draftOnly, practice: session.practice_mode === true, progress: [],
    };
    const { signal } = attempt.controller;
    active.current = attempt;
    setPhase("starting");
    try {
      await startPreferredRecorder(attempt);
      if (signal.aborted) {
        attempt.recorder.cleanup();
        return false;
      }
      attempt.speech = createBrowserSpeechTranscriber({
        language: "en-US",
        onUpdate(text) {
          if (signal.aborted) return;
          setLiveCaption(text);
          const words = countTranscriptWords(text);
          // A repeated caption becoming final at stop adds no new words.
          if (words > (attempt.progress.at(-1)?.words || 0)) {
            attempt.progress.push({ words, seconds: (Date.now() - attempt.recorder.startedAt) / 1000 });
          }
        },
      });
      let speechStatus = "unsupported";
      if (attempt.speech) {
        try {
          await attempt.speech.start();
          speechStatus = "started";
        } catch {
          attempt.speech.cancel();
          attempt.speech = null;
          speechStatus = "start-failed";
        }
      }
      if (signal.aborted) return false;
      startedAtRef.current = Date.now();
      attempt.phase = "recording";
      setPhase("recording");
      recordTranscriptionDiagnostic({ stage: "recording-started", recorderType: attempt.recorder.kind, browserSpeech: speechStatus });
      return true;
    } catch (error) {
      fail(attempt, error, "start");
      return false;
    }
  }

  async function deliver(attempt, text) {
    if (attempt.controller.signal.aborted) return;
    // Once we have text, only the answer request may retry. Never upload
    // the same recording again while that request is still pending.
    attempt.phase = "submitting";
    attempt.candidateText = "";
    setCandidateText("");
    setPhase("idle");
    setCanRetry(false);
    try {
      await attempt.deliver(text, attempt.result.duration);
    } finally {
      attempt.phase = "idle";
    }
  }

  async function stop() {
    const attempt = active.current;
    if (attempt?.phase === "starting") {
      resetRecording();
      return;
    }
    if (attempt?.phase !== "recording") return;
    const { signal } = attempt.controller;
    attempt.phase = "transcribing";
    setPhase("transcribing");
    const startedAt = Date.now();
    attempt.stoppedAt = startedAt;
    try {
      const [result, browserText] = await Promise.all([
        attempt.recorder.stop(), attempt.speech?.stop({ graceMs: 900 }),
      ]);
      if (signal.aborted) return;
      setElapsed(0);
      if (!result?.blob || result.blob.size < 1024 || !Number.isFinite(result.duration)) {
        throw new Error("Recording is too short.");
      }
      attempt.result = result;
      playbackUrl.current = URL.createObjectURL(result.blob);
      setLastRecordingUrl(playbackUrl.current);
      const fastText = (browserText || "").trim();
      result.browserWords = countTranscriptWords(fastText);
      // A later interim tail can disappear on stop. Find when the retained
      // prefix first appeared, not when the tail disappeared.
      const lastWordAt = attempt.progress.find(step => step.words >= result.browserWords)?.seconds;
      let useBrowser = shouldTrustBrowserTranscript(fastText, result.duration, null, lastWordAt);
      const silent = await recordingIsClearlySilent(result.blob, decoded => {
        if (signal.aborted) return;
        result.activity = recordingActivity(decoded, lastWordAt);
        if (result.activity) useBrowser = shouldTrustBrowserTranscript(fastText, result.duration, result.activity);
        if (!useBrowser) result.uploadBlob = transcriptionBlob(result.blob, decoded);
      }, result.duration);
      if (signal.aborted) return;
      if (silent) {
        recordTranscriptionDiagnostic({ stage: "recording-clearly-silent", duration: result.duration });
        throw new Error("Clearly silent recording.");
      }
      if (useBrowser) {
        recordTranscriptionDiagnostic({
          stage: "transcription-completed", source: "browser", stt_duration_ms: Date.now() - startedAt,
          total_duration_ms: Date.now() - startedAt, recognition: "browser", outcome: "success",
          recorderType: result.recorderType || "unknown", blobSize: result.blob.size, duration: result.duration,
        });
        await deliver(attempt, fastText);
      } else {
        if (fastText) recordTranscriptionDiagnostic({
          stage: "browser-transcript-rejected", browserWords: result.browserWords, duration: result.duration,
        });
        await deliver(attempt, await serverTranscribe(attempt, "server"));
      }
    } catch (error) {
      fail(attempt, error, "server");
    }
  }

  async function retryLast() {
    const attempt = active.current;
    if (!attempt?.result || attempt.phase !== "retryable") return;
    attempt.stoppedAt = Date.now();
    attempt.phase = "transcribing";
    attempt.candidateText = "";
    setCandidateText("");
    setCanRetry(false);
    setPhase("transcribing");
    try {
      await deliver(attempt, await serverTranscribe(attempt, "server-retry"));
    } catch (error) {
      fail(attempt, error, "server-retry");
    }
  }

  async function confirmTranscript() {
    const attempt = active.current;
    if (attempt?.phase !== "retryable" || !attempt.candidateText) return;
    await deliver(attempt, attempt.candidateText);
  }

  useEffect(() => {
    if (recording && maxSeconds > 0 && elapsed >= maxSeconds) void stop();
  });

  return { getRecording: () => active.current?.result?.blob, canRetry, candidateText, confirmTranscript,
    elapsed, lastRecordingUrl, liveCaption, recording, resetRecording,
    starting: phase === "starting", transcribing: phase === "transcribing", start, stop, retryLast };
}
