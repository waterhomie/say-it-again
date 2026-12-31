import { useLayoutEffect } from "react";
import { Icon, useDialog } from "../components/ui.jsx";
import { Logo } from "../components/CoachLayout.jsx";

export function CoachHeader({ screen, open }) {
  const chat = screen === "chat";
  return (
    <header className={"mast brandtop " + (chat ? "at2" : "at3")}>
      <div className="shell">
        <Logo />
        <div className="sectioncap"><span className="tiny-dot" />Coach
          <span className="slash">/</span><span>{chat ? "Conversation" : "Session note"}</span>
        </div>
        <div className="head-actions">
          {chat ? <button className="end" onClick={() => open("end")}>End<span> session</span></button>
            : <button aria-label="History" className="link" onClick={() => open("history")}>
                <Icon name="history" /><span>History</span>
              </button>}
        </div>
      </div>
    </header>
  );
}

export function Hear({ audio, text, name, small = false }) {
  const on = audio.playing === name;
  return (
    <button className={"hear" + (small ? " small" : "") + (on ? " on" : "")}
      aria-label={on ? "Stop audio" : "Listen to the line"} onClick={() => audio.listen(text, name)}>
      <Icon name={on ? "stop" : "speaker"} size={small ? 17 : 19} />
    </button>
  );
}

export function Turn({ message, audio }) {
  const mine = message.role === "user";
  return (
    <article className={"turn " + (mine ? "mine" : "theirs")} data-from={mine ? "you" : "clara"}>
      {mine ? <span className={message.source === "typed" ? "sr-only" : "speakerme"}>You{message.source === "speech" ? " · Voice"
        : message.source === "edited" ? " · Edited" : ""}</span>
        : <div className="cl-row"><span className="sr-only">Clara</span>
            <Hear audio={audio} text={message.text} name={message.id} small /></div>}
      <p dir="auto">{message.text}</p>
    </article>
  );
}

export function Dialog({ page, title, onClose, onBack, children, warning, clearWarning, immediate }) {
  const { ref, dismiss, events } = useDialog(onClose, immediate);
  // A subpage changes the contents, not the modal or the element that opened it.
  useLayoutEffect(() => {
    const el = ref.current;
    el.scrollTop = 0;
    const target = el.querySelector("[data-focus]") || el.querySelector("button");
    target?.focus({ preventScroll: true });
  }, [ref, page]);

  return (
    <dialog ref={ref} className="coach-dialog" aria-label={title} {...events}
      onClick={event => {
        if (event.target !== ref.current) return;
        const rect = ref.current.getBoundingClientRect();
        if (event.clientX < rect.left || event.clientX > rect.right
          || event.clientY < rect.top || event.clientY > rect.bottom) dismiss();
      }}>
      <div className="sheet-head">
        {onBack && <button aria-label="Back" onClick={onBack} className="icobtn"><Icon name="back" /></button>}
        <h2>{title}</h2>
        <button aria-label="Close" onClick={dismiss} className="icobtn"><Icon name="close" /></button>
      </div>
      <div key={page} className="sheet-body">
        {warning && <Warning message={warning} dismiss={clearWarning} />}
        {children}
      </div>
    </dialog>
  );
}

export function Warning({ message, dismiss }) {
  return (
    <div role="status" className="coach-warning">
      <span>{message}</span>
      {dismiss && <button aria-label="Dismiss notice" onClick={dismiss}><Icon name="close" /></button>}
    </div>
  );
}

export function Marker({ label, children, on, onClick, disabled }) {
  return (
    <button role="switch" className="option" aria-label={label} aria-checked={on} disabled={disabled} onClick={onClick}>
      <span><b>{label}</b><small>{children}</small></span><i />
    </button>
  );
}

export function Waiting({ label }) {
  return <div className="loadingmsg" role="status">
    <span>{label}</span><span className="wait-dots" aria-hidden="true"><i /><i /><i /></span>
  </div>;
}
