import assert from "node:assert/strict";
import { getEventListeners } from "node:events";
import {
  buildReport, compareAnswers, fetchPracticeOptions, fetchRuntimeDiagnostics, healthCheck,
  REPORT_TIMEOUT_MS, requestCoach, startSession, transcribeAudio,
} from "./src/api.js";

const recap = () => buildReport({});

// Let fetch deliver headers and a partial body, then choose how the read ends.
// No network calls, wall-clock waits or real recordings.
async function checkBody(send, timeoutMs, status, outcome) {
  const caller = send === recap ? null : new AbortController();
  let timer, response, stream;
  globalThis.window = {
    setTimeout(expire, ms) {
      assert.equal(timer, undefined, "Do not restart the deadline at the headers");
      timer = { expire, ms };
      return timer;
    },
    clearTimeout(id) {
      assert.equal(id, timer);
      timer = null;
    },
  };
  globalThis.fetch = async (_, { signal }) => {
    response = new Response(new ReadableStream({
      start(controller) {
        stream = controller;
        stream.enqueue(new TextEncoder().encode('{"detail":"Busy"'));
        signal.addEventListener("abort", () => stream.error(signal.reason), { once: true });
      },
    }), { status, statusText: status === 429 ? "Too Many Requests" : "OK", headers: { "Retry-After": "4" } });
    return response;
  };

  const pending = send(caller?.signal);
  await new Promise(setImmediate);
  assert.ok(response.bodyUsed);
  assert.equal(timer?.ms, timeoutMs, "Headers must not clear the deadline");
  const listeners = () => caller ? getEventListeners(caller.signal, "abort").length : 0;
  if (caller) assert.equal(listeners(), 1, "Keep forwarding cancellation during body reads");
  if (outcome === "timeout") {
    timer.expire();
    await assert.rejects(pending, error => {
      assert.equal(error.name, "TimeoutError");
      if (send === recap) {
        assert.match(error.message, /still on this page.*try again/i);
        assert.doesNotMatch(error.message, /saved/i);
      }
      return true;
    });
  } else if (outcome === "cancel") {
    caller.abort();
    await assert.rejects(pending, { name: "AbortError" });
  } else if (outcome === "malformed") {
    stream.close();
    if (status === 200) await assert.rejects(pending, SyntaxError);
    else await assert.rejects(pending, { message: "429 Too Many Requests", status: 429, retryAfterMs: 4000 });
  } else {
    stream.enqueue(new TextEncoder().encode("}"));
    stream.close();
    if (status === 200) assert.deepEqual(await pending, { detail: "Busy" });
    else await assert.rejects(pending, { message: "Busy", status: 429, retryAfterMs: 4000 });
  }
  assert.equal(timer, null);
  assert.equal(listeners(), 0);
}

const original = ["window", "fetch"].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]);
try {
  for (const [send, timeoutMs] of [
    [healthCheck, 8000],
    [fetchPracticeOptions, 8000],
    [fetchRuntimeDiagnostics, 8000],
    [signal => startSession({}, signal), 30000],
    [signal => compareAnswers({}, signal), 55000],
    [signal => requestCoach("reply", {}, signal), 12000],
    [signal => requestCoach("note", {}, signal), 20000],
    [signal => transcribeAudio(new Blob(["fixture"]), signal), 90000],
  ]) {
    for (const status of [200, 429]) {
      for (const outcome of ["timeout", "cancel", "finish"]) await checkBody(send, timeoutMs, status, outcome);
    }
  }
  await checkBody(healthCheck, 8000, 200, "malformed");
  await checkBody(healthCheck, 8000, 429, "malformed");
  await checkBody(recap, REPORT_TIMEOUT_MS, 200, "timeout");
  console.log("JSON response deadlines, cancellation, error details and cleanup passed.");
} finally {
  for (const [key, descriptor] of original) {
    if (descriptor) Object.defineProperty(globalThis, key, descriptor);
    else delete globalThis[key];
  }
}
