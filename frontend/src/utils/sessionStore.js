import { STORAGE_KEY } from "../config/appConfig.js";
import { hasSavedWork, readSessionRecord, writeSessionRecord } from "./sessionStorage.js";

const PREFIX = STORAGE_KEY + ":session:";
const TAB_KEY = STORAGE_KEY + ":current";
const EMPTY = "-";
const MAX_SAVES = 8;
const LIFETIME = 7 * 86_400_000;

function newKey() {
  return PREFIX + (globalThis.crypto?.randomUUID?.() ?? Date.now().toString(36) + Math.random().toString(36).slice(2));
}

function isSlot(key) {
  return key?.startsWith(PREFIX) && /^[a-z0-9-]+$/.test(key.slice(PREFIX.length));
}

function pointTo(storage, key) {
  const previous = storage.getItem(TAB_KEY);
  if (previous !== key) {
    storage.setItem(TAB_KEY, key);
    if (storage.getItem(TAB_KEY) !== key) throw new Error("Session pointer was not saved");
  }
  return previous;
}

function available(storage) {
  const records = [];
  let invalid = false;
  for (let i = 0; i < storage.length; i++) {
    const key = storage.key(i);
    if (!isSlot(key) && key !== STORAGE_KEY) continue;
    try {
      const record = readSessionRecord(storage, key);
      if (record) records.push(record);
    } catch {
      invalid = true;
    }
  }
  records.reverse().sort((a, b) => b.savedAt - a.savedAt);
  return { records, invalid };
}

function expired(record) {
  // Old single-key saves have no expiry. Migrate only after a successful save.
  return record.key !== STORAGE_KEY && Date.now() - record.savedAt >= LIFETIME;
}

function removeIfUnchanged(storage, key, raw) {
  if (storage.getItem(key) !== raw) return;
  storage.removeItem(key);
  if (storage.getItem(key) === raw) throw new Error("Session was not cleared");
}

function prune(storage, current) {
  const { records } = available(storage);
  let remaining = MAX_SAVES - (current ? 1 : 0);
  for (const record of records) {
    if (record.key === current || record.key === STORAGE_KEY) continue;
    if (!expired(record) && (record.editing || remaining-- > 0)) continue;
    removeIfUnchanged(storage, record.key, record.raw);
  }
}

// One writer per physical key, even when the browser clones sessionStorage.
// A resumed page writes a new key before retiring the exact version it read.
// Never take over a key that a different page might still be editing.
export function createSessionStore(tab = globalThis.window) {
  let current = null;
  let owned = false;
  let forked = false;
  let pending = null;
  const retiring = new Map();

  function load() {
    try {
      const key = tab.sessionStorage.getItem(TAB_KEY);
      const storage = tab.localStorage;
      owned = false;
      current = null;
      if (key === EMPTY) return { resume: null, issue: null };
      if (key) {
        if (!isSlot(key) && key !== STORAGE_KEY) throw new Error("Invalid tab pointer");
        const record = readSessionRecord(storage, key);
        if (record && !expired(record)) current = record;
      } else {
        const { records, invalid } = available(storage);
        const recent = records.filter(record => !expired(record));
        current = recent.find(record => hasSavedWork(record.snapshot)) || recent[0] || null;
        if (!current && invalid) throw new Error("Unreadable session");
      }
      return { resume: current?.snapshot ?? null, issue: null };
    } catch {
      return { resume: null, issue: "load" };
    }
  }

  function cleanup() {
    try {
      const storage = tab.localStorage;
      for (const [key, raw] of retiring) {
        removeIfUnchanged(storage, key, raw);
        retiring.delete(key);
      }
      prune(storage, current?.key);
      return null;
    } catch {
      return "clear";
    }
  }

  // Pin the selected home card before another tab can start a different
  // session. Keep the render-time load free of writes in React Strict Mode.
  function attach() {
    try {
      if (current) pointTo(tab.sessionStorage, current.key);
      return cleanup();
    } catch {
      return "save";
    }
  }

  function commit(snapshot) {
    const storage = tab.localStorage;
    const previous = current;
    const same = previous && previous.snapshot.session.session_id === snapshot.session.session_id;
    const intact = previous && storage.getItem(previous.key) === previous.raw;
    const replace = intact && (owned || !previous.editing);
    const update = same && replace && owned;
    const key = update ? previous.key : newKey();
    if (!update && storage.getItem(key) !== null) throw new Error("Occupied session slot");
    const pointer = pointTo(tab.sessionStorage, key);
    try {
      current = writeSessionRecord(storage, key, snapshot, true);
    } catch (error) {
      if (pointer === null) tab.sessionStorage.removeItem(TAB_KEY);
      else if (pointer !== key) tab.sessionStorage.setItem(TAB_KEY, pointer);
      throw error;
    }
    if (!update && replace) retiring.set(previous.key, previous.raw);
    if (!same) forked = false;
    else if (!replace) forked = true;
    owned = true;
    if (!update || retiring.size) return cleanup();
    return null;
  }

  function save(snapshot) {
    pending = { snapshot };
    try {
      const issue = snapshot === current?.snapshot ? null : commit(snapshot);
      pending = null;
      return issue || (forked ? "fork" : null);
    } catch {
      return "save";
    }
  }

  function discard(keep = null) {
    if (keep) return save(keep);
    pending = { discard: true };
    if (current && (owned || !current.editing)) retiring.set(current.key, current.raw);
    current = null;
    owned = forked = false;
    const issue = cleanup();
    try {
      // A cleared tab must not open a different tab's work on its next reload.
      pointTo(tab.sessionStorage, EMPTY);
      pending = null;
      return issue;
    } catch {
      return "clear";
    }
  }

  function retry() {
    if (pending?.discard) return discard();
    if (pending) return save(pending.snapshot);
    return attach() || (forked ? "fork" : null);
  }

  function release(event) {
    // A back/forward cache entry is still an editor and can resume in place.
    if (!owned || event?.persisted) return;
    owned = false;
    try {
      const storage = tab.localStorage;
      if (storage.getItem(current.key) === current.raw) {
        current = writeSessionRecord(storage, current.key, current.snapshot, false, current.savedAt);
      }
    } catch { /* A missing handoff only costs a separate copy on the next edit. */ }
  }

  return {
    load, save, discard, retry, release, attach,
    get saved() { return current?.snapshot ?? null; },
    dismiss() { forked = false; },
  };
}
