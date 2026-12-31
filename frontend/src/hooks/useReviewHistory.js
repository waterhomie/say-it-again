import { useCallback, useEffect, useRef, useState } from "react";
import { SCREENS } from "../state/initialState.js";
import { progressReviewDisabled, reviewableTurnsForProgress, reviewHistoryFor } from "../utils/sessionView.js";
import { useReviewSwipe } from "./useReviewSwipe.js";

// Browsing is local to the overlay. The live question, recorder and text editor
// keep their original state while the student reads an earlier answer.
export function useReviewHistory(state, recorder, desktop) {
  const [selection, setSelection] = useState(null);
  const dismissRef = useRef(null);
  useEffect(() => {
    setSelection(null);
  }, [desktop, state.screen, state.session?.phase, state.session?.session_id]);

  const reviewDisabled = progressReviewDisabled({
    recording: recorder.starting || recorder.recording,
    transcribing: recorder.transcribing,
    busy: state.busy,
    retake: state.retake,
    marking: state.marking,
  });
  const canBrowse = state.screen === SCREENS.EXAM && !state.retake;
  const reviewableTurns = canBrowse ? reviewableTurnsForProgress(state) : {};
  const reviews = canBrowse ? reviewHistoryFor(state, reviewableTurns) : [];
  const total = reviews.length;
  const offset = selection?.offset ?? 0;
  const selected = offset > 0 ? reviews.at(-offset) : null;

  // On desktop a reverse swipe always returns to the live draft. The two
  // arrow buttons move one answer at a time on both layouts.
  const stepReview = useCallback(step => {
    const next = desktop && step < 0 ? 0 : offset + step;
    if (next === 0) dismissRef.current?.();
    else if (next > 0 && next <= total) setSelection({ offset: next, step });
  }, [desktop, offset, total]);
  const allowSwipe = total > 0 && !reviewDisabled && !state.error && (!state.sheet || state.sheet === "type");
  const swipe = useReviewSwipe(allowSwipe, stepReview, desktop, offset, total);

  function onSelectTurn(position) {
    if (reviewDisabled || !reviewableTurns[position]) return;
    const index = reviews.findIndex(item => item.turns === reviewableTurns[position]);
    if (index >= 0) setSelection({ offset: total - index });
  }

  return {
    swipe,
    progress: {
      reviewableTurns, reviewDisabled, onSelectTurn,
      onPreviousPart: total > 0 && !Object.keys(reviewableTurns).length ? () => stepReview(1) : undefined,
    },
    review: selected ? {
      ...selected, offset, total, dismissRef, swipe, desktop,
      step: selection.step,
      onBrowse: step => setSelection({ offset: offset + step, step }),
      onClose: () => setSelection(null),
    } : null,
  };
}
