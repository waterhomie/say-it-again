import { useLayoutEffect, useRef, useState } from "react";
import { snapshotForStorage } from "../utils/sessionStorage.js";
import { createSessionStore } from "../utils/sessionStore.js";

export function useSessionSnapshot(state) {
  const [{ store, initialIssue }] = useState(() => {
    const store = createSessionStore();
    return { store, initialIssue: store.load().issue };
  });
  const [resume, setResume] = useState(() => store.saved);
  const [issue, setIssue] = useState(initialIssue);
  const saved = useRef(resume);

  useLayoutEffect(() => {
    window.addEventListener("pagehide", store.release);
    if (!initialIssue) setIssue(store.attach());
    return () => window.removeEventListener("pagehide", store.release);
  }, [store, initialIssue]);

  // Keep a device-local snapshot so a refresh can resume the session.
  useLayoutEffect(() => {
    if (state.session) {
      setIssue(store.save(snapshotForStorage(state, resume)));
    } else if (resume !== saved.current && resume?.atRecap && resume.report) {
      // A report can finish after going home. Do not rewrite a saved report
      // simply because a new tab viewed it on the home screen.
      setIssue(store.save(resume));
    }
    saved.current = resume;
  }, [store, resume, state.session, state.turns, state.trainingMode, state.practiceType, state.report, state.screen,
    state.activeTurnId, state.marking, state.busy, state.pendingAnswer, state.draftText,
    state.retake, state.sheet, state.nextSpeech, state.prepEndsAt, state.part2Started, state.prepPending]);

  function retry() {
    if (issue !== "load") return setIssue(store.retry());
    const next = store.load();
    saved.current = next.resume;
    setResume(next.resume);
    setIssue(next.issue || store.attach());
  }

  function discard(keep = null) {
    // If every write for a replacement failed, its predecessor is still
    // the only saved work. Exiting the new call must not erase it.
    if (!keep && store.saved?.session.session_id !== state.session?.session_id) keep = store.saved;
    saved.current = keep;
    setResume(keep);
    setIssue(store.discard(keep));
  }

  function dismiss() {
    store.dismiss();
    setIssue(null);
  }

  return [resume, setResume, { issue, retry, discard, dismiss }];
}
