import assert from "node:assert/strict";
import { test } from "node:test";
import { newSubmissionId, sendTelemetryEvent } from "./src/api.js";
import { buildDiagnosticCopyText, checkLocalStorage, runtimeRows } from "./src/utils/runtimeDiagnostics.js";
import { buildSessionSnapshot } from "./src/utils/sessionStorage.js";

await test("Unavailable browser diagnostics never interrupt an answer", () => {
  const saved = Object.getOwnPropertyDescriptor(globalThis, "window");
  try {
    globalThis.window = { matchMedia() { throw new Error("blocked"); } };
    assert.doesNotThrow(() => sendTelemetryEvent("answer"));
  } finally {
    if (saved) Object.defineProperty(globalThis, "window", saved);
    else delete globalThis.window;
  }
});

await test("Only a pending submission carries its receipt across reloads", () => {
  const key = newSubmissionId();
  assert.ok(/^[0-9a-f]{64}$/.test(key));
  assert.ok(key !== newSubmissionId(), "a fresh answer needs a new key even for the same wording");
  const marking = { transcript: "fixture", source: "text", submissionId: key };
  const pending = buildSessionSnapshot({ marking, busy: "sending" }).pendingAnswer;
  assert.ok(pending.submissionId === key);
  assert.equal(buildSessionSnapshot({ marking, busy: "" }).pendingAnswer, null);
  const legacy = buildSessionSnapshot({ pendingAnswer: { ...pending, submissionId: "private" } });
  assert.ok(!Object.hasOwn(legacy.pendingAnswer, "submissionId"));
  assert.equal(legacy.pendingAnswer.answer, marking.transcript);
});

await test("Diagnostics report the active build and optional models without exposing provider details", () => {
  const runtime = {
    status: "ok", git_sha_short: "abc6789", app_version: "v5-local-0123456789abcdef",
    local_stt_status: "ready", meaning_model_status: "unavailable", tts_configured: false,
    llm_configured: true, source_branch: "private branch", tts_model: "private model",
  };
  const rows = Object.fromEntries(runtimeRows(runtime));
  assert.equal(rows.Build, "abc6789 · 01234567");
  assert.equal(rows["Local speech recognition"], "Ready");
  assert.equal(rows["Local meaning check"], "Unavailable");
  assert.equal(rows["Clara’s voice"], "Not configured");
  const copy = buildDiagnosticCopyText({ environment: { userAgent: "private" }, api: { runtime } });
  assert.match(copy, /abc6789 · 01234567/);
  assert.doesNotMatch(copy, /private/);
  const unsafe = { ...runtime, git_sha_short: "private", app_version: "private", local_stt_status: "private" };
  assert.doesNotMatch(JSON.stringify(runtimeRows(unsafe)), /private/);
  assert.deepEqual(runtimeRows(null), []);
});

await test("A browser that blocks access to the storage object can still open System check", () => {
  const saved = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  try {
    Object.defineProperty(globalThis, "localStorage", {
      configurable: true, get() { throw new Error("Access blocked"); },
    });
    assert.equal(checkLocalStorage().available, false);
  } finally {
    if (saved) Object.defineProperty(globalThis, "localStorage", saved);
    else delete globalThis.localStorage;
  }
});
