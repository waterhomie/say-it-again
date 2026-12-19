import { useEffect, useState } from "react";

export function MarkingScreen({ turnId, interrupted }) {
  const [waiting, setWaiting] = useState(false);
  useEffect(() => {
    setWaiting(false);
    if (interrupted) return;
    const timer = setTimeout(() => setWaiting(true), 15000);
    return () => clearTimeout(timer);
  }, [turnId, interrupted]);
  return (
    <aside className="panel pending-feedback" role="status">
      <strong>{interrupted ? "Checking paused" : "Checking your answer…"}</strong>
      {!interrupted && <div className="feedback-lines" aria-hidden="true"><i /><i /><i /></div>}
      {waiting && !interrupted && <p>Clara is still checking your answer. No need to send it again.</p>}
    </aside>
  );
}
