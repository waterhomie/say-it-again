import { useEffect, useState } from "react";
import { answerFacts } from "../../utils/feedbackView.js";

export function MarkingScreen({ turn, interrupted }) {
  const [waiting, setWaiting] = useState(false);
  useEffect(() => {
    setWaiting(false);
    if (interrupted) return;
    const timer = setTimeout(() => setWaiting(true), 15000);
    return () => clearTimeout(timer);
  }, [turn.id, interrupted]);
  return (
    <aside className="panel pending-feedback" role="status">
      <strong>{interrupted ? "Checking paused" : "Checking your answer…"}</strong>
      <p>{answerFacts(turn)}</p>
      {!interrupted && <div className="feedback-lines" aria-hidden="true"><i /><i /><i /></div>}
      {waiting && !interrupted && <p>Clara is still checking your answer. No need to send it again.</p>}
    </aside>
  );
}
