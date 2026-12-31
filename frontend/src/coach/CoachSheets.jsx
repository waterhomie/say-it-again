import { useRef, useState } from "react";
import { Clara } from "../components/CoachLayout.jsx";
import { Icon } from "../components/ui.jsx";
import { formatClock } from "../utils/sessionView.js";
import { roomAt } from "./room.js";
import { Dialog, Hear, Marker, Turn, Warning, Waiting } from "./CoachPieces.jsx";
import { dateOf, lessonTitle, MemoryLine, Moment } from "./SessionNote.jsx";
import { compareLesson } from "./memory.js";
import { HELP_LIMIT, wantsToFinish } from "./conversation.js";

function AskClara({ c, audio }) {
  const [question, setQuestion] = useState(c.hint?.question || "");
  const input = useRef(null);
  const busy = c.busy === "help";
  const [start, end] = c.chat.caret || [0, 0];
  const selection = c.chat.draft.slice(start, end).trim();
  const tooLong = question.length > HELP_LIMIT;

  function submit() {
    if (question.trim() && !busy && !tooLong) c.ask(question);
  }

  return <>
    {c.chat.draft && <section className="draftline">
      <span className="topiclabel">Your draft</span><p dir="auto">{c.chat.draft}</p>
      {!c.hint && !!selection && !question.includes(selection) &&
        <button className="quiet" disabled={busy} onClick={() => {
          setQuestion(value => [value.trimEnd(), "“" + selection + "”"].filter(Boolean).join(" "));
          input.current?.focus();
        }}>Add selected words to question</button>}
    </section>}
    {c.hint ? <>
      <p className="your-ask" dir="auto">{c.hint.question}</p>
      <div className="advice">
        <div className="identity"><Clara />Clara<Hear name="help" audio={audio} text={c.hint.text} /></div>
        <p dir="auto">{c.hint.text}</p>
      </div>
      <button className="btn-navy" onClick={c.close} data-testid="coach-keep-writing">Keep writing<Icon name="arrow" /></button>
      <button className="plain-action" onClick={() => {
        audio.stop();
        c.setHint(null);
        setQuestion("");
        requestAnimationFrame(() => input.current?.focus());
      }}>Ask something else</button>
    </> : <>
      <p>What would you like help with? You can ask in English or Chinese.</p>
      <textarea rows={3} ref={input} data-focus aria-invalid={tooLong} dir="auto" readOnly={busy}
        placeholder="How do I say…?" aria-label="Your question for Clara"
        value={question} onChange={e => setQuestion(e.target.value)}
        onKeyDown={e => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229
            && (window.innerWidth > 760 || e.ctrlKey || e.metaKey)) {
            e.preventDefault();
            submit();
          }
        }} />
      {tooLong && <small role="alert">Shorten your question to {HELP_LIMIT} characters to send.</small>}
      {c.failureText && <Warning message={c.failureText} />}
      <button className="btn-navy" disabled={busy || tooLong || !question.trim()} onClick={submit}>
        {busy ? "Thinking…" : "Ask Clara"}<Icon name="arrow" className="send-up" />
      </button>
      <button className="plain-action" disabled={busy} onClick={() => {
        const starter = "Can you give me a starting point?";
        setQuestion(starter);
        c.ask(starter);
      }}>Give me a starting point</button>
    </>}
  </>;
}

function Voice({ audio }) {
  const { recorder, recordError } = audio;
  const label = recorder.transcribing ? "Transcribing…" : recorder.starting ? "Starting microphone…"
    : recorder.recording ? "Listening…" : "Microphone";
  return <>
    <p>Check the words before sending. Your recording won’t be kept in Coach history.</p>
    {recordError ? <><Warning message={recordError} />
      <button className="btn-paper" onClick={audio.record}>Try again</button>
    </> : <>
      <div className="record-live">
        <span className="record-status" role="status">
          <Icon name={recorder.transcribing ? "pen" : "mic"} size={23} />{label}
        </span>
        {recorder.recording && <time role="timer">{formatClock(recorder.elapsed)} <small>/ 2:00</small></time>}
      </div>
      {recorder.liveCaption && <p>{recorder.liveCaption}</p>}
      <button className="btn-navy" disabled={!recorder.recording} onClick={() => void recorder.stop()}>
        <Icon name="stop" />Stop and review
      </button>
    </>}
  </>;
}

function EndOptions({ c }) {
  const discard = (c.chat.draft.trim() && !wantsToFinish(c.chat.draft)) || c.chat.pending === "reply";
  const hasAnswer = c.chat.messages.some((m, index) =>
    m.role === "user" && (index < c.chat.messages.length - 1 || !c.chat.pending));
  return <>
    <p>{hasAnswer ? "Read a short note about this conversation, or finish here." : "You can come back when you’re ready."}
      {discard && " Finishing will discard unsent or unfinished messages."}</p>
    {hasAnswer && <button className="btn-navy" data-testid="coach-finish" onClick={c.finish} disabled={!c.canEdit}>
      <Icon name="note" />Finish and see my note
    </button>}
    <button className={hasAnswer ? "btn-paper" : "btn-navy"} disabled={!c.canEdit} onClick={c.leave}>
      {hasAnswer ? "End without a note" : "Back to home"}
    </button>
    {(hasAnswer || discard) && <button className="btn-paper" data-testid="coach-pause" onClick={c.pause} disabled={!c.canEdit}>
      {discard ? "Pause and keep draft" : "Pause and resume later"}
    </button>}
    {(hasAnswer || discard) && <p className="fine">Pausing keeps this chat in this browser for up to 7 days.</p>}
    <button className="plain-action" onClick={c.close}>Keep talking</button>
  </>;
}

function MemorySetting({ c }) {
  return (
    <Marker label="Remember my lessons" on={c.memory.enabled}
      disabled={!c.canEdit || ["privacy", "unavailable"].includes(c.memory.error)}
      onClick={() => c.changeMemory({ enabled: !c.memory.enabled })}>
      Save short notes and excerpts in this browser. Switching this off stops saving and using notes. Existing notes stay until deleted.
    </Marker>
  );
}

function History({ c, select, details }) {
  const { lessons, enabled } = c.memory;
  return <>
    {!details && c.paused && <>
      <div className="topiclabel">In progress</div>
      <button className="linebtn" onClick={() => c.resume()} disabled={!c.canEdit}>
        <Icon name="play" size={17} />Resume conversation<Icon name="chevron" />
      </button>
      <button className="plain-action danger" disabled={!c.canEdit} onClick={() => c.setSheet("discard")}>Delete paused chat</button>
    </>}
    {details ? <>
      <p>Clara uses one practice point at a time. Up to 20 recent notes stay here for 30 days. Your full chats and recordings aren’t kept here.</p>
      <MemorySetting c={c} />
    </> : <div className="topiclabel">Coach notes</div>}
    {!lessons.length && <p>Your notes will appear here when you finish a conversation with memory on.</p>}
    {lessons.map(item => <button key={item.id} className="linebtn" onClick={() => {
      c.sawExample(item.skill);
      select(item.id);
    }}>
      <img className="history-stamp" src={roomAt(item.savedAt).stamp} alt="" loading="lazy" />
      <span>{lessonTitle(item)}<small>{dateOf(item)} · {item.summary}</small></span><Icon name="chevron" />
    </button>)}
    {!details && <button className="plain-action quiet" onClick={() => c.setSheet("memory")}>
      What Clara remembers<Icon name="chevron" size={16} />
    </button>}
    {!enabled && <p className="fine">Lesson memory is off. Earlier notes aren’t used.</p>}
    {details && !!lessons.length && <button className="plain-action danger" disabled={!c.canEdit} onClick={() => c.setSheet("clear")}>
      Clear Coach history
    </button>}
  </>;
}

export function CoachSheets({ c, audio, evidenceId, lookBack }) {
  const [selected, setSelected] = useState("");
  const saved = c.memory.lessons.find(item => item.id === selected);
  const source = c.note?.id === evidenceId ? c.note : c.memory.lessons.find(item => item.id === evidenceId);
  const earlier = source && compareLesson(c.memory, source)?.previous;
  const open = c.setSheet;
  const list = () => open("history");
  function panel(title, children, onBack) {
    return (
      <Dialog page={c.sheet} title={title} onBack={onBack} onClose={c.close} warning={c.warning}
        immediate={!!c.busy || c.sheet === "voice"}
        clearWarning={c.canEdit ? c.clearWarning : undefined}>
        {c.memory.error === "privacy" && <button className="btn-paper" disabled={!c.canEdit}
          onClick={() => {
            if (c.changeMemory({ retry: true }) && ["forget", "clear"].includes(c.sheet)) list();
          }}>Retry privacy change</button>}
        {children}
      </Dialog>
    );
  }

  switch (c.sheet) {
    case "ask": return panel("Ask Clara", <AskClara c={c} audio={audio} />);
    case "voice": return panel("Speak to Clara", <>
      <Voice audio={audio} />
      <button className="plain-action" onClick={c.close}>Back to typing</button>
    </>);
    case "end": return panel(c.chat.messages.some(m => m.role === "user") ? "Finish for today?" : "Leave the conversation?",
      <EndOptions c={c} />);
    case "writing": return panel(c.busy ? "A note from Clara" : "Your conversation is still here", <>
      {c.busy ? <div className="mail-wait">
        <Icon name="note" size={32} strokeWidth={1.6} /><Waiting label="Writing your note" />
      </div> : <>
        <p role="alert">{c.failureText || "Clara couldn’t finish the note."}</p>
        <button className="btn-navy" onClick={c.finish}>Try again</button>
      </>}
      <button className="btn-paper" onClick={c.close}>Back to conversation</button>
      <button className="plain-action" onClick={c.leave}>End without a note</button>
    </>);
    case "replace": return panel("Start a new conversation?", <>
      <p>Starting again will replace the paused chat and its unfinished reply.</p>
      <button className="btn-navy" onClick={() => c.resume()}>Resume conversation</button>
      <button className="btn-paper" onClick={c.replace}>Start a new conversation</button>
      <button className="plain-action" onClick={c.close}>Cancel</button>
    </>);
    case "resume": return panel("Go back to your paused chat?", <>
      <p>Resuming will replace the text you just typed here. Your paused draft will be restored.</p>
      <button className="btn-navy" onClick={() => c.resume(true)}>Resume and replace</button>
      <button className="plain-action" onClick={c.close}>Cancel</button>
    </>);
    case "discard": return panel("Delete paused chat?", <>
      <p>This will also delete the unfinished draft in that chat.</p>
      <button className="btn-navy" onClick={() => { if (c.discardPaused()) list(); }}>Delete paused chat</button>
      <button className="plain-action" onClick={list}>Keep it</button>
    </>, list);
    case "settings": return panel("Coach settings", <>
      <Marker label="Play Clara’s replies" on={audio.automatic} onClick={audio.toggleAuto}>
        Read replies with an English voice on this device.
      </Marker>
      <MemorySetting c={c} />
      <button className="linebtn" onClick={list}><Icon name="history" />Manage history<Icon name="chevron" /></button>
      <div className="private">
        Conversations, questions and speech recognition use online services. Saved notes are local to this browser. Anyone using it could see them.
      </div>
      <button className="btn-navy" onClick={c.close}>Done</button>
    </>);
    case "history":
    case "memory":
      return panel(c.sheet === "history" ? "History" : "What Clara remembers",
        <History c={c} details={c.sheet === "memory"} select={id => { setSelected(id); open("saved"); }} />,
        c.sheet === "memory" ? list : null);
    case "saved": return panel(saved ? dateOf(saved) : "Unavailable", saved ? <>
      <div className="topiclabel">{lessonTitle(saved)}</div>
      <p>{saved.summary}</p>
      <MemoryLine item={saved} memory={c.memory} lookBack={lookBack} />
      <Moment item={saved} short audio={audio} />
      <button className="plain-action danger" disabled={!c.canEdit} onClick={() => open("forget")}>Forget this note</button>
    </> : <p>This note is no longer saved.</p>, list);
    case "forget": return panel("Forget this note?", <>
      <p>Remove the note, its excerpt and any comparisons based on it.</p>
      <button className="btn-navy" disabled={!c.canEdit || !saved} onClick={() => {
        if (c.changeMemory({ forget: selected })) list();
      }}>Forget note</button>
      <button className="plain-action" onClick={() => open("saved")}>Keep it</button>
    </>, () => open("saved"));
    case "clear": return panel("Clear Coach history?", <>
      <p>Clara will forget every saved note and excerpt. Your current draft and any paused chat stay where they are.</p>
      <button className="btn-navy" disabled={!c.canEdit} onClick={() => {
        if (c.changeMemory({ clear: true })) list();
      }}>Clear history</button>
      <button className="plain-action" onClick={list}>Cancel</button>
    </>);
    case "evidence": {
      const back = source && source === saved ? () => open("saved") : c.close;
      return panel("Last time", earlier ? <>
        <div className="topiclabel">{dateOf(earlier)} · {lessonTitle(earlier)}</div>
        <p>{earlier.summary}</p>
        <div className="reference">
          <span>Last time</span><p dir="auto">{earlier.quote}</p>
          {earlier.suggestion && <><span>Clara’s suggestion</span><p>{earlier.suggestion}</p></>}
          <span>This time</span><p dir="auto">{source.quote}</p>
        </div>
        <button className="btn-paper" onClick={back}>Back to the note</button>
      </> : <p>That comparison is no longer available.</p>, back);
    }
    case "transcript": return panel("Our conversation", <>
      <div className="textflow">{c.chat.messages.map(m => <Turn key={m.id} audio={audio} message={m} />)}</div>
      <button className="btn-paper" onClick={c.close}>Back to the note</button>
    </>);
    default: return null;
  }
}
