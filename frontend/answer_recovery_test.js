// Run without a browser, a microphone, a provider, or a running app.
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { synthesizeSpeech, transcribeAudio } from "./src/api.js";
import { createBrowserSpeechTranscriber } from "./src/browserSpeechTranscriber.js";
import { useAnswerRecording } from "./src/hooks/useAnswerRecording.js";
import { useExamController } from "./src/hooks/useExamController.js";
import { restored } from "./src/state/actions.js";
import { appReducer } from "./src/state/appReducer.js";
import { initialState, SCREENS } from "./src/state/initialState.js";
import { reviewForWorkspace } from "./src/utils/feedbackView.js";
import { buildSessionSnapshot } from "./src/utils/sessionStorage.js";

const flush = () => new Promise(resolve => setImmediate(resolve));
const session = {
  session_id: "fixture", phase: "part1", practice_mode: true, practice_type: "part1",
  test_active: true, current_question: "Do you like music?", part1_index: 1,
  candidate_answers: [], answer_stats: [], messages: [],
};
const answer = "I very like music.";
const review = { coaching: true, available: true, correction: {
  quote: "I very like", replacement: "I really like", quote_in_answer: true,
} };
const result = { session: { ...session, part1_index: 2 }, feedback: review, spoken_text: "What do you listen to?" };

// Use real hooks with an in-memory dispatch target. No DOM effects run.
function mount(useHook) {
  let hook;
  function Probe() { hook = useHook(); return null; }
  renderToStaticMarkup(createElement(Probe));
  return hook;
}

async function checkInterruptedAnswer(failure) {
  const state = { ...initialState, session, trainingMode: "practice", screen: SCREENS.EXAM, audioEnabled: true };
  const dispatch = action => Object.assign(state, appReducer(state, action));
  let requests = 0, prefetches = 0, stream;
  const speech = {
    playSpeech() { assert.fail("Unrequested playback"); },
    prefetchSpeech() { prefetches++; return new Promise(() => {}); },
    stopCurrentAudio() {}, clearPendingSpeech() {}, unlockAudio() {},
  };
  const controller = mount(() => useExamController({ state, dispatch, speech, getRecording: () => null }));
  let receipt;
  globalThis.fetch = async (_, { body, headers }) => {
    const payload = JSON.parse(body);
    const key = headers["X-Submission-Id"];
    assert.ok(/^[0-9a-f]{64}$/.test(key) && !body.includes(key));
    if (requests === 0) receipt = key;
    else assert.ok(receipt === key, "a transport retry must reuse the pending receipt");
    assert.equal(payload.answer, answer);
    assert.equal(payload.session.part1_index, 1);
    if (++requests > 1) return Response.json(result);
    if (failure === "rate_limit") return new Response("", { status: 429 });
    return new Response(new ReadableStream({ start(c) { stream = c; } }),
      { headers: { "Content-Type": "application/x-ndjson" } });
  };
  const sent = controller.submitAnswer(answer, "audio", 4);
  if (stream) {
    stream.enqueue(new TextEncoder().encode(JSON.stringify({ review, partial: true }) + "\n"));
    await flush();
    assert.equal(reviewForWorkspace(state).preparing, "feedback");
    controller.goNext();
    controller.startRetake(state.marking.id);
    assert.equal(state.screen, SCREENS.MARKING);
    const snapshot = buildSessionSnapshot(state);
    const { submissionId, ...pending } = snapshot.pendingAnswer;
    assert.ok(submissionId === receipt);
    assert.deepEqual(pending, { answer, source: "audio", duration: 4 });
    assert.equal(appReducer(initialState, restored(snapshot)).error.kind, "submission_interrupted");
    if (failure === "offline") navigator.onLine = false;
    if (failure === "error") stream.enqueue(new TextEncoder().encode('{"error":"answer_failed"}\n'));
    stream.close();
  }
  await sent;
  navigator.onLine = true;
  const expected = { error: "submission_interrupted", disconnect: "connection" };
  assert.equal(state.error.kind, expected[failure] || failure);
  assert.equal(state.turns.length, 0);
  assert.equal(state.pendingAnswer.answer, answer);
  assert.equal(reviewForWorkspace(state).turn.feedback, undefined);
  assert.equal(prefetches, 0);
  controller.retryPending();
  controller.retryPending();
  await flush();
  assert.equal(requests, 2);
  assert.equal(state.turns.length, 1);
  assert.equal(state.turns[0].answer, answer);
  assert.equal(state.pendingAnswer, null);
  assert.ok(!JSON.stringify(buildSessionSnapshot(state)).includes(receipt));
  assert.equal(prefetches, 1, "the completed answer never waits for TTS");
}

async function checkRecognition() {
  let speech;
  window.SpeechRecognition = class {
    start() { speech = this; }
    stop() { this.onend(); }
  };
  for (const scenario of ["revised", "interim", "early", "failed"]) {
    const transcriber = createBrowserSpeechTranscriber();
    await transcriber.start();
    const words = (text, isFinal) => ({ 0: { transcript: text }, isFinal });
    speech.onresult({ results: [words("A final prefix", true), words("pending", false)] });
    if (scenario !== "interim") speech.onresult({ results: [words("The revised sentence", true)] });
    if (scenario === "early") speech.onend();
    if (scenario === "failed") speech.onerror();
    assert.equal(await transcriber.stop(), scenario === "revised" ? "The revised sentence" : "");
  }
  delete window.SpeechRecognition;
}

async function checkRecordingRetry() {
  let uploads = 0, delivered = 0, failures = 0, stopped = 0;
  navigator.mediaDevices = { getUserMedia: async () => ({ getTracks: () => [{ stop() { stopped++; } }] }) };
  window.MediaRecorder = class {
    start() { this.state = "recording"; }
    stop() {
      this.ondataavailable({ data: new Blob([new Uint8Array(2048)]) });
      this.onstop();
    }
  };
  globalThis.fetch = async () => ++uploads === 1 ? new Response("", { status: 429 }) : Response.json({ text: answer });
  const recorder = mount(() => useAnswerRecording({ session,
    onTranscribed(text) { assert.equal(text, answer); delivered++; },
    onError(error) { assert.equal(error.canRetry, true); failures++; },
  }));
  const now = Date.now;
  try {
    assert.equal(await recorder.start(), true);
    Date.now = () => now() + 3000;
    await Promise.all([recorder.stop(), recorder.stop()]);
    assert.equal(failures, 1);
    assert.equal(uploads, 1);
    assert.equal(stopped, 1);
    await Promise.all([recorder.retryLast(), recorder.retryLast()]);
    await recorder.retryLast();
    assert.equal(uploads, 2);
    assert.equal(delivered, 1);
  } finally {
    Date.now = now;
    recorder.resetRecording();
  }
  assert.equal(recorder.getRecording(), undefined);

  // Even when the browser never signals stop, release the microphone.
  let expire;
  window.setTimeout = callback => { expire = callback; };
  window.clearTimeout = () => { expire = null; };
  window.MediaRecorder.prototype.stop = () => {};
  const stalled = mount(() => useAnswerRecording({ session, onTranscribed: () => assert.fail(),
    onError(error) { assert.equal(error.canRetry, false); failures++; },
  }));
  await stalled.start();
  const stopping = stalled.stop();
  expire();
  await stopping;
  assert.equal(stopped, 2);
  assert.equal(failures, 2);
  assert.equal(uploads, 2);
  stalled.resetRecording();
}

async function checkBodyTimeouts() {
  let expire;
  window.setTimeout = callback => { expire = callback; };
  window.clearTimeout = () => { expire = null; };
  for (const request of [() => transcribeAudio(new Blob(["fixture"])), () => synthesizeSpeech("Hello")]) {
    globalThis.fetch = async (_, { signal }) => new Response(new ReadableStream({
      start(c) { signal.addEventListener("abort", () => c.error(signal.reason)); },
    }));
    const waiting = request();
    await flush();
    expire();
    await assert.rejects(waiting, { name: "TimeoutError" });
    assert.equal(expire, null);
  }
  globalThis.fetch = async () => new Response("", { headers: { "Content-Type": "audio/mpeg" } });
  await assert.rejects(synthesizeSpeech("Hello"), /can't speak/);
}

const original = ["window", "fetch", "navigator"].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]);
try {
  globalThis.window = { setTimeout, clearTimeout, isSecureContext: true };
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: { onLine: true, sendBeacon: () => true } });
  for (const failure of ["offline", "disconnect", "error", "rate_limit"]) await checkInterruptedAnswer(failure);
  await checkRecognition();
  await checkRecordingRetry();
  await checkBodyTimeouts();
  console.log("Answer recovery, recording retry, recognition and audio deadline checks passed.");
} finally {
  for (const [key, descriptor] of original) {
    if (descriptor) Object.defineProperty(globalThis, key, descriptor);
    else delete globalThis[key];
  }
}
