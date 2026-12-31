import assert from "node:assert/strict";
import { test } from "node:test";
import { buildLesson, compareLesson, recentLessons, selectTarget } from "./src/coach/memory.js";
import {
  claimCoachTab, readDraft, readMemory, subscribeCoachStorage, updateMemory, writeDraft,
} from "./src/coach/storage.js";

const day = 86_400_000;
const now = new Date().setHours(0, 0, 0, 0);
const earlier = now - 3 * day;
const learner = (text, id = "mine") => ({ id, role: "user", source: "typed", text });
const clara = (text, cue = "none") => ({ id: "clara", role: "assistant", text, cue });
const first = {
  session_id: "a", messages: [learner("I listen to jazz. It help me relax.")],
  note: {
    summary: "You talked about music.", turn_id: "mine", quote: "It help me relax.",
    kind: "fix", suggestion: "It helps me relax.", explanation: "Use helps after it.",
    skill: "agreement", result: "needs_work", context: "music",
  },
};
const second = {
  session_id: "b", focus: "agreement",
  messages: [clara("How do you unwind?"), learner("I go swimming because it helps me relax.")],
  note: {
    summary: "You described your swimming routine.", turn_id: "mine",
    quote: "I go swimming because it helps me relax.", kind: "observation",
    skill: "agreement", result: "used", context: "swimming",
  },
};
const old = buildLesson(first, earlier);
const current = buildLesson(second, now);
const memory = (...lessons) => ({ enabled: true, lessons });

await test("Across three skills, distinguish prompting from independent use on later days", () => {
  const start = new Date(2025, 0, 5, 12).getTime();
  for (const [skill, phrases] of Object.entries({
    agreement: ["It helps me concentrate.", "It helps me relax.", "It helps me spot mistakes."],
    story: ["We missed the bus, so we walked.", "It rained, so we played inside.", "I missed a call, so I rang back."],
    reason: ["I prefer the tram because it is cheaper.", "I like pottery because it is quiet.", "I cook because it saves money."],
  })) {
    function observation(index, days, assisted = false) {
      const quote = phrases[index];
      const timestamp = start + days * day;
      return buildLesson({
        session_id: skill + days, sentAt: { mine: timestamp },
        messages: [learner(quote)], helps: assisted ? [{ before_id: "mine", cue: skill }] : [],
        note: { summary: "A short conversation.", turn_id: "mine", quote, kind: "observation",
          skill, result: "used", context: ["travel", "hobbies", "home"][index] },
      }, timestamp);
    }
    const assisted = observation(0, 0, true);
    assert.equal(assisted.result, "supported");
    assert.equal(selectTarget(memory(assisted), start + day), skill);
    const independent = observation(1, 1);
    assert.equal(compareLesson(memory(assisted), independent)?.previous.id, assisted.id);
    assert.equal(compareLesson(memory(assisted), { ...independent, source: "speech" }), null);
    assert.equal(compareLesson(memory(assisted), observation(1, 2, true)), null);
    assert.equal(selectTarget(memory(independent, assisted), start + 2 * day), null);
    assert.equal(selectTarget(memory(independent, assisted), start + 5 * day), skill);
    const repeated = observation(2, 5);
    assert.equal(selectTarget(memory(repeated, independent, assisted), start + 10 * day), null);
    assert.equal(selectTarget(memory(repeated, independent, assisted), start + 20 * day), skill);
    assert.deepEqual(recentLessons([assisted, independent, repeated], start + 36 * day), []);
  }
});

await test("An invitation is just a skill name. Only verified, cross-day use earns a comparison.", () => {
  assert.equal(selectTarget(memory(old), now), "agreement");
  assert.equal(selectTarget(memory(), now), null);
  assert.equal(selectTarget({ enabled: false, lessons: [old] }, now), null);
  assert.equal(compareLesson({ enabled: false, lessons: [old] }, current), null);
  assert.equal(compareLesson(memory(old), current).previous.quote, first.note.quote);
  assert.equal(compareLesson(memory(current, old), current).previous.id, "a");
  for (const changed of [
    { id: old.id }, { context: "music" }, { context: "other" }, { quote: old.quote },
    { savedAt: earlier + 1 }, { source: "speech" }, { source: "edited" }, { skill: "story" },
    { quote: "Swimming clears my head." }, { result: "none" }, { result: "supported" },
  ]) assert.equal(compareLesson(memory(old), { ...current, ...changed }), null);
});

await test("Only the confirmed original turn can support a note", () => {
  for (const messages of [
    [], [clara(second.note.quote)], [learner("Not the quoted answer.")],
    [learner(second.note.quote), learner("Changed version.")],
    [{ ...learner(second.note.quote), pending: true }], [{ ...learner(second.note.quote), confirmed: false }],
    [learner("Another turn.", "other"), { ...clara(second.note.quote), id: "mine" }],
  ]) assert.equal(buildLesson({ ...second, messages }), null);
  const ungraded = buildLesson({ ...second, note: { summary: "We chatted about swimming." } });
  assert.equal(ungraded.skill, null);
  assert.equal(ungraded.result, "none");
  assert.equal(selectTarget(memory(ungraded)), null);
  const alternative = buildLesson({ ...first, note: { ...first.note, kind: "wording" } });
  assert.equal(alternative.kind, "wording");
  assert.equal(alternative.result, "none");
  assert.equal(selectTarget(memory(alternative)), null);
});

await test("Exposure is evaluated in message order, including private help and demonstrations", () => {
  const after = learner("And you?", "next");
  const help = (before_id, cue) => buildLesson({
    ...second, messages: [...second.messages, after], helps: [{ before_id, cue }],
  }).result;
  assert.equal(help("mine", "agreement"), "supported");
  assert.equal(help("mine", "other"), "supported");
  assert.equal(help("unknown", "agreement"), "supported");
  assert.equal(help("next", "agreement"), "used");
  assert.equal(help("mine", "story"), "used");
  const reply = learner(second.note.quote);
  const model = clara("For example, " + second.note.quote.toLowerCase());
  for (const prompt of [model, clara("Try it helps.", "agreement"), clara("It helps to slow down.")]) {
    assert.equal(buildLesson({ ...second, messages: [prompt, reply] }).result, "supported");
    assert.equal(buildLesson({ ...second, messages: [reply, prompt] }).result, "used");
  }
});

await test("Agreement links the repaired subject and verb, not an unrelated word ending in s", () => {
  for (const [quote, suggestion] of [
    ["She have time.", "She has time."], ["My brother study law.", "My brother studies law."],
    ["He usually watch it.", "He usually watches it."], ["It go well.", "It goes well."],
  ]) {
    const fixed = buildLesson({ ...first, messages: [learner(quote)], note: { ...first.note, quote, suggestion } }, earlier);
    const example = buildLesson({
      ...second, messages: [learner(suggestion)], note: { ...second.note, quote: suggestion },
    }, now);
    assert.equal(fixed.result, "needs_work");
    assert.equal(compareLesson(memory(fixed), example)?.previous.id, fixed.id);
  }
  for (const [quote, suggestion] of [
    ["She have time.", "She haves time."], ["It help me.", "She helps me."],
    ["Does it help?", "Does it helps?"], ["I suggest that he study.", "I suggest that he studies."],
  ]) {
    const note = buildLesson({ ...first, messages: [learner(quote)], note: { ...first.note, quote, suggestion } });
    assert.equal(note.result, "none");
  }
  const clipped = buildLesson({ ...first, messages: [learner("Does it help?")],
    note: { ...first.note, quote: "it help", suggestion: "it helps" } });
  assert.equal(clipped.result, "none");
  assert.equal(compareLesson(memory(old), { ...current, quote: "She knows what helps me relax." }), null);
  assert.equal(compareLesson(memory(old), { ...current, quote: "He helps me with work." })?.previous.id, old.id);
});

await test("A delayed note uses the original learner message time, not the time the note was opened", () => {
  const past = buildLesson({ ...first, sentAt: { mine: earlier } }, now - 1);
  const sameDay = buildLesson({ ...second, sentAt: { mine: earlier + 1 } }, now);
  const later = buildLesson({ ...second, sentAt: { mine: now } }, now);
  assert.equal(compareLesson(memory(old), sameDay), null);
  assert.equal(compareLesson(memory(past), later)?.previous.id, old.id);
  assert.equal(compareLesson(memory(past), { ...later, savedAt: now - 2, sentAt: now - day })?.previous.id, old.id);
  assert.equal(compareLesson(memory({ ...past, sentAt: earlier + 2 }), sameDay), null);
  const delayed = buildLesson({ ...second, sentAt: { mine: now - day } }, now);
  assert.equal(selectTarget(memory(past, delayed), now + 2 * day), "agreement");
  assert.equal(recentLessons([past], now + 29 * day).length, 1);
  assert.equal(recentLessons([past], now + 30 * day).length, 0);
  const bad = [{}, { next: earlier }, { mine: 0 }, { mine: null }, { mine: "123" }, { mine: now + 1 }];
  for (const sentAt of bad) {
    const unknown = buildLesson({ ...second, sentAt, note: { ...second.note, sentAt: now } }, now);
    assert.equal(unknown.sentAt, null);
    assert.equal(unknown.skill, null);
    assert.equal(unknown.result, "none");
    assert.equal(compareLesson(memory(old), unknown), null);
    assert.equal(selectTarget(memory(buildLesson({ ...first, sentAt }, now)), now), null);
  }
});

await test("Saving on two dates does not turn same-day attempts into repeated evidence", () => {
  const difficulty = { ...old, sentAt: earlier };
  const latest = { ...old, id: "next", sentAt: earlier + 1, savedAt: now - day, quote: "It help me focus." };
  const reason = { ...current, kind: "observation", skill: "reason", result: "supported", focus: null };
  assert.equal(selectTarget(memory(difficulty, latest, reason), now), "reason");
  assert.equal(selectTarget(memory(difficulty, { ...latest, sentAt: earlier + day }, reason), now), "agreement");
  const use = { ...current, context: "walking", sentAt: now - day, quote: "It helps me rest." };
  const other = { ...current, id: "other", savedAt: now - day, sentAt: now - day };
  assert.equal(selectTarget(memory(difficulty, use, other), now + 2 * day), "agreement");
  assert.equal(selectTarget(memory(difficulty, use, { ...other, sentAt: now - 2 * day }), now + 2 * day), null);
});

await test("A directly requested ending or reason can be practised but not credited as spontaneous", () => {
  for (const [skill, question, quote] of [
    ["story", "What happened next?", "It rained, so we went indoors."],
    ["reason", "Why?", "I cycle because I hate traffic."],
  ]) {
    const note = { ...second.note, skill, quote, context: "weekend" };
    const prompted = buildLesson({
      ...second, note, messages: [clara(question, skill), learner(quote)],
    }, now);
    const solo = buildLesson({ ...second, note, messages: [learner(quote)] }, now);
    const previous = { ...old, skill, kind: "observation", result: "supported" };
    assert.equal(prompted.result, "supported");
    assert.equal(compareLesson(memory(previous), prompted), null);
    assert.equal(compareLesson(memory(previous), solo).previous.id, old.id);
  }
});

await test("Repeated difficulties are prioritised; a skipped one-off does not become a recurring task", () => {
  const reason = {
    ...old, id: "r", skill: "reason", savedAt: earlier + day, kind: "observation", result: "supported",
  };
  const again = { ...old, id: "c", savedAt: earlier - day, quote: "It help me rest." };
  assert.equal(selectTarget(memory(old, reason), now), "reason");
  assert.equal(selectTarget(memory(old, again, reason), now), "agreement");
  assert.equal(selectTarget(memory(old, { ...again, quote: old.quote }, reason), now), "reason");
  assert.equal(selectTarget(memory(old, { ...again, savedAt: earlier + 1 }, reason), now), "reason");
  const skipped = buildLesson({ ...second, note: { summary: "We chose another topic." } }, now);
  assert.equal(selectTarget(memory(skipped, old), now), null);
  assert.equal(selectTarget(memory(skipped, old, reason), now), "reason");
  const different = { ...current, quote: "Swimming clears my head." };
  assert.equal(selectTarget(memory(different, old), now + 5 * day), null);
});

await test("A prompted attempt cannot immediately schedule the same aim again today", () => {
  const assisted = { ...current, result: "supported" };
  assert.equal(selectTarget(memory(old, assisted), now + 3600000), null);
  assert.equal(selectTarget(memory(old, assisted), now + day), "agreement");
});

await test("Cooldown requires two separate days and contexts; a new difficulty may be revisited", () => {
  const another = {
    ...current, id: "d", savedAt: now - day, context: "reading", quote: "It helps me sleep.",
  };
  assert.equal(selectTarget(memory(old, current), now + day), null);
  assert.equal(selectTarget(memory(old, current), now + 4 * day), "agreement");
  assert.equal(selectTarget(memory(old, current, another), now + 13 * day), null);
  assert.equal(selectTarget(memory(old, current, another), now + 14 * day), "agreement");
  const last = { ...another, id: "latest", savedAt: now + 1, quote: "It helps me concentrate." };
  assert.equal(selectTarget(memory(old, current, another, last), now + 4 * day), null);
  assert.equal(selectTarget(memory(old, current, { ...another, context: current.context }), now + 4 * day), "agreement");
  assert.equal(selectTarget(memory(old, current, { ...another, savedAt: now }), now + 4 * day), "agreement");
  assert.equal(selectTarget(memory(old, current, another, { ...old, id: "new", savedAt: now + day }), now + day), "agreement");
});

await test("Keep at most twenty recent lessons, with one record per conversation", () => {
  const items = Array.from({ length: 25 }, (_, i) => ({ ...old, id: "s" + i, savedAt: now - i * day }));
  const kept = recentLessons([null, old, current, ...items, old], now);
  assert.equal(kept.length, 20);
  assert.equal(kept.filter(item => item.id === old.id).length, 1);
  assert.ok(!kept.some(item => item.id === "s24"));
  assert.deepEqual(recentLessons([old], earlier + 30 * day), []);
  assert.equal(selectTarget(memory(old), earlier + 30 * day), null);
  assert.equal(compareLesson(memory(old), { ...current, savedAt: earlier + 30 * day }), null);
});

class FakeStorage extends Map {
  getItem(key) { return this.get(key) ?? null; }
  setItem(key, value) { this.set(key, value); }
  removeItem(key) { this.delete(key); }
}

function browser(t) {
  const window = Object.assign(new EventTarget(), { sessionStorage: new FakeStorage(), localStorage: new FakeStorage() });
  const previous = Object.getOwnPropertyDescriptor(globalThis, "window");
  globalThis.window = window;
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, "window", previous);
    else delete globalThis.window;
  });
  return window;
}

await test("No persistence by default. History is bounded to displayed fields and explicit consent.", t => {
  const { localStorage } = browser(t);
  const empty = readMemory();
  assert.equal(empty.enabled, false);
  updateMemory(empty, { save: old });
  assert.equal(localStorage.size, 0);
  const saved = updateMemory(empty, {
    enabled: true, save: { ...old, raw: "internal content", messages: first.messages,
      help: "private question", helps: [{ before_id: "mine", cue: "other" }] },
  });
  assert.equal(saved.lessons.length, 1);
  assert.equal(updateMemory(saved, { save: old }).lessons.length, 1);
  const raw = [...localStorage.values()].join("");
  assert.doesNotMatch(raw, /internal content|private question|I listen to jazz|messages|before_id/);
  const sensitive = buildLesson({ ...first, note: { ...first.note, summary: "Contact test@example.org" } });
  assert.equal(sensitive.quote, "");
  assert.equal(sensitive.skill, null);
  assert.doesNotMatch(JSON.stringify(sensitive), /@/);
});

await test("Revoking access, forgetting a source and clearing invalidate in-flight writes and derived comparisons", t => {
  const { localStorage } = browser(t);
  const older = { ...old, id: "older", savedAt: earlier - day };
  let saved = updateMemory(readMemory(), { enabled: true, save: older });
  saved = updateMemory(saved, { save: old });
  saved = updateMemory(saved, { save: current });
  const newer = { ...current, id: "newer", savedAt: now + 1, result: "supported" };
  saved = updateMemory(saved, { save: newer });
  assert.equal(compareLesson(saved, current).previous.id, old.id);
  const disabled = updateMemory(saved, { enabled: false });
  assert.equal(compareLesson(disabled, current), null);
  assert.equal(disabled.lessons.length, 4);
  assert.equal(updateMemory(saved, { enabled: true, save: old }).error, "conflict");
  const forgotten = updateMemory(disabled, { enabled: true, forget: old.id });
  assert.equal(forgotten.lessons.length, 3);
  assert.equal(compareLesson(forgotten, current), null);
  assert.equal(updateMemory(disabled, { save: old }).error, "conflict");
  const cleared = updateMemory(forgotten, { clear: true });
  assert.deepEqual(cleared.lessons, []);
  assert.equal(updateMemory(forgotten, { save: old }).error, "conflict");
  assert.equal(readMemory().lessons.length, 0);
  assert.doesNotMatch([...localStorage.values()].join(""), /previousId|before_id|relax/);
});

await test("Refresh, explicit pause, stale focus and exam snapshots are separate", t => {
  const { localStorage, sessionStorage } = browser(t);
  const examKey = "examiner-victoria-v4-state";
  localStorage.setItem(examKey, "exam-data");
  const saved = updateMemory(readMemory(), { enabled: true, save: old });
  const draft = { session_id: "b", messages: second.messages, draft: "Half a sentence", caret: [3, 4, 0],
    helps: [], focus: "agreement", revision: saved.revision, pending: "reply" };
  assert.ok(writeDraft(draft));
  assert.equal(sessionStorage.size, 1);
  assert.equal(readDraft(true), null);
  assert.deepEqual(readDraft(), draft);
  assert.ok(writeDraft(draft, true));
  assert.equal(writeDraft({ ...draft, session_id: "another-tab" }, true), false);
  assert.ok(writeDraft(null));
  assert.equal(readDraft(), null);
  assert.deepEqual(readDraft(true), draft);
  updateMemory(saved, { clear: true });
  assert.deepEqual(readDraft(true), { ...draft, focus: null, focusReleased: true });
  const pausedKey = [...localStorage.keys()].find(key => key.endsWith("paused"));
  localStorage.setItem(pausedKey, JSON.stringify({ snapshot: draft, savedAt: Date.now() - 7 * day }));
  assert.equal(readDraft(true), null);
  assert.equal(localStorage.getItem(pausedKey), null);
  localStorage.setItem(pausedKey, "{not-json");
  assert.equal(readDraft(true), null);
  assert.ok(writeDraft(draft, true));
  assert.equal(localStorage.getItem(examKey), "exam-data");
});

await test("Storage errors report failure without pretending consent or deletion succeeded", t => {
  const { localStorage } = browser(t);
  const actual = updateMemory(readMemory(), { enabled: true, save: old });
  localStorage.setItem = () => { throw new Error("Quota exceeded"); };
  assert.equal(updateMemory(actual, { save: current }).error, "unavailable");
  assert.equal(updateMemory(actual, { clear: true }).error, "privacy");
  assert.equal(readMemory().lessons.length, 1);
  assert.equal(writeDraft({ session_id: "a", messages: [], draft: "" }, true), false);
  localStorage.getItem = () => { throw new Error("Storage blocked"); };
  assert.equal(readMemory().enabled, false);
  assert.equal(updateMemory(actual, { enabled: true }).error, "privacy");
  assert.equal(readDraft(true), null);
});

await test("A failed privacy change blocks saving, targeting and comparison even after a page reload", t => {
  const { localStorage, sessionStorage } = browser(t);
  for (const action of [{ enabled: false }, { forget: old.id }, { clear: true }]) {
    const saved = updateMemory(readMemory(), { enabled: true, save: old });
    assert.equal(selectTarget(saved), "agreement");
    writeDraft({ session_id: "draft", messages: [], draft: "", focus: "agreement", revision: saved.revision });
    localStorage.setItem = () => { throw new Error("Quota exceeded"); };
    const failed = updateMemory(saved, action);
    assert.equal(failed.error, "privacy");
    assert.equal(failed.enabled, false);
    assert.equal(failed.lessons[0].quote, old.quote);
    assert.equal(selectTarget(readMemory()), null);
    assert.equal(compareLesson(readMemory(), current), null);
    assert.equal(readDraft().focus, null);
    assert.doesNotMatch([...sessionStorage.values()].join(""), /jazz|relax/);
    globalThis.window = Object.assign(new EventTarget(), { sessionStorage, localStorage });
    assert.deepEqual(readMemory(), failed);
    delete localStorage.setItem;
    assert.equal(updateMemory(saved, { enabled: true, save: current }).error, "privacy");
    assert.equal(updateMemory(readMemory(), { save: current }).error, "privacy");
    const recovered = updateMemory(readMemory(), { retry: true });
    assert.equal(recovered.error, null);
    assert.equal(recovered.enabled, action.enabled !== false);
    assert.equal(recovered.lessons.length, action.enabled === false ? 1 : 0);
    assert.equal(updateMemory(saved, { save: current }).error, "conflict");
    assert.equal([...sessionStorage.keys()].some(key => key.endsWith(":privacy")), false);
  }
});

await test("A read failure and denied session storage still allow one explicit retry once available", t => {
  const { localStorage, sessionStorage } = browser(t);
  const saved = updateMemory(readMemory(), { enabled: true, save: old });
  localStorage.getItem = sessionStorage.setItem = () => { throw new Error("Denied"); };
  const failed = updateMemory(saved, { forget: old.id });
  assert.equal(failed.error, "privacy");
  delete localStorage.getItem;
  assert.equal(readMemory().enabled, false);
  const recovered = updateMemory(failed, { retry: true });
  assert.equal(recovered.error, null);
  assert.equal(recovered.lessons.length, 0);
});

await test("A pending deletion can be combined with revocation and cannot revive old evidence", t => {
  const { localStorage } = browser(t);
  let saved = updateMemory(readMemory(), { enabled: true, save: old });
  saved = updateMemory(saved, { save: current });
  localStorage.setItem = () => { throw new Error("Quota exceeded"); };
  const failed = updateMemory(saved, { forget: old.id });
  const off = updateMemory(failed, { enabled: false });
  assert.equal(off.error, "privacy");
  delete localStorage.setItem;
  const recovered = updateMemory(off, { retry: true });
  assert.equal(recovered.enabled, false);
  assert.equal(recovered.lessons.length, 1);
  assert.equal(recovered.lessons[0].previousId, null);
  assert.doesNotMatch([...localStorage.values()].join(""), /It help me|before_id/);
});

await test("Prune stale references to forgotten lessons even in existing storage", t => {
  const { localStorage } = browser(t);
  const saved = updateMemory(readMemory(), { enabled: true, save: current });
  const key = [...localStorage.keys()][0];
  localStorage.setItem(key, JSON.stringify({
    ...saved, lessons: [{ ...saved.lessons[0], previousId: "removed", before_id: "removed", comparison: old }],
  }));
  assert.equal(readMemory().lessons[0].previousId, null);
  assert.doesNotMatch(localStorage.getItem(key), /removed|before_id|It help me/);
});

await test("Failure to read existing data never authorises replacing it", t => {
  const { localStorage } = browser(t);
  const state = updateMemory(readMemory(), { enabled: true, save: old });
  const draft = { session_id: "owner", messages: [], draft: "First draft", focus: "agreement", revision: state.revision };
  writeDraft(draft, true);
  writeDraft(draft);
  const snapshot = [...localStorage.entries()];
  localStorage.getItem = () => { throw new Error("Read blocked"); };
  assert.equal(readDraft().focus, null);
  assert.equal(writeDraft({ ...draft, session_id: "another" }, true), false);
  assert.equal(writeDraft(null, true), false);
  assert.equal(updateMemory(state, { save: current }).error, "unavailable");
  assert.deepEqual([...localStorage.entries()], snapshot);
});

await test("Other-tab changes trigger a fresh read unless unsubscribed", t => {
  const win = browser(t);
  let notifications = 0;
  const unsub = subscribeCoachStorage(() => { notifications++; });
  const notify = key => win.dispatchEvent(Object.assign(new Event("storage"), { key }));
  updateMemory(readMemory(), { enabled: true });
  notify("examiner-victoria-v4-state");
  notify([...win.localStorage.keys()][0]);
  notify(null);
  assert.equal(notifications, 2);
  unsub();
  notify(null);
  assert.equal(notifications, 2);
});

await test("A queued tab only starts writing after the first editor releases its lock", async t => {
  const previous = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, "navigator", previous);
    else delete globalThis.navigator;
  });
  const navigator = {};
  Object.defineProperty(globalThis, "navigator", { value: navigator, configurable: true });
  const fallback = [];
  claimCoachTab(value => fallback.push(value))();
  assert.deepEqual(fallback, [true]);
  let queue;
  navigator.locks = {
    request(key, { signal, ifAvailable }, acquired) {
      assert.match(key, /coach/);
      if (ifAvailable && queue) return acquired(null);
      queue = (queue || Promise.resolve()).then(() => {
        if (!signal?.aborted) return acquired({ name: key });
      });
      return queue;
    },
  };
  const ownership = [];
  const first = claimCoachTab(value => { ownership.push(value ? 1 : "flash"); });
  const cancelled = claimCoachTab(value => { if (value) ownership.push(2); });
  const third = claimCoachTab(value => { if (value) ownership.push(3); });
  await Promise.resolve();
  assert.deepEqual(ownership, [1]);
  cancelled();
  first();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(ownership, [1, 3]);
  third();
  await queue;
  Object.defineProperty(navigator, "locks", { get() { throw new Error("Unavailable"); } });
  const restricted = [];
  claimCoachTab(value => restricted.push(value))();
  assert.deepEqual(restricted, [true]);
});
