import { useEffect } from "react";
import { buildPracticeRecordText, downloadTextFile } from "../utils/downloads.js";
import { safeDateStamp } from "../utils/format.js";

const notices = {
  save: "Not saved on this device. Keep this tab open.",
  load: "We couldn’t open your saved practice on this device.",
  clear: "We couldn’t remove the saved session from this device.",
  fork: "Another tab has this session. Your work here is saved separately.",
};

export function SaveNotice({ storage, snapshot }) {
  const { issue, dismiss, retry } = storage;
  const draft = snapshot?.draftText?.trim() || snapshot?.pendingAnswer?.answer || snapshot?.marking?.transcript;
  const unsaved = issue === "save" && Boolean(draft || snapshot?.turns?.length || snapshot?.report || snapshot?.retake?.text);

  useEffect(() => {
    if (!unsaved) return;
    const warn = event => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsaved]);

  function download() {
    const { session, report, turns, retake } = snapshot;
    const text = buildPracticeRecordText(session, report, turns);
    const latest = draft || retake?.text;
    downloadTextFile(`say-it-again-${safeDateStamp()}.txt`, latest ? text + "\n## Latest answer (unconfirmed)\n" + latest + "\n" : text);
  }

  return (
    <div className="save-notice" data-testid="save-notice" data-issue={issue}>
      <span role="status">{notices[issue]}</span>
      {unsaved && <button type="button" onClick={download} data-testid="save-copy">Save copy</button>}
      {issue === "fork"
        ? <button type="button" onClick={dismiss}>Got it</button>
        : <button type="button" onClick={retry} data-testid="retry-save">Try again</button>}
    </div>
  );
}
