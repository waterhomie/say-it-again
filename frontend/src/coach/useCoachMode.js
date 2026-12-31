import { useState } from "react";
import { coachEnabled } from "../components/SessionModeTabs.jsx";

const ACTIVE = "say-it-again:coach:v1:open";

// Remember which home was open for this tab. Exam progress and trainingMode
// stay owned by the exam reducer, even when someone switches to Coach.
export function useCoachMode(stopAudio, onExam) {
  const [open, setOpen] = useState(() => {
    try { return coachEnabled && window.sessionStorage.getItem(ACTIVE) === "yes"; }
    catch { return false; }
  });

  function select(value) {
    setOpen(value);
    try {
      if (value) window.sessionStorage.setItem(ACTIVE, "yes");
      else window.sessionStorage.removeItem(ACTIVE);
    } catch { /* The current page still works without storage. */ }
  }

  return {
    open,
    chooseCoach() { stopAudio(); select(true); },
    chooseExam(mode) { select(false); onExam(mode); },
  };
}
