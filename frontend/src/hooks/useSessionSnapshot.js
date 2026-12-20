import { useLayoutEffect, useState } from "react";
import { STORAGE_KEY } from "../config/appConfig.js";
import { SCREENS } from "../state/initialState.js";
import { loadSavedSession, saveSessionSnapshot, snapshotForStorage } from "../utils/sessionStorage.js";

export function useSessionSnapshot(state) {
  const [resume, setResume] = useState(() => {
    const saved = loadSavedSession(STORAGE_KEY);
    return saved?.session ? saved : null;
  });

  // Keep a device-local snapshot so a refresh can resume the session.
  useLayoutEffect(() => {
    if (!state.session) {
      // A report can finish while the saved session is on the home screen.
      if (state.screen === SCREENS.HOME && resume?.atRecap && resume.report) saveSessionSnapshot(STORAGE_KEY, resume);
      return;
    }
    saveSessionSnapshot(STORAGE_KEY, snapshotForStorage(state, resume));
  }, [resume, state.session, state.turns, state.trainingMode, state.practiceType, state.report, state.screen,
    state.activeTurnId, state.marking, state.busy, state.pendingAnswer, state.draftText,
    state.retake, state.sheet, state.nextSpeech, state.prepEndsAt, state.part2Started, state.prepPending]);

  return [resume, setResume];
}
