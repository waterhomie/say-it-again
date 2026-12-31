import assert from "node:assert/strict";
import test from "node:test";
import { MEMO_KEY, STORAGE_KEY } from "./src/config/appConfig.js";
import { initialState, SCREENS } from "./src/state/initialState.js";
import { buildSessionSnapshot, snapshotForStorage } from "./src/utils/sessionStorage.js";
import { createSessionStore } from "./src/utils/sessionStore.js";

class Storage extends Map {
  get length() { return this.size; }
  key(index) { return [...this.keys()][index] ?? null; }
  getItem(key) { return this.get(key) ?? null; }
  setItem(key, value) { this.set(key, String(value)); }
  removeItem(key) { this.delete(key); }
}

const tab = (localStorage = new Storage(), copy) => ({ localStorage, sessionStorage: new Storage(copy) });
const load = browser => createSessionStore(browser).load();
const blocked = () => { throw new Error("Storage unavailable"); };
const question = id => ({ ...initialState, session: { session_id: id, candidate_answers: [] }, screen: SCREENS.EXAM });
const draft = (id, draftText = "draft") => buildSessionSnapshot({ ...question(id), draftText, sheet: "type" });
const review = id => buildSessionSnapshot({
  ...question(id), session: { session_id: id, candidate_answers: [{ phase: "part1" }] },
  screen: SCREENS.REVIEW, activeTurnId: "turn", turns: [{ id: "turn", phase: "part1", feedback: { coaching: true } }],
});

await test("two home tabs start independent sessions, refresh their own, and clear only their own", () => {
  const a = tab(), b = tab(a.localStorage);
  const one = createSessionStore(a), two = createSessionStore(b);
  assert.equal(one.load().resume, null);
  assert.equal(two.load().resume, null);
  assert.equal(one.save(review("a")), null);
  assert.equal(two.save({ ...draft("b"), trainingMode: "mock" }), null);
  assert.equal(load(a).resume.reviewTurnId, "turn");
  assert.equal(load(b).resume.trainingMode, "mock");
  assert.equal(load(b).resume.session.session_id, "b");
  assert.equal(two.discard(), null);
  assert.equal(load(b).resume, null);
  assert.equal(load(a).resume.session.session_id, "a");
  assert.equal(load(tab(a.localStorage)).resume.session.session_id, "a");
});

await test("concurrent resumes, even cloned tabs, never write the original editor's slot", () => {
  const a = tab(), one = createSessionStore(a);
  one.save(draft("id", "first"));
  one.release({ persisted: true });
  const b = tab(a.localStorage, a.sessionStorage), two = createSessionStore(b);
  assert.equal(two.load().resume.draftText, "first");
  assert.equal(two.save(draft("id", "second")), "fork");
  two.dismiss();
  assert.equal(two.save(draft("id", "third")), null);
  assert.equal(one.save(review("id")), null);
  assert.equal(load(a).resume.reviewTurnId, "turn");
  assert.equal(load(b).resume.draftText, "third");
  assert.equal(one.discard(), null);
  assert.equal(load(b).resume.draftText, "third");
});

await test("reload handoff, stale save after retry, and stale clear protect the newer record", () => {
  const a = tab(), first = createSessionStore(a);
  first.save(draft("id"));
  first.release();
  const latest = createSessionStore(a), b = tab(a.localStorage), stale = createSessionStore(b);
  const staleExit = createSessionStore(tab(a.localStorage));
  for (const page of [latest, stale, staleExit]) assert.equal(page.load().resume.draftText, "draft");
  a.localStorage.setItem = blocked;
  assert.equal(stale.save(draft("id", "waiting")), "save");
  delete a.localStorage.setItem;
  assert.equal(latest.save(review("id")), null);
  assert.equal(a.localStorage.size, 1);
  assert.equal(stale.retry(), "fork");
  assert.equal(staleExit.discard(), null);
  assert.equal(load(a).resume.reviewTurnId, "turn");
  assert.equal(load(b).resume.draftText, "waiting");
});

await test("legacy single-key saves survive failed migration and the first draft until accepted", () => {
  const a = tab(), local = a.localStorage;
  local.setItem(STORAGE_KEY, JSON.stringify({ version: 1, ...review("old") }));
  const page = createSessionStore(a);
  const old = page.load().resume;
  const next = question("new");
  assert.equal(page.save(snapshotForStorage(next, old)), null);
  assert.equal(load(a).resume.session.session_id, "old");
  const drafting = snapshotForStorage({ ...next, draftText: "new" }, old);
  local.setItem = blocked;
  assert.equal(page.save(drafting), "save");
  assert.ok(local.has(STORAGE_KEY));
  delete local.setItem;
  assert.equal(page.retry(), null);
  assert.ok(!local.has(STORAGE_KEY));
  assert.equal(load(a).resume.previous.session.session_id, "old");
  assert.equal(page.discard(old), null);
  assert.equal(load(a).resume.session.session_id, "old");
  page.save(drafting);
  page.save(review("new"));
  assert.equal(load(a).resume.previous, undefined);
  assert.equal(local.size, 1);
  assert.doesNotMatch([...local.values()].join(""), /"old"/);
});

await test("retry saves only the newest in-memory answer and never persists recordings or extra tab data", () => {
  const a = tab(), page = createSessionStore(a);
  page.save(draft("id", "saved"));
  a.localStorage.setItem = blocked;
  assert.equal(page.save(draft("id", "first failed edit")), "save");
  const pending = buildSessionSnapshot({
    ...question("id"), busy: "sending", recording: "private-clip", recordings: ["private-clip"],
    marking: { transcript: "latest", source: "audio", duration: 5, clip: "private-clip" },
  });
  assert.equal(page.save(pending), "save");
  assert.equal(load(a).resume.draftText, "saved");
  assert.equal(page.retry(), "save");
  delete a.localStorage.setItem;
  assert.equal(page.retry(), null);
  assert.deepEqual(load(a).resume.pendingAnswer, { answer: "latest", source: "audio", duration: 5 });
  page.save(buildSessionSnapshot({
    ...question("id"), pendingAnswer: { ...pending.pendingAnswer, recording: "private-clip" },
  }));
  assert.doesNotMatch([...a.localStorage.values()].join(""), /private-clip/);
  assert.doesNotMatch([...a.sessionStorage.values()].join(""), /latest|private-clip|saved/);
});

await test("blocked storage, invalid snapshots, and failed pointer updates cannot erase healthy saves", () => {
  const a = tab(), page = createSessionStore(a);
  page.save(review("healthy"));
  const key = [...a.localStorage.keys()][0];
  const original = a.localStorage.getItem(key);
  a.localStorage.getItem = blocked;
  assert.equal(load(a).issue, "load");
  assert.equal(page.save(draft("healthy")), "save");
  delete a.localStorage.getItem;
  assert.equal(a.localStorage.getItem(key), original);
  const b = tab(a.localStorage), other = createSessionStore(b);
  b.sessionStorage.setItem = blocked;
  assert.equal(other.save(draft("different")), "save");
  assert.equal(a.localStorage.size, 1);
  delete b.sessionStorage.setItem;
  assert.equal(other.retry(), null);
  const corrupt = '{"session":{"session_id":"invalid"},"turns":[null]}';
  a.localStorage.setItem(key, corrupt);
  assert.equal(load(a).issue, "load");
  assert.equal(load(a).resume, null);
  assert.equal(load(b).resume.session.session_id, "different");
  assert.equal(page.save(draft("healthy")), "fork");
  assert.equal(a.localStorage.getItem(key), corrupt);
  assert.equal(load(b).resume.session.session_id, "different");
});

await test("an invalid replacement or silently ignored write never retires the last working save", () => {
  const a = tab(), page = createSessionStore(a);
  page.save(review("original"));
  assert.equal(page.save({ session: {} }), "save");
  assert.equal(load(a).resume.session.session_id, "original");
  for (const storage of [a.localStorage, a.sessionStorage]) {
    storage.setItem = () => {};
    assert.equal(page.save(draft("replacement")), "save");
    delete storage.setItem;
    assert.equal(load(a).resume.session.session_id, "original");
  }
  assert.equal(page.retry(), null);
  assert.equal(load(a).resume.session.session_id, "replacement");
});

await test("failed clear is visible, retryable and conditional on the same bytes", () => {
  const a = tab(), page = createSessionStore(a);
  page.save(draft("id"));
  a.localStorage.removeItem = blocked;
  assert.equal(page.discard(), "clear");
  assert.equal(load(a).resume, null);
  a.localStorage.removeItem = () => {};
  assert.equal(page.retry(), "clear");
  delete a.localStorage.removeItem;
  assert.equal(page.retry(), null);
  assert.equal(a.localStorage.size, 0);
  page.save(draft("id"));
  a.localStorage.removeItem = blocked;
  assert.equal(page.discard(), "clear");
  const key = [...a.localStorage.keys()][0];
  a.localStorage.setItem(key, "different");
  delete a.localStorage.removeItem;
  assert.equal(page.retry(), null);
  assert.equal(a.localStorage.getItem(key), "different");
});

await test("home binds the loaded recap to this tab without writing it back to another editor", () => {
  const a = tab(), owner = createSessionStore(a);
  const waiting = { ...review("a"), atRecap: true, report: "" };
  owner.save(waiting);
  const b = tab(a.localStorage), reader = createSessionStore(b);
  assert.equal(reader.load().resume.atRecap, true);
  assert.equal(reader.attach(), null);
  owner.save({ ...waiting, report: "finished" });
  createSessionStore(tab(a.localStorage)).save(draft("b"));
  assert.equal(load(b).resume.report, "finished");
  assert.equal(reader.save({ ...waiting, report: "late" }), "fork");
  assert.equal(load(a).resume.report, "finished");
  assert.equal(load(b).resume.report, "late");
});

await test("failure to write the tab pointer does not prevent removing a private save", () => {
  const a = tab(), page = createSessionStore(a);
  page.save(draft("id"));
  a.sessionStorage.setItem = blocked;
  assert.equal(page.discard(), "clear");
  assert.equal(a.localStorage.size, 0);
  delete a.sessionStorage.setItem;
  assert.equal(page.retry(), null);
  assert.equal(load(a).resume, null);
});

await test("retention only affects this app's closed saves and expired entries", () => {
  const local = new Storage([[MEMO_KEY, "memo"], ["say-it-again:coach:v1:paused", "coach"]]);
  const a = tab(local), active = createSessionStore(a);
  active.save(draft("active"));
  for (let i = 0; i < 12; i++) {
    const page = createSessionStore(tab(local));
    page.save(draft("s" + i));
    page.release();
  }
  assert.equal(load(a).resume.session.session_id, "active");
  assert.ok(local.size <= 8 + 1 + 2);
  const key = [...local.keys()].at(-1);
  const expired = { ...JSON.parse(local.getItem(key)), savedAt: new Date(Date.now() - 7 * 86_400_000).toISOString() };
  local.setItem(key, JSON.stringify(expired));
  active.attach();
  assert.equal(local.getItem(key), null);
  assert.equal(local.getItem(MEMO_KEY), "memo");
  assert.equal(local.getItem("say-it-again:coach:v1:paused"), "coach");
});
