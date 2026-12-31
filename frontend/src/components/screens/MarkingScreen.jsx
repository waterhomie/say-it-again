import { useEffect, useState } from "react";
import { Icon } from "../ui.jsx";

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
      <div className="checking-title">
        {interrupted ? <Icon name="pause" /> : <i className="studio-spinner" aria-hidden="true" />}
        <strong>{interrupted ? "Checking paused" : "Checking your answer…"}</strong>
      </div>
      {!interrupted && !waiting && <div className="feedback-lines" aria-hidden="true" />}
      {waiting && !interrupted && <p className="checking-note">This is taking longer than usual. You don’t need to send your answer again.</p>}
    </aside>
  );
}
