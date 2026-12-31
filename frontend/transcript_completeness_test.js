// Offline regression for the recording hook. Use generated sound, a fake
// recognizer and a controlled clock, without a microphone or a provider.
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { shouldTrustBrowserTranscript, useAnswerRecording } from "./src/hooks/useAnswerRecording.js";
import { countTranscriptWords, recordingActivity, transcriptIsSparse } from "./src/utils/transcriptCompleteness.js";

const prefix = "This was a good day";
const fragment = "I remember the park";
const full = Array(20).fill("We walked around the park.").join(" ");
const practice = { phase: "part2_long", practice_mode: true };

function sound(seconds, active = time => time % 1 < 0.65) {
  const sampleRate = 8000;
  const samples = new Float32Array(seconds * sampleRate);
  // 50 ms blocks with a low steady background between bursts.
  for (let i = 0; i < seconds * 20; i++) {
    samples.fill(active((i + 0.5) / 20) ? 0.08 : 0.001, i * 400, (i + 1) * 400);
  }
  return { length: samples.length, sampleRate, numberOfChannels: 1, getChannelData: () => samples };
}

const long = sound(90);
const pauses = sound(90, t => t % 18 < 0.8);
const soft = sound(90);
const quietChannel = soft.getChannelData(0);
for (let i = 0; i < quietChannel.length; i++) quietChannel[i] *= 0.1;
quietChannel.fill(0.5, 0, 3 * soft.sampleRate);
const longActivity = recordingActivity(long, 5);
assert.equal(longActivity.activeSeconds, 58.5);
assert.ok(longActivity.tailSeconds > 50);
assert.equal(countTranscriptWords("I'm 21. Don’t count ' or ..."), 4);
assert.equal(shouldTrustBrowserTranscript(prefix, 90), false, "no decoder");
assert.equal(shouldTrustBrowserTranscript(prefix, 90, longActivity), false);
assert.equal(shouldTrustBrowserTranscript(prefix, 90, recordingActivity(soft, 90)), false,
  "a loud start cannot mask quieter speech through the rest of a recording");
assert.equal(shouldTrustBrowserTranscript(prefix, 90, recordingActivity(pauses, 73)), true);
assert.equal(shouldTrustBrowserTranscript("Yes", 1.4), true);
assert.equal(shouldTrustBrowserTranscript("Yes", 6), false);
assert.equal(shouldTrustBrowserTranscript(full, 90, recordingActivity(long, 89)), true);
assert.equal(transcriptIsSparse(30, 90, longActivity, "server"), false, "allow very slow answers");

function mount(options) {
  let recorder;
  function Probe() { recorder = useAnswerRecording(options); return null; }
  renderToStaticMarkup(createElement(Probe));
  return recorder;
}

async function check({
  duration = 90, decoded = long, caption = prefix, captionAt = duration, interim = false, droppedTail = false,
  replies = [], session = practice, draftOnly = false,
}, verify) {
  let time = 1000, recognition, decodes = 0, stopped = 0;
  const uploads = [], errors = [], delivered = [];
  Date.now = () => time;
  globalThis.window = {
    isSecureContext: true, setTimeout, clearTimeout,
    MediaRecorder: class {
      start() { this.state = "recording"; }
      stop() {
        this.ondataavailable({ data: new Blob([new Uint8Array(4096)]) });
        this.onstop();
      }
    },
    SpeechRecognition: class {
      start() { recognition = this; }
      stop() {
        // Several recognizers repeat the last result when stop is called.
        this.onresult({ results: this.results });
        this.onend();
      }
    },
    AudioContext: decoded && class {
      async decodeAudioData() { decodes++; return decoded; }
      async close() {}
    },
  };
  if (caption === null) delete window.SpeechRecognition;
  navigator.mediaDevices = { getUserMedia: async () => ({ getTracks: () => [{ stop() { stopped++; } }] }) };
  globalThis.fetch = async (path, { body }) => {
    assert.equal(path, "/api/transcribe");
    uploads.push(body.get("file"));
    const text = await replies.shift();
    assert.equal(typeof text, "string", "unexpected upload");
    return Response.json({ text });
  };
  const recorder = mount({
    session, draftOnly, maxSeconds: 120,
    onTranscribed: (text, seconds) => delivered.push({ text, seconds }),
    onError: error => errors.push(error),
  });
  try {
    assert.equal(await recorder.start(), true);
    time = 1000 + captionAt * 1000;
    if (recognition) {
      recognition.results = [{ 0: { transcript: caption }, isFinal: true }];
      if (interim) recognition.results.push({ 0: { transcript: "unfinished" }, isFinal: false });
      recognition.onresult({ results: recognition.results });
      if (droppedTail) {
        time = 1000 + (duration - 1) * 1000;
        recognition.onresult({ results: [...recognition.results, { 0: { transcript: "more words" }, isFinal: false }] });
      }
    }
    time = 1000 + duration * 1000;
    await Promise.all([recorder.stop(), recorder.stop()]);
    assert.equal(stopped, 1);
    assert.equal(recorder.getRecording().type, "audio/webm", "replay keeps the original");
    await verify({ recorder, uploads, errors, delivered });
    assert.equal(decodes, decoded ? 1 : 0);
    assert.equal(replies.length, 0);
    assert.doesNotMatch(JSON.stringify(window.__victoriaTranscriptionHistory), /good day|the park/);
  } finally {
    recorder.resetRecording();
  }
}

function incomplete(error) {
  assert.equal(error?.kind, "incomplete_transcript");
  assert.equal(error.canRetry, true);
}

const now = Date.now;
const original = ["window", "fetch", "navigator"].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]);
try {
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: { onLine: true, sendBeacon: () => true } });
  for (const options of [
    {}, // five final words even though recognition stays open for all 90 seconds
    { caption: full, captionAt: 50 }, // plausible length, but speech continues after progress stops
    { caption: full, captionAt: 50, droppedTail: true }, // late interim words disappear on stop
    { caption: full, interim: true }, // the last words have not become final
    { duration: 120, decoded: sound(120) },
  ]) {
    await check({ ...options, replies: [full] }, async ({ recorder, uploads, errors, delivered }) => {
      await recorder.retryLast();
      const seconds = options.duration || 90;
      assert.deepEqual(delivered, [{ text: full, seconds }]);
      assert.equal(errors.length, 0);
      assert.equal(uploads.length, 1);
      assert.equal(uploads[0].type, "audio/wav");
      assert.equal(uploads[0].size, 44 + seconds * 8000 * 2, "upload covers the entire answer");
    });
  }

  for (const options of [
    { duration: 2, decoded: sound(2), caption: "Yes" },
    { decoded: pauses, captionAt: 73 },
    { decoded: sound(90, t => t < 3), captionAt: 3 },
    { caption: full, captionAt: 89 },
  ]) {
    await check(options, ({ uploads, errors, delivered }) => {
      assert.deepEqual(delivered, [{ text: options.caption || prefix, seconds: options.duration || 90 }]);
      assert.equal(uploads.length + errors.length, 0, "no extra upload for pauses or a complete answer");
    });
  }

  await check({ replies: [fragment, "", full] }, async ({ recorder, uploads, errors, delivered }) => {
    incomplete(errors[0]);
    const original = recorder.getRecording();
    await Promise.all([recorder.retryLast(), recorder.retryLast()]);
    incomplete(errors[1]);
    await recorder.confirmTranscript();
    assert.equal(delivered.length, 0, "empty retry cannot confirm the earlier fragment");
    assert.equal(recorder.getRecording(), original);
    await recorder.retryLast();
    await recorder.retryLast();
    assert.equal(uploads.length, 3);
    assert.deepEqual(delivered, [{ text: full, seconds: 90 }]);
  });

  await check({ decoded: null, replies: [fragment] }, async ({ recorder, uploads, errors, delivered }) => {
    incomplete(errors[0]);
    assert.equal(delivered.length, 0);
    await Promise.all([recorder.confirmTranscript(), recorder.confirmTranscript(), recorder.retryLast()]);
    assert.deepEqual(delivered, [{ text: fragment, seconds: 90 }], "Practice explicit confirmation only");
    assert.equal(uploads.length, 1);
    assert.equal(uploads[0].type, "audio/webm");
  });

  for (const decoded of [long, null]) {
    const partial = full.split(" ").slice(0, 30).join(" ");
    await check({ decoded, caption: full, captionAt: 50, replies: [partial, full] },
      async ({ recorder, uploads, errors, delivered }) => {
        incomplete(errors[0]);
        assert.equal(delivered.length, 0, "a server result shorter than half the browser prefix needs a check");
        await recorder.retryLast();
        assert.equal(uploads.length, 2);
        assert.deepEqual(delivered, [{ text: full, seconds: 90 }]);
      });
  }

  const silentIntro = sound(2);
  silentIntro.getChannelData(0).fill(0);
  await check({ duration: 2, decoded: silentIntro }, ({ uploads, errors, delivered }) => {
    assert.equal(errors[0].kind, "silent", "a complete silent decode is still rejected");
    assert.equal(uploads.length + delivered.length, 0);
  });
  for (const decoded of [sound(2), silentIntro]) {
    await check({ decoded, replies: [full] }, ({ uploads, errors, delivered }) => {
      assert.equal(errors.length, 0, "a partial decode cannot establish silence");
      assert.equal(uploads[0].type, "audio/webm", "never upload a two-second WAV instead of the whole WebM");
      assert.deepEqual(delivered, [{ text: full, seconds: 90 }]);
    });
  }
  await check({ decoded: pauses, caption: null, replies: [prefix] }, ({ delivered, errors }) => {
    assert.deepEqual(delivered, [{ text: prefix, seconds: 90 }], "server-only with long pauses");
    assert.equal(errors.length, 0);
  });

  await check({ session: { ...practice, practice_mode: false }, replies: [fragment, full] },
    async ({ recorder, errors, delivered }) => {
      incomplete(errors[0]);
      await recorder.confirmTranscript();
      assert.equal(delivered.length, 0, "Mock has no manual transcript override");
      await recorder.retryLast();
      assert.deepEqual(delivered, [{ text: full, seconds: 90 }]);
    });
  await check({ session: "coach", draftOnly: true, replies: [fragment] }, ({ delivered, errors }) => {
    assert.deepEqual(delivered, [{ text: fragment, seconds: 90 }], "Coach still gets an editable draft");
    assert.equal(errors.length, 0);
  });

  await check({ replies: [prefix] }, async ({ recorder, errors, delivered }) => {
    incomplete(errors[0]);
    assert.equal(delivered.length, 0, "two identical five-word fragments are still incomplete");
    await recorder.start();
    await recorder.confirmTranscript();
    assert.equal(recorder.getRecording(), undefined, "re-recording retires the old answer");
    assert.equal(delivered.length, 0);
  });

  let release;
  const pending = new Promise(resolve => { release = resolve; });
  await check({ caption: null, replies: [fragment, pending] }, async ({ recorder, errors, delivered }) => {
    incomplete(errors[0]);
    const retry = recorder.retryLast();
    recorder.resetRecording();
    release(full);
    await retry;
    await recorder.confirmTranscript();
    await recorder.retryLast();
    assert.equal(recorder.getRecording(), undefined);
    assert.equal(delivered.length, 0);
    assert.equal(errors.length, 1, "a late retry never affects the next question");
  });
  console.log("Long answer completeness, pauses, retry and confirmation checks passed.");
} finally {
  Date.now = now;
  for (const [key, descriptor] of original) {
    if (descriptor) Object.defineProperty(globalThis, key, descriptor);
    else delete globalThis[key];
  }
}
