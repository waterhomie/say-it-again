import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { speechChunks } from "./src/utils/sessionView.js";

// Exercise the real hook with deterministic hooks and a delayed browser play().
// A synchronous Audio mock would miss cancellation of Safari's unlock promise.
const source = readFileSync(new URL("./src/hooks/useSpeechPlayback.js", import.meta.url), "utf8")
  .replace(/^import .*;\r?\n/gm, "")
  .replace("export function useSpeechPlayback", "function useSpeechPlayback");

function createPlaybackHarness({ sound = false, synthesise } = {}) {
  const slots = [];
  const requests = [];
  const errors = [];
  let cursor = 0;
  let pendingUnlock;
  let unlocked = false;
  let blobCount = 0;
  let blocked = false;
  const played = [];
  const audio = {
    src: "", muted: false, volume: 1,
    pause() {
      if (pendingUnlock) {
        const reject = pendingUnlock.reject;
        pendingUnlock = null;
        reject(new Error("AbortError: play interrupted by pause"));
      }
    },
    removeAttribute() { this.src = ""; },
    load() {},
    play() {
      if (this.src.startsWith("data:")) {
        return new Promise((resolve, reject) => { pendingUnlock = { resolve, reject }; });
      }
      if (!unlocked || blocked) return Promise.reject(new Error("NotAllowedError: autoplay blocked"));
      played.push(this.src);
      return Promise.resolve();
    },
  };
  const hook = runInNewContext(`${source}\nuseSpeechPlayback;`, {
    useCallback: (callback) => callback,
    useRef: (initial) => {
      const index = cursor++;
      if (!(index in slots)) slots[index] = { current: initial };
      return slots[index];
    },
    useState: (initial) => {
      const index = cursor++;
      if (!(index in slots)) slots[index] = initial;
      return [slots[index], (value) => { slots[index] = value; }];
    },
    Audio: function () { return audio; },
    URL: { createObjectURL: () => `blob:test-${++blobCount}`, revokeObjectURL() {} },
    isLikelyIOSDevice: () => true,
    speechCacheKey: (text) => text,
    speechChunks, setTimeout,
    sendTelemetryEvent() {},
    synthesizeSpeech: async (text, id, prefetch) => {
      requests.push(text);
      return synthesise ? synthesise(text, id, prefetch) : { size: 10 };
    },
    VOICE_UNAVAILABLE_MESSAGE: "Voice unavailable",
  });
  return {
    requests, played, errors,
    render() { cursor = 0; return hook({ audioEnabled: sound, onErrorChange: (error) => errors.push(error) }); },
    resolveUnlock() {
      assert.ok(pendingUnlock, "the silent unlock must not be interrupted by playback cleanup");
      const resolve = pendingUnlock.resolve;
      pendingUnlock = null;
      unlocked = true;
      resolve();
    },
    setBlocked(value) { blocked = value; },
    finish() { audio.onended(); },
    decodeError() { audio.onerror(); },
  };
}

// V4: the review screen passes the natural version text directly.
const naturalText = "I enjoy walking in the park.\nIt helps me relax.";

// Sound off still permits an explicit Natural version tap, with no next question.
{
  const h = createPlaybackHarness();
  const play = h.render().playSpeech(naturalText, "synthetic-session", { manual: true });
  assert.equal(h.requests.length, 0, "TTS must wait for the user-gesture unlock");
  assert.equal(h.render().speechState.status, "loading");
  h.resolveUnlock();
  await play;
  assert.deepEqual(h.requests, ["I enjoy walking in the park.\nIt helps me relax."]);
  assert.equal(h.played.length, 1);
  assert.equal(h.render().speechState.status, "playing");
  h.finish();
  assert.equal(h.render().speechState.status, "");
  await h.render().playSpeech(naturalText, "synthetic-session", { manual: true });
  assert.equal(h.requests.length, 1, "replay should reuse the TTS cache");
}

// A long answer plays every sentence in order, sharing at most one warm clip.
const longAnswer = ["First", "Second", "Last"].map(label => label + " word".repeat(40) + ".").join(" ");
const parts = speechChunks(longAnswer);
assert.equal(parts.length, 3);
assert.equal(parts.join(" "), longAnswer);
assert.ok(speechChunks("x".repeat(700)).every(part => part.length <= 280));
for (const cancel of [true, false]) {
  let limited = false;
  const h = createPlaybackHarness({ synthesise(text) {
    if (text === parts[1] && !limited) {
      limited = true;
      throw Object.assign(new Error("rate"), { status: 429, retryAfterMs: 1 });
    }
    return { size: 10 };
  } });
  const first = h.render().playSpeech(longAnswer, "natural", { manual: true });
  h.resolveUnlock();
  await first;
  assert.deepEqual(h.requests, parts.slice(0, 2));
  h.finish();
  if (cancel) h.render().stopCurrentAudio();
  await new Promise(resolve => setTimeout(resolve, 20));
  if (cancel) {
    assert.equal(h.requests.length, 2);
    assert.equal(h.played.length, 1);
    continue;
  }
  assert.equal(h.render().speechState.part, 2);
  h.finish();
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.equal(h.render().speechState.part, 3);
  assert.equal(h.played.length, 3);
  assert.deepEqual(h.requests, [parts[0], parts[1], parts[1], parts[2]]);
  h.finish();
  assert.equal(h.render().speechState.status, "");
}

// A tap on Next shares the prefetch that is still in progress.
{
  let finish;
  const h = createPlaybackHarness({ sound: true, synthesise: () => new Promise((resolve) => { finish = resolve; }) });
  const player = h.render();
  const prefetch = player.prefetchSpeech("Next question", "synthetic-session");
  player.unlockAudio(true);
  const play = player.playSpeech("Next question", "synthetic-session");
  h.resolveUnlock();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(h.requests.length, 1);
  finish({ size: 10 });
  await Promise.all([prefetch, play]);
  assert.equal(h.played.length, 1);
}

// A skipped warm-up is safe to replace. An actual synthesis timeout may still be billable.
for (const skipped of [true, false]) {
  let finish;
  const h = createPlaybackHarness({ sound: true, synthesise: (_text, _id, prefetch) => {
    if (!prefetch) return { size: 10 };
    return new Promise((resolve, reject) => {
      finish = () => skipped ? resolve(null) : reject(Object.assign(new Error("busy"), { status: 503 }));
    });
  } });
  const player = h.render();
  const prefetch = player.prefetchSpeech("Next", "practice");
  const play = player.playSpeech("Next", "practice", { manual: true });
  h.resolveUnlock();
  await new Promise(resolve => setTimeout(resolve, 0));
  finish();
  await Promise.all([prefetch, play]);
  assert.equal(h.requests.length, skipped ? 2 : 1);
  assert.equal(h.played.length, skipped ? 1 : 0);
}

// Natural playback must not race the next question for the session's TTS slot.
for (const cancel of [false, true]) {
  let finish;
  const h = createPlaybackHarness({ sound: true, synthesise: text =>
    text === "Next" ? new Promise(resolve => { finish = resolve; }) : { size: 10 } });
  const player = h.render();
  const prefetch = player.prefetchSpeech("Next", "practice");
  const play = player.playSpeech(naturalText, "practice", { manual: true });
  h.resolveUnlock();
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.deepEqual(h.requests, ["Next"]);
  if (cancel) player.stopCurrentAudio();
  finish({ size: 10 });
  await Promise.all([prefetch, play]);
  assert.deepEqual(h.requests, cancel ? ["Next"] : ["Next", naturalText]);
  assert.equal(h.played.length, cancel ? 0 : 1);
}

// A second tap/recording stop during unlock must cancel the future continuation.
{
  const h = createPlaybackHarness();
  const play = h.render().playSpeech(naturalText, "", { manual: true });
  h.render().stopCurrentAudio();
  await play;
  assert.equal(h.requests.length, 0);
  assert.equal(h.played.length, 0);
  assert.equal(h.render().speechState.status, "");
}

// Rapidly switching blocks keeps the in-flight unlock but only plays the latest.
{
  const h = createPlaybackHarness();
  const first = h.render().playSpeech("Earlier feedback", "", { manual: true });
  const latest = h.render().playSpeech(naturalText, "", { manual: true });
  h.resolveUnlock();
  await Promise.all([first, latest]);
  assert.deepEqual(h.requests, [naturalText]);
  assert.equal(h.played.length, 1);
}

// An existing gesture unlock is preserved; blocked playback can be tapped again.
{
  const h = createPlaybackHarness();
  h.render().unlockAudio(true);
  const play = h.render().playSpeech(naturalText, "", { manual: true });
  h.setBlocked(true);
  h.resolveUnlock();
  await play;
  assert.equal(h.render().speechState.status, "pending");
  h.setBlocked(false);
  await h.render().playPendingSpeech();
  assert.equal(h.render().speechState.status, "playing");
  assert.equal(h.requests.length, 1);
}

// A corrupt clip must be evicted. A subsequent manual retry can fetch a fresh one.
{
  const h = createPlaybackHarness();
  const play = h.render().playSpeech(naturalText, "", { manual: true });
  h.resolveUnlock();
  await play;
  h.decodeError();
  assert.equal(h.render().speechState.status, "");
  assert.equal(h.errors.at(-1), "Voice unavailable");
  await h.render().playSpeech(naturalText, "", { manual: true });
  assert.equal(h.requests.length, 2);
  assert.equal(h.render().speechState.status, "playing");
}

console.log("Speech playback unlock and Natural version regression checks passed.");
