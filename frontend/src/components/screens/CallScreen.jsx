import { useEffect, useState } from "react";
import { PRACTICE_TYPES } from "../../config/appConfig.js";
import { sceneFor } from "../../assets/scenes.js";
import { Icon, Monogram, Toggle } from "../ui.jsx";

function useMicPermission() {
  const [status, setStatus] = useState("unknown");
  useEffect(() => {
    let cancelled = false;
    let permission = null;
    const supported = typeof navigator !== "undefined" && navigator.mediaDevices?.getUserMedia;
    if (!supported) {
      setStatus("unsupported");
      return undefined;
    }
    navigator.permissions?.query?.({ name: "microphone" })
      .then((result) => {
        if (cancelled) return;
        permission = result;
        setStatus(result.state);
        result.onchange = () => setStatus(result.state);
      })
      .catch(() => setStatus("unknown"));
    return () => {
      cancelled = true;
      if (permission) permission.onchange = null;
    };
  }, []);
  return status;
}

function Check({ state, title, detail, icon = "mic" }) {
  return (
    <li className={`check check-${state}`}>
      <span className="check-mark" aria-hidden="true">
        {state === "ok" ? <Icon name="check" size={16} strokeWidth={2.5} /> : state === "bad" ? "!" : <Icon name={icon} size={17} />}
      </span>
      <span>
        <b>{title}</b>
        {detail ? <small>{detail}</small> : null}
      </span>
    </li>
  );
}

export function CallScreen({ state, desktop = false, onCall, onBack, onVoiceChange }) {
  const mic = useMicPermission();
  const health = state.health;
  const type = PRACTICE_TYPES.find((item) => item.value === state.practiceType);
  const mock = state.trainingMode === "mock";
  const illustrationPart = mock && state.practiceType === "part3" ? "part1" : state.practiceType;
  const detail = state.practiceType === "part1" ? state.part1Topic : state.practiceType === "full" ? "" : state.cueCardTitle;
  const starting = state.busy === "starting";
  const micState = mic === "granted" ? "ok" : mic === "denied" || mic === "unsupported" ? "bad" : "wait";
  const micDetail = {
    granted: "",
    denied: "Allow access in your browser to speak",
    unsupported: "This browser can’t record audio",
  }[mic] ?? "We’ll ask before you record";
  const netState = !health ? "wait" : health.status === "ok" ? "ok" : "bad";

  const examiner = (
    <div className="call-identity" data-mode={state.trainingMode}>
      {/* The discussion close-up depicts the candidate. Keep the examiner in frame here. */}
      <img className="call-scene" data-scene={illustrationPart}
        src={sceneFor({ practiceType: illustrationPart, trainingMode: state.trainingMode })} alt="" />
      <div className="call-byline">
        <Monogram size="lg" speaking={starting} />
        <div>
          <h1 className="serif call-name">Clara</h1>
          <p className="call-sub">{mock ? "Your IELTS examiner" : "Your practice partner"}</p>
        </div>
      </div>
    </div>
  );
  const checks = (
    <>
      <div className="call-summary">
        <h2 id="ready-to-speak">{mock ? "Before your mock" : "Before you start"}</h2>
        {detail && <p className="call-selection">{detail}</p>}
      </div>
      <ul className="checks">
        <Check
          state={netState}
          icon="offline"
          title={netState === "ok" ? "Connection OK" : netState === "bad" ? "Can't reach Clara" : "Checking connection"}
        />
        <Check state={micState} title={mic === "granted" ? "Microphone ready" : micState === "bad" ? "Microphone unavailable" : "Microphone"} detail={micDetail} />
        <li className="check check-tip">
          <span className="check-mark" aria-hidden="true">
            <Icon name={state.audioEnabled ? "speaker" : "muted"} size={17} />
          </span>
          <Toggle label="Clara’s voice" disabled={starting} checked={state.audioEnabled} onChange={onVoiceChange}
            hint={state.audioEnabled ? "Read questions aloud" : "Play only when you tap Replay"} testId="call-voice" />
        </li>
      </ul>

      {state.error ? <p className="call-error" role="alert">{state.error.message}</p> : null}
    </>
  );
  const callButton = (
    <div className="call-action">
      <p id="typing-hint"><Icon name="keyboard" size={20} />
        <span>You can speak or type on each question.</span>
      </p>
      <button className="btn call-btn" type="button" onClick={onCall} disabled={starting} data-testid="call-button" aria-describedby="typing-hint">
        <Icon name={state.audioEnabled ? "phone" : "arrow"} />
        {starting ? "Starting…" : state.audioEnabled ? "Call Clara" : mock ? "Start mock" : "Start practice"}
      </button>
    </div>
  );

  return (
    <main className={desktop ? "screen ink call call-desktop" : "screen ink call"} data-testid="call-screen">
      <header className="bar">
        <button className="icon-btn" type="button" onClick={onBack} aria-label="Back" disabled={starting}>
          <Icon name="back" />
        </button>
        <span className="pill"><Icon name={mock ? "clock" : "book"} size={16} />
          {mock ? "Mock" : "Practice"} · {state.practiceType === "full" ? "All parts" : type?.title}
        </span>
        <span className="icon-btn-spacer" />
      </header>

      {desktop ? (
        <div className="desk-call-grid">
          {examiner}
          <section className="desk-call-setup" aria-labelledby="ready-to-speak">
            {checks}
            {callButton}
          </section>
        </div>
      ) : (
        <>
          <div className="call-body">{examiner}{checks}</div>
          <footer className="cta">{callButton}</footer>
        </>
      )}
    </main>
  );
}
