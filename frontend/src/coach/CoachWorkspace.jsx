import { useLayoutEffect, useState } from "react";
import { useCoachController } from "./useCoachController.js";
import { useCoachAudio } from "./useCoachAudio.js";
import { CoachHome, Conversation } from "./Conversation.jsx";
import { SessionNote } from "./SessionNote.jsx";
import { CoachSheets } from "./CoachSheets.jsx";
import { Warning } from "./CoachPieces.jsx";

export function CoachWorkspace({ register, artwork }) {
  const c = useCoachController();
  const audio = useCoachAudio(c);
  const [evidenceId, setEvidenceId] = useState(null);
  function lookBack(id) {
    c.sawExample(c.note?.id === id ? c.note.skill : c.memory.lessons.find(item => item.id === id)?.skill);
    setEvidenceId(id);
    c.setSheet("evidence");
  }

  useLayoutEffect(() => {
    register({ screen: c.screen, setSheet: c.setSheet });
    return () => register(null);
  }, [register, c.screen, c.setSheet]);

  useLayoutEffect(() => {
    window.scrollTo(0, 0);
  }, [c.screen]);

  return (
    <>
      {c.screen === "home" ? <CoachHome c={c} audio={audio} artwork={artwork} />
        : c.screen === "chat" ? <Conversation c={c} audio={audio} />
        : <SessionNote c={c} audio={audio} lookBack={lookBack} />}
      {c.warning && !c.sheet && <Warning message={c.warning} dismiss={c.canEdit ? c.clearWarning : undefined} />}
      <CoachSheets c={c} audio={audio} evidenceId={evidenceId} lookBack={lookBack} />
    </>
  );
}
