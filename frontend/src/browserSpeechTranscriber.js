import { isLikelyIOSDevice } from "./utils/browser.js";

const DEFAULT_LANGUAGE = "en-US";

function getSpeechRecognitionClass() {
  if (typeof window === "undefined") return null;
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

function normalizeTranscript(text) {
  return (text || "")
    .replace(/\s+/g, " ")
    .replace(/\s+([,.!?;:])/g, "$1")
    .trim();
}

export function browserSpeechTranscriptionIsSupported() {
  if (isLikelyIOSDevice()) return false;
  return Boolean(getSpeechRecognitionClass());
}

// V4: `onUpdate(text)` receives the best live transcript for captions. It is
// display-only; the final answer still goes through the trust check and the
// server transcription fallback in useAnswerRecording.
export function createBrowserSpeechTranscriber({ language = DEFAULT_LANGUAGE, onUpdate = null } = {}) {
  if (!browserSpeechTranscriptionIsSupported()) return null;
  const SpeechRecognitionClass = getSpeechRecognitionClass();
  if (!SpeechRecognitionClass) return null;

  let recognition = null;
  let started = false;
  let completed = "";
  let failed = false;
  let stopResolver = null;
  let fallbackTimer = null;

  function resolveStop(text = "") {
    if (fallbackTimer) {
      window.clearTimeout(fallbackTimer);
      fallbackTimer = null;
    }
    if (stopResolver) {
      const resolve = stopResolver;
      stopResolver = null;
      resolve(text);
    }
  }

  return {
    async start() {
      completed = "";
      failed = false;
      recognition = new SpeechRecognitionClass();
      recognition.lang = language;
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;

      recognition.onresult = (event) => {
        // Each event contains the whole result list, including revisions.
        // A final prefix followed by interim words is still incomplete.
        const results = Array.from(event.results);
        const caption = normalizeTranscript(results.map(result => result[0]?.transcript || "").join(" "));
        completed = results.every(result => result.isFinal) ? caption : "";
        if (typeof onUpdate === "function") {
          try {
            onUpdate(caption);
          } catch (_) {
            // Captions must never break recording.
          }
        }
      };

      recognition.onerror = () => { failed = true; };
      recognition.onend = () => {
        started = false;
        resolveStop(failed ? "" : completed);
      };

      recognition.start();
      started = true;
    },

    stop({ graceMs = 700 } = {}) {
      // If recognition ended before the learner stopped, or did not finish
      // in time, transcribe the complete recording rather than a fragment.
      if (!recognition || !started) return Promise.resolve("");
      return new Promise((resolve) => {
        stopResolver = resolve;
        fallbackTimer = window.setTimeout(() => this.cancel(), graceMs);
        try {
          recognition.stop();
        } catch (_) {
          this.cancel();
        }
      });
    },

    cancel() {
      resolveStop();
      if (recognition && started) {
        try {
          recognition.abort();
        } catch (_) {
          // Ignore cleanup errors.
        }
      }
      started = false;
      recognition = null;
    },
  };
}
