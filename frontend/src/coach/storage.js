import { compareLesson, lessonFields, recentLessons } from "./memory.js";

// Coach never reads or migrates the exam session and memo.
const PREFIX = "say-it-again:coach:v1:";
const MEMORY = PREFIX + "lessons";
const PRIVACY = PREFIX + "privacy";
const ACTIVE = PREFIX + "active";
const PAUSED = PREFIX + "paused";
const DRAFT_LIFETIME = 7 * 86_400_000;

function emptyMemory(error = null) {
  return { enabled: false, revision: "", lessons: [], error };
}

function newRevision() {
  return globalThis.crypto?.randomUUID?.() ?? Date.now().toString(36) + Math.random().toString(36).slice(2);
}

function persist(memory) {
  const { enabled, lessons } = memory;
  const next = { enabled, lessons, revision: newRevision() };
  window.localStorage.setItem(MEMORY, JSON.stringify(next));
  return { ...next, error: null };
}

function storedMemory(prune = true) {
  try {
    const raw = window.localStorage.getItem(MEMORY);
    if (!raw) return emptyMemory();
    const data = JSON.parse(raw);
    if (typeof data?.revision !== "string" || typeof data.enabled !== "boolean"
      || !Array.isArray(data.lessons)) return emptyMemory("unavailable");
    const lessons = recentLessons(data.lessons);
    const current = { enabled: data.enabled, revision: data.revision, lessons, error: null };
    const staleLinks = data.lessons.some(item =>
      (item?.previousId && !lessons.some(note => note.id === item.previousId)) || item?.before_id || item?.comparison);
    if (prune && (lessons.length !== data.lessons.length || staleLinks) && window.localStorage.getItem(MEMORY) === raw) {
      try { return persist(current); }
      catch { return current; } // Still allow explicit removal when automatic pruning cannot write.
    }
    return current;
  } catch {
    return emptyMemory("unavailable");
  }
}

// Failed revocation must still stop coaching in this tab. Only remember the
// requested operation and source IDs for retry, never another copy of the notes.
const privacyByTab = new WeakMap();

function pendingPrivacy() {
  const tab = globalThis.window;
  if (!tab) return null;
  if (privacyByTab.has(tab)) return privacyByTab.get(tab);
  try {
    const action = JSON.parse(tab.sessionStorage.getItem(PRIVACY));
    if (Array.isArray(action?.forget)) return action;
  } catch { /* A restricted tab can still apply its in-memory guard. */ }
  return null;
}

function rememberPrivacy(action) {
  const tab = globalThis.window;
  if (!tab) return;
  privacyByTab.set(tab, action);
  try {
    if (action) tab.sessionStorage.setItem(PRIVACY, JSON.stringify(action));
    else tab.sessionStorage.removeItem(PRIVACY);
  } catch { /* The in-memory guard remains in force. */ }
}

function restricted(memory) {
  return { ...memory, enabled: false, revision: "blocked:" + memory.revision, error: "privacy" };
}

export function readMemory() {
  return pendingPrivacy() ? restricted(storedMemory(false)) : storedMemory();
}

// Pass the revision that was current when the request started. A late response
// cannot re-enable consent, resurrect a forgotten note or overwrite another tab.
export function updateMemory(previous, { enabled, save, forget, clear, retry } = {}) {
  const pending = pendingPrivacy();
  const current = storedMemory(false);
  const visible = pending ? restricted(current) : current;
  const reducing = enabled === false || clear || forget;
  if ((retry && !pending) || (pending && !reducing && !retry)) return visible;
  const action = pending || reducing ? {
    revision: pending?.revision ?? previous?.revision,
    disable: pending?.disable || enabled === false,
    clear: pending?.clear || !!clear,
    forget: [...new Set([...(pending?.forget || []), ...(forget ? [forget] : [])])],
  } : null;
  // A failed read cannot expose the old revision to the retry UI. A retry
  // can still proceed if the data matches what the user originally saw.
  const recovered = retry && previous?.revision === "blocked:" && pending?.revision === current.revision;
  const conflict = !recovered && previous?.revision !== visible.revision;
  if (current.error || conflict) {
    if (!action) return current.error ? current : { ...current, error: "conflict" };
    rememberPrivacy(action);
    return restricted(current);
  }
  if (typeof enabled === "boolean" && !pending) current.enabled = enabled;
  if (action) {
    if (action.disable) current.enabled = false;
    if (action.clear) current.lessons = [];
    else if (action.forget.length) {
      current.lessons = recentLessons(current.lessons.filter(item => !action.forget.includes(item.id)));
      // Legacy records without a link must not silently pick an older source.
      for (const item of current.lessons) {
        if (item.result === "used" && !item.previousId) item.previousId = null;
      }
    }
  } else if (save && current.enabled) {
    const lesson = lessonFields(save);
    if (!lesson) return { ...readMemory(), error: "unavailable" };
    if (!current.lessons.some(item => item.id === lesson.id)) {
      lesson.previousId = compareLesson(current, lesson)?.previous.id ?? null;
      current.lessons = recentLessons([lesson, ...current.lessons]);
    }
  } else if (enabled === undefined) return current;
  try {
    const stored = persist(current);
    if (pending) rememberPrivacy(null);
    return stored;
  } catch {
    if (action) {
      rememberPrivacy(action);
      return readMemory();
    }
    return { ...readMemory(), error: "unavailable" };
  }
}

function draftStore(paused) {
  return paused ? [window.localStorage, PAUSED] : [window.sessionStorage, ACTIVE];
}

function validDraft(snapshot) {
  return typeof snapshot?.session_id === "string" && Boolean(snapshot.session_id)
    && Array.isArray(snapshot.messages) && typeof snapshot.draft === "string";
}

function storedDraft(store, key) {
  const raw = store.getItem(key);
  if (!raw) return null;
  let data;
  try { data = JSON.parse(raw); }
  catch { /* A malformed entry cannot be resumed. */ }
  if (validDraft(data?.snapshot) && Number.isSafeInteger(data.savedAt)
    && Date.now() - data.savedAt < DRAFT_LIFETIME) return data.snapshot;
  if (store.getItem(key) === raw) store.removeItem(key);
  return null;
}

// A private tab refresh and an explicit, browser-wide pause have different
// lifetimes. The controller chooses the session fields and excludes help text.
export function writeDraft(snapshot, paused = false) {
  try {
    const [store, key] = draftStore(paused);
    if (snapshot == null) {
      if (paused && store.getItem(key) === null) return true;
      store.removeItem(key);
      return true;
    }
    if (!validDraft(snapshot)) return false;
    if (paused) {
      // Without Web Locks another tab may already have used the pause slot.
      // Replacement requires a separate explicit discard in the controller.
      const previous = storedDraft(store, key);
      if (previous && previous.session_id !== snapshot.session_id) return false;
    }
    store.setItem(key, JSON.stringify({ savedAt: Date.now(), snapshot }));
    return true;
  } catch {
    return false;
  }
}

export function readDraft(paused = false) {
  try {
    const [store, key] = draftStore(paused);
    const snapshot = storedDraft(store, key);
    if (!snapshot) return null;
    if (snapshot.focus) {
      const current = readMemory();
      if (!current.enabled || current.error || snapshot.revision !== current.revision) {
        snapshot.focus = null;
        snapshot.focusReleased = true;
      }
    }
    return snapshot;
  } catch {
    return null;
  }
}

export function subscribeCoachStorage(onChange) {
  function changed(event) {
    if (event.key === MEMORY || event.key === PAUSED || event.key === null) onChange();
  }
  window.addEventListener("storage", changed);
  return () => window.removeEventListener("storage", changed);
}

// Queue the second tab until the first editor closes. Browsers without Web
// Locks can still use Coach locally, with revision checks on lesson changes.
export function claimCoachTab(onWritableChanged) {
  const controller = new AbortController();
  const { signal } = controller;
  let release;
  function acquire() {
    if (signal.aborted) return;
    return new Promise(resolve => {
      release = resolve;
      onWritableChanged(true);
    });
  }
  async function claim() {
    try {
      const locks = globalThis.navigator?.locks;
      if (!locks?.request) return onWritableChanged(true);
      const name = PREFIX + "editor";
      // Report contention only if there really is another editor. An
      // uncontested asynchronous request must not flash the read-only warning.
      await locks.request(name, { ifAvailable: true }, lock => {
        if (signal.aborted) return;
        if (lock) return acquire();
        onWritableChanged(false);
        return locks.request(name, { signal }, acquire);
      });
    } catch {
      // Restricted contexts can expose the interface but deny access.
      if (!signal.aborted) onWritableChanged(true);
    }
  }
  claim();
  return () => {
    controller.abort();
    release?.();
  };
}
