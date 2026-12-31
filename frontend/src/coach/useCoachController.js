import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { requestCoach } from "../api.js";
import {
  acceptReply, beginTurn, blankChat, coachPayload, completedChat, markHelp, restoreChat, restoreWorkspace,
} from "./conversation.js";
import { buildLesson } from "./memory.js";
import { claimCoachTab, readDraft, readMemory, subscribeCoachStorage, updateMemory, writeDraft } from "./storage.js";

const DRAFT_ERROR = "This browser can’t keep the draft. Stay on this page to keep writing.";
const MEMORY_ERROR = "Your browser couldn’t save that change. Your conversation is still here.";
const OTHER_TAB = "Coach is open in another tab. Close it or switch modes there to continue.";
const FRESH = "Your saved notes changed. Review them before saving.";
const FORGET_ERROR = "Clara has stopped using notes here, but couldn’t update this browser. Retry before leaving.";

function failure(err) {
  if (err?.status === 429 || (err?.status === 503 && err.retryAfterMs)) return "Clara needs a moment. Try again shortly.";
  if (err?.status === 413 || err?.status === 422) return "Check your message and try a shorter version.";
  if (err?.name === "TimeoutError") return "That took longer than expected. You can try again.";
  if (navigator.onLine === false) return "You’re offline. Try again when you reconnect.";
  return "Clara couldn’t finish that. Please try again.";
}

export function useCoachController() {
  const [memory, setMemory] = useState(readMemory);
  const [initial, clearInitial] = useState(() => restoreWorkspace(readDraft(), memory));
  const [chat, setChat] = useState(initial?.chat);
  const [paused, setPaused] = useState(() => restoreChat(readDraft(true)));
  const [editable, setEditable] = useState(null);
  const [busy, setBusy] = useState("");
  const [sheet, setSheet] = useState("");
  const [note, setNote] = useState(initial?.note);
  const [saveNote, setSaveNote] = useState(initial?.save);
  const [freshReply, setFreshReply] = useState("");
  const [hint, setHint] = useState(null);
  const [failureText, setFailure] = useState("");
  const [warning, setWarning] = useState("");
  const active = useRef(null);
  const replaceIntent = useRef(null);
  const viewedExample = useRef(null);
  const screen = note ? "note" : chat.stage;
  const canEdit = editable === true;
  const editor = useRef(null);
  const focusAfterUpdate = useRef(false);

  useEffect(() => {
    clearInitial(null); // Do not retain a second copy of a restored chat after Done.
    return claimCoachTab(setEditable);
  }, []);
  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    function refresh() {
      const current = readMemory();
      setMemory(current);
      setPaused(restoreChat(readDraft(true)));
      if (current.revision !== memory.revision || current.error) {
        viewedExample.current = null;
        setSaveNote(false);
        setChat(prev => prev.focus ? { ...prev, focus: null, focusReleased: true } : prev);
        if (active.current) {
          cancel();
          setWarning(FRESH);
        }
      }
    }
    const off = subscribeCoachStorage(refresh);
    window.addEventListener("pageshow", refresh);
    if (canEdit) refresh();
    return () => {
      off();
      window.removeEventListener("pageshow", refresh);
    };
  }, [memory.revision, canEdit]);

  useLayoutEffect(() => {
    if (!canEdit) return;
    // Until Done this is an unfinished session, even on the note screen.
    const keep = chat.stage === "chat" || chat.draft || chat.helpCue;
    const snapshot = note ? { ...chat, preview: note, saveNote } : chat;
    if (!writeDraft(keep ? snapshot : null)) setWarning(DRAFT_ERROR);
  }, [chat, canEdit, note, saveNote]);

  function cancel() {
    active.current?.abort();
    active.current = null;
    setBusy("");
    setFailure("");
  }

  // Stop any late response from a dismissed panel reaching a different turn.
  async function run(action, snapshot, apply, question = "") {
    if (active.current || !canEdit) return;
    const token = new AbortController();
    active.current = token;
    setBusy(action);
    setFailure("");
    try {
      const payload = coachPayload(action, snapshot, question);
      const result = action === "note" && !payload.messages.length
        ? { summary: "Thanks for the conversation. Let’s leave it there for today." }
        : await requestCoach(action, payload, token.signal);
      if (active.current !== token) return;
      const current = readMemory();
      if (snapshot.focus && (snapshot.revision !== current.revision || !current.enabled || current.error)) {
        setChat(prev => ({ ...prev, focus: null, focusReleased: true }));
        setFailure(FRESH);
        return;
      }
      apply(result);
    } catch (err) {
      if (active.current === token) setFailure(failure(err));
    } finally {
      if (active.current === token) {
        active.current = null;
        setBusy("");
      }
    }
  }

  function send(intent = "reply", replace = false) {
    if (!canEdit || active.current || (intent === "reply" && !chat.pending && !chat.draft.trim())) return;
    if (chat.stage === "home" && paused && !replace) {
      replaceIntent.current = intent;
      setSheet("replace");
      return;
    }
    if (replace && !discardPaused()) return;
    const current = readMemory();
    viewedExample.current = null;
    const snapshot = beginTurn(chat.focus && (current.revision !== chat.revision || !current.enabled)
      ? { ...chat, focus: null, focusReleased: true } : chat, current, intent);
    setChat(snapshot);
    setSheet("");
    setHint(null);
    run("turn", snapshot, result => {
      const reply = acceptReply(snapshot, result);
      setFreshReply(reply.messages.at(-1).id);
      // Typing while waiting must never be reverted by the previous reply.
      setChat(prev => ({ ...reply, draft: prev.draft, caret: prev.caret, source: prev.source }));
    });
  }

  function editPending() {
    if (!chat.pending || active.current) return;
    if (chat.pending === "start") {
      setChat(prev => ({ ...prev, pending: "", stage: "home" }));
    } else {
      const last = chat.messages.at(-1);
      if (chat.draft && (last.text.length + chat.draft.length + 1 > 4000)) {
        setWarning("Keep a copy of your new draft before editing the previous message.");
        return;
      }
      setChat(prev => ({
        ...prev, messages: prev.messages.slice(0, -1), pending: "",
        sentAt: Object.fromEntries(Object.entries(prev.sentAt).filter(([id]) => id !== last.id)),
        stage: prev.messages.length > 1 ? "chat" : "home",
        helps: prev.helps.filter(h => h.before_id !== last.id),
        helpCue: prev.helps.find(h => h.before_id === last.id)?.cue || null,
        draft: [last.text, prev.draft].filter(Boolean).join("\n"), caret: null, source: last.source,
      }));
    }
    setFailure("");
    focusEditor();
  }

  function ask(question) {
    run("help", chat, result => {
      if (!result?.hint?.trim()) throw new Error("Missing hint");
      setHint({ question, text: result.hint });
      setChat(prev => markHelp(prev, result.cue));
    }, question.trim());
  }

  function finish() {
    cancel();
    setSheet("writing");
    // A reply interrupted by a refresh is still pending. Offer the note
    // only for exchanges the learner actually completed.
    const current = readMemory();
    const confirmed = completedChat(chat);
    if (!current.enabled || current.error || current.revision !== confirmed.revision) confirmed.focus = null;
    run("note", confirmed, result => {
      const lesson = buildLesson({ ...confirmed, note: result });
      if (!lesson) throw new Error("Unverifiable note");
      setNote(lesson);
      setChat(confirmed);
      setHint(null);
      setSaveNote(memory.enabled && !memory.error && chat.revision === memory.revision);
      setSheet("");
    });
  }

  function changeMemory(change) {
    if (!canEdit) return false;
    const next = updateMemory(memory, change);
    setMemory(next);
    if (next.error === "privacy") {
      cancel();
      viewedExample.current = null;
      setSaveNote(false);
      setChat(prev => ({ ...prev, focus: null, focusReleased: true }));
      setWarning(FORGET_ERROR);
      return false;
    }
    if (next.error) {
      setWarning(next.error === "conflict" ? FRESH : MEMORY_ERROR);
      setSaveNote(false);
      return false;
    }
    if (change.clear || change.forget || change.enabled === false || change.retry) {
      viewedExample.current = null;
      setSaveNote(false);
      setChat(prev => ({ ...prev, focus: null, focusReleased: true }));
    }
    setWarning("");
    return true;
  }

  // Opening an earlier example is also a hint. Associate it only with the
  // next learner turn, never with the note that was already generated.
  function sawExample(skill) {
    const cue = skill || "other";
    const past = viewedExample.current;
    viewedExample.current = past && past !== cue ? "other" : cue;
    if (!note) setChat(prev => markHelp(prev, cue));
  }

  function reset() {
    cancel();
    setHint(null);
    setNote(null);
    setSheet("");
    const next = blankChat();
    setChat(viewedExample.current ? markHelp(next, viewedExample.current) : next);
    setFreshReply("");
    setSaveNote(false);
    window.scrollTo(0, 0);
  }

  function done() {
    if (saveNote && note) {
      const toggle = memory.enabled ? {} : { enabled: true };
      if (!changeMemory({ ...toggle, save: note })) return;
    }
    reset();
  }

  function pause() {
    cancel();
    if (!writeDraft(chat, true)) {
      setWarning("This browser couldn’t keep the conversation. Keep this tab open to continue.");
      return;
    }
    setPaused(chat);
    reset();
  }

  function discardPaused() {
    const saved = readDraft(true);
    if (saved && saved.session_id !== paused?.session_id) {
      setPaused(restoreChat(saved));
      setSheet("");
      setWarning("Your paused conversation changed. Check it before continuing.");
      return false;
    }
    if (!writeDraft(null, true)) {
      setWarning("This browser couldn’t remove the paused conversation.");
      return false;
    }
    setPaused(null);
    return true;
  }

  function resume(force = false) {
    if (!paused || !canEdit) return;
    if (chat.draft.trim() && !force) {
      setSheet("resume");
      return;
    }
    const saved = restoreChat(readDraft(true));
    if (!saved || saved.session_id !== paused.session_id || !writeDraft(saved)) {
      setWarning(DRAFT_ERROR);
      return;
    }
    if (!discardPaused()) return;
    setSheet("");
    setWarning("");
    const cue = viewedExample.current || chat.helpCue;
    setChat(cue ? markHelp(saved, cue) : saved);
    setHint(null);
    window.scrollTo(0, 0);
  }

  function focusEditor() {
    focusAfterUpdate.current = true;
  }

  // A frame can run before React removes the dialog, especially on a quick
  // Escape. Return focus only once its native focus restoration has finished.
  useLayoutEffect(() => {
    if (!focusAfterUpdate.current) return;
    focusAfterUpdate.current = false;
    const el = editor.current;
    if (el && !sheet && !el.closest("[inert]") && !document.querySelector("dialog[open]")) {
      el.focus({ preventScroll: true });
    }
  });

  function close() {
    if (busy === "help" || busy === "note") cancel();
    if (sheet === "ask") focusEditor();
    setSheet("");
    if (!chat.pending) setFailure("");
  }

  return {
    chat, setChat, paused, screen, busy, canEdit, sheet, setSheet, close, hint, setHint,
    note, saveNote, setSaveNote, memory, changeMemory, editor, focusEditor, freshReply, sawExample,
    warning: editable === false ? OTHER_TAB : warning,
    clearWarning: () => setWarning(""), setWarning, failureText,
    submit: () => send("reply"), start: () => send("start"),
    replace: () => send(replaceIntent.current, true), editPending, cancel,
    ask, finish, done, pause, resume, discardPaused, leave: reset,
  };
}
