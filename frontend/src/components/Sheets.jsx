import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon, Modal, Toggle } from "./ui.jsx";
import { countWords } from "../utils/sessionView.js";
import { SystemCheck } from "./SystemCheck.jsx";

export function Sheet({ title, onClose, children, testId, swipe }) {
  return (
    <Modal label={title} onClose={onClose}>
      <section className="bottom-sheet" data-testid={testId} {...swipe}>
        <header className="sheet-bar">
          <h2>{title}</h2>
          <button className="icon-btn" type="button" data-dismiss aria-label="Close">
            <Icon name="close" />
          </button>
        </header>
        {children}
      </section>
    </Modal>
  );
}

export function TypeSheet({ question, text, onTextChange, onSend, onClose, swipe, notice, inline = false, reviewing = false }) {
  const inputRef = useRef(null);
  const selection = useRef(null);
  const words = countWords(text);
  const count = <span className="word-count">{words} {words === 1 ? "word" : "words"}</span>;
  // Native dialog focus restoration can move the caret to the beginning.
  useLayoutEffect(() => {
    const input = inputRef.current;
    if (reviewing) {
      selection.current = [input.selectionStart, input.selectionEnd, input.selectionDirection, input.scrollTop];
    } else if (selection.current) {
      const [start, end, direction, scrollTop] = selection.current;
      input.focus({ preventScroll: true });
      input.setSelectionRange(start, end, direction);
      input.scrollTop = scrollTop;
      selection.current = null;
    }
  }, [reviewing]);
  useEffect(() => {
    inputRef.current?.focus();
  }, []);
  const send = (event) => {
    event?.preventDefault();
    if (text.trim()) onSend(text.trim());
  };
  const form = (
    <form onSubmit={send} className="type-form">
      {inline ? (
        <header className="desk-type-heading">
          <label className="serif" htmlFor="desktop-answer"><Icon name="pen" size={23} />Your answer</label>
          {count}
        </header>
      ) : <p className="type-question">{question}</p>}
      {notice}
      <textarea
        ref={inputRef}
        id={inline ? "desktop-answer" : undefined}
        value={text}
        onChange={(event) => onTextChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.nativeEvent?.isComposing || event.keyCode === 229) return;
          if (inline && event.key === "Escape") onClose();
          if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) send(event);
        }}
        rows={5}
        enterKeyHint="enter"
        placeholder="Write what you would say…"
        aria-label="Your answer"
        aria-describedby="type-limit"
        data-testid="type-input"
      />
      <p className="hint" id="type-limit">Typed answers can't be checked for pace or hesitations.</p>
      <div className="type-actions">
        {inline ? (
          <>
            <span className="hint"><kbd>Ctrl / ⌘</kbd> + <kbd>Enter <Icon name="enter" size={14} /></kbd> to send</span>
            <button className="btn ghost small" type="button" onClick={onClose}>Back</button>
          </>
        ) : count}
        <button className="btn main small" type="submit" disabled={!text.trim()} data-testid="type-send">
          Send <Icon name="arrow" size={18} />
        </button>
      </div>
    </form>
  );
  return inline ? <section className="desk-composer paper" aria-label="Type your answer" data-testid="desktop-composer">{form}</section>
    : <Sheet title="Type your answer" onClose={onClose} testId="type-sheet" swipe={swipe}>{form}</Sheet>;
}

export function EndSheet({ trainingMode, answerCount, totalQuestions, onConfirm, onClose }) {
  const empty = answerCount === 0;
  const mock = trainingMode === "mock";
  const canSeeRecap = !empty && !mock;
  return (
    <Sheet title={empty ? "Leave this session?" : mock ? "End the mock early?" : "Finish for today?"} onClose={onClose} testId="end-sheet">
      <div className="end-sheet-body">
        <p className="hint">{empty ? "You can go back and choose another topic." : mock
          ? `You've done ${answerCount} of ${totalQuestions} questions. A band score needs the full set — this attempt won't get one.`
          : "You can end now or get a recap of the answers you’ve submitted."}</p>
        <div className="end-sheet-actions">
          <button className="btn main" type="button" onClick={() => onConfirm({ withRecap: canSeeRecap })} data-testid="end-confirm">
            {empty ? "Back to home" : mock ? "End without a score" : "End and see recap"}
          </button>
          {canSeeRecap ? (
            <button className="btn ghost" type="button" onClick={() => onConfirm({ withRecap: false })} data-testid="end-without-recap">
              End without recap
            </button>
          ) : null}
          <button className="btn ghost" type="button" data-dismiss data-testid="end-cancel">Keep going</button>
        </div>
      </div>
    </Sheet>
  );
}

export function SettingsSheet({ state, captionsOn, inSession, onChange, onClose, onEnd, onDownload }) {
  const [showCheck, setShowCheck] = useState(false);
  return (
    <Sheet title="Settings" onClose={onClose} testId="settings-sheet">
      {showCheck ? (
        <SystemCheck onBack={() => setShowCheck(false)} />
      ) : (
        <div className="settings">
          <Toggle
            label="Clara's voice"
            hint="She reads each question out loud"
            checked={state.audioEnabled}
            onChange={(value) => onChange({ audioEnabled: value })}
            testId="toggle-sound"
          />
          <Toggle
            label="Live captions"
            hint={state.trainingMode === "mock" ? "Off in Mock, like the real test" : "Show your words as you speak"}
            checked={captionsOn}
            disabled={state.trainingMode === "mock"}
            onChange={(value) => onChange({ captions: value })}
            testId="toggle-captions"
          />
          {state.practiceType === "part1" && state.trainingMode === "practice" ? (
            <Toggle
              label="Adaptive Part 1 (beta)"
              hint={inSession ? "Starts with your next session" : "Feedback adjusts to your level"}
              checked={state.feedbackAdaptation === "adaptive"}
              onChange={(value) => onChange({ feedbackAdaptation: value ? "adaptive" : "standard" })}
              testId="toggle-adaptive"
            />
          ) : null}
          <button className="settings-link" type="button" onClick={() => setShowCheck(true)} data-testid="open-system-check">
            System check <Icon name="chevron" size={16} />
          </button>
          {inSession ? (
            <>
              <button className="settings-link" type="button" onClick={onDownload}>
                Download transcript <Icon name="download" size={16} />
              </button>
              <button className="settings-link danger" type="button" onClick={onEnd} disabled={state.busy === "sending" || state.busy === "marking" || state.busy === "report" || Boolean(state.marking)} data-testid="end-session">
                End session
              </button>
            </>
          ) : null}
        </div>
      )}
    </Sheet>
  );
}
