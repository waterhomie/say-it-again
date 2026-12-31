import { DESKTOP_QUERY } from "./config/appConfig.js";

const API_BASE = import.meta.env?.VITE_API_BASE || "";
const DEFAULT_TIMEOUT_MS = 30000;
export const ANSWER_TIMEOUT_MS = 90000;
export const REPORT_TIMEOUT_MS = 60000;
export const TTS_TIMEOUT_MS = 12000;
const TTS_TIMEOUT_MESSAGE = "Clara can't speak right now. The question is shown as text.";

function telemetryUrl() {
  return `${API_BASE}/api/telemetry`;
}

function audioFilenameForBlob(blob) {
  const type = (blob?.type || "").toLowerCase();
  if (type.includes("mp4") || type.includes("aac")) return "answer.m4a";
  if (type.includes("webm")) return "answer.webm";
  if (type.includes("ogg")) return "answer.ogg";
  if (type.includes("mpeg") || type.includes("mp3")) return "answer.mp3";
  return "answer.wav";
}

async function request(path, options = {}) {
  const { timeoutMessage, timeoutMs = DEFAULT_TIMEOUT_MS, signal, readSuccess, ...fetchOptions } = options;
  const controller = new AbortController();
  const cancel = () => controller.abort();
  if (signal?.aborted) cancel();
  else signal?.addEventListener("abort", cancel, { once: true });
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);
  let response;
  let detail;

  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...fetchOptions,
      signal: controller.signal,
      headers: {
        ...(fetchOptions.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
        ...(fetchOptions.headers || {}),
      },
    });
    // Await the body here so finally keeps both the deadline and cancellation
    // active after headers arrive, including for the default JSON reader.
    if (response.ok) return await (readSuccess ? readSuccess(response) : response.json());
    try {
      detail = (await response.json())?.detail;
    } catch (error) {
      if (controller.signal.aborted) throw error;
      // Some endpoints return plain text or binary.
    }
  } catch (error) {
    if (signal?.aborted) throw error;
    if (controller.signal.aborted || error?.name === "AbortError") {
      const timeoutError = new Error(timeoutMessage || "Request timed out. Please try again.");
      timeoutError.name = "TimeoutError";
      throw timeoutError;
    }
    // Plain JSON callers previously received decoding errors directly.
    if (response?.ok && !readSuccess) throw error;
    throw new Error("Clara's server is not reachable. Please check the backend service and VITE_API_BASE.");
  } finally {
    signal?.removeEventListener("abort", cancel);
    window.clearTimeout(timeoutId);
  }

  let message = `${response.status} ${response.statusText}`;
  if (detail) message = typeof detail === "string" ? detail : JSON.stringify(detail);
  const error = new Error(message);
  error.status = response.status;
  const retrySeconds = Number(response.headers?.get?.("Retry-After"));
  if (retrySeconds > 0 && retrySeconds <= 60) error.retryAfterMs = retrySeconds * 1000;
  throw error;
}

// The timer covers body reads too. Never include the path, payload or error
// text (which may contain part of a conversation) in an event.
async function timedRequest(event, path, options, validate) {
  const start = performance.now();
  const details = { outcome: "success" };
  try {
    const data = await request(path, options);
    validate?.(data);
    return data;
  } catch (error) {
    details.outcome = options.signal?.aborted ? "cancelled" : "failed";
    details.kind = details.outcome === "cancelled" ? "cancelled" : error?.name === "TimeoutError"
      ? "timeout" : error?.status ? "http" : "generic";
    details.status = error?.status;
    throw error;
  } finally {
    sendTelemetryEvent(event, { ...details, total_duration_ms: Math.round(performance.now() - start) });
  }
}

export function requestCoach(action, body, signal) {
  const event = action === "note" ? "coach-note" : action === "help" ? "coach-help" : "coach-turn";
  return timedRequest(event, "/api/coach/" + action, {
    method: "POST", signal, body: JSON.stringify(body),
    timeoutMs: action === "note" ? 20000 : 12000,
    readSuccess: response => response.json(),
  });
}

export function healthCheck(signal) {
  return request("/api/health", { timeoutMs: 8000, signal });
}

export function fetchPracticeOptions(signal) {
  return request("/api/practice-options", { timeoutMs: 8000, signal });
}

export function fetchRuntimeDiagnostics(signal) {
  return request("/api/diagnostics/runtime", { timeoutMs: 8000, signal });
}

export async function startSession(settings, signal) {
  return request("/api/sessions", {
    method: "POST",
    signal,
    body: JSON.stringify(settings),
  });
}

async function readAnswer(response, onReview) {
  if (!response.headers?.get?.("Content-Type")?.includes("application/x-ndjson")) return response.json();
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  // Some servers send only the final answer. A validated fix and then a
  // complete review can each appear at most once, in that order.
  let shown = 0;
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const records = buffer.split("\n");
      buffer = done ? "" : records.pop();
      for (const line of records) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.answer?.session) return event.answer;
        if (event.error === "busy") return event;
        if (event.error) return null;
        const { review, partial = false } = event;
        const stage = partial ? 1 : 2;
        if (!onReview || shown >= stage || !review?.coaching || !review.available) continue;
        const fix = review.correction;
        if (partial && !(fix?.quote_in_answer && fix.quote?.trim() && fix.replacement?.trim())) continue;
        onReview(partial ? { coaching: true, available: true, correction: fix } : review, partial);
        shown = stage;
      }
      if (done) throw new Error("Missing final answer");
    }
  } finally {
    reader.releaseLock();
  }
}

// A submission ID also unlocks the short-lived encrypted reply. Never put it
// in a URL, diagnostics, telemetry or the completed turn. Older clients work without one.
export function newSubmissionId() {
  if (!globalThis.crypto?.getRandomValues) return null;
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(32));
  return Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
}

export async function sendAnswer({ session, answer, source, duration, submissionId }, onReview) {
  const progressive = session.practice_mode && session.phase !== "identity" && onReview
    && typeof ReadableStream !== "undefined" && typeof TextDecoder !== "undefined";
  const result = await request("/api/answer", {
    method: "POST",
    timeoutMs: ANSWER_TIMEOUT_MS,
    headers: {
      ...(progressive ? { Accept: "application/x-ndjson" } : {}),
      ...(/^[a-f0-9]{64}$/.test(submissionId) ? { "X-Submission-Id": submissionId } : {}),
    },
    readSuccess: response => readAnswer(response, progressive ? onReview : null),
    body: JSON.stringify({ session, answer, source, duration }),
  });
  // An explicit failure from a reachable server is not a network outage.
  if (result?.error === "busy") {
    const error = new Error("Clara is busy. Please try again in a moment.");
    error.status = 503;
    error.retryAfterMs = Math.min(60, Math.max(1, Number(result.retry_after) || 2)) * 1000;
    throw error;
  }
  if (!result?.session) {
    const error = new Error("Clara couldn't finish checking your answer.");
    error.name = "AnswerInterruptedError";
    throw error;
  }
  return result;
}

export async function compareAnswers(payload, signal) {
  return timedRequest("retake", "/api/retake", {
    method: "POST", timeoutMs: 55000, signal, body: JSON.stringify(payload),
  });
}

export async function transcribeAudio(blob, signal) {
  const form = new FormData();
  form.append("file", blob, audioFilenameForBlob(blob));
  return request("/api/transcribe", {
    readSuccess: response => response.json(),
    method: "POST",
    body: form,
    signal,
    timeoutMs: 90000,
  });
}

export async function synthesizeSpeech(text, sessionId = "", prefetch = false) {
  const clip = await request("/api/tts", {
    readSuccess: response => prefetch && response.status === 204 ? null : response.blob(),
    method: "POST",
    body: JSON.stringify({ text, session_id: sessionId || undefined, prefetch: prefetch || undefined }),
    timeoutMs: TTS_TIMEOUT_MS,
    timeoutMessage: TTS_TIMEOUT_MESSAGE,
  });
  if (prefetch && clip === null) return null;
  // A proxy can return a successful but empty or HTML response. Never
  // cache it as a playable question.
  if (!clip.size || /^(?:text\/|application\/json)/i.test(clip.type)) throw new Error(TTS_TIMEOUT_MESSAGE);
  return clip;
}

export async function buildReport(session) {
  return timedRequest("report", "/api/report", {
    method: "POST",
    body: JSON.stringify({ session }),
    readSuccess: response => response.json(),
    timeoutMs: REPORT_TIMEOUT_MS,
    timeoutMessage: "Your recap took longer than expected. Your answers are still on this page. Please try again.",
  }, data => {
    if (typeof data?.report !== "string" || !data.report.trim()) throw new Error("Empty recap.");
  });
}

export function sendTelemetryEvent(event, details = {}) {
  if (typeof window === "undefined") return;
  let payload;
  try {
    payload = JSON.stringify({
      event,
      details: {
        ...details,
        online: globalThis.navigator?.onLine,
        surface: window.matchMedia?.(DESKTOP_QUERY).matches ? "desktop" : "mobile",
      },
    });
  } catch { return; }
  try {
    if (navigator.sendBeacon) {
      const blob = new Blob([payload], { type: "application/json" });
      if (navigator.sendBeacon(telemetryUrl(), blob)) return;
    }
  } catch (_) {
    // Telemetry must never affect the speaking flow.
  }

  try {
    fetch(telemetryUrl(), {
      method: "POST",
      body: payload,
      keepalive: true,
      headers: { "Content-Type": "application/json" },
    }).catch(() => {});
  } catch { /* Offline or blocked by the browser. */ }
}
