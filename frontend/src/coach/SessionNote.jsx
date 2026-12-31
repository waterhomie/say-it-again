import { useRef, useState } from "react";
import { Icon } from "../components/ui.jsx";
import { CoachHeader, Hear, Marker } from "./CoachPieces.jsx";
import { compareLesson } from "./memory.js";
import swash from "../assets/underline.svg";
import { roomAt } from "./room.js";
import mark from "../assets/logo.svg";

function Stamp({ savedAt }) {
  return (
    <div className="stamp" aria-hidden="true">
      <div className="st-paper"><img src={roomAt(savedAt).stamp} alt="" /></div>
      <svg className="post" width="94" height="54" viewBox="0 0 94 54">
        <g stroke="currentColor" fill="none" strokeWidth="1.4">
          <circle cx="30" cy="27" r="21" />
          <circle cx="30" cy="27" r="17" />
          {[13, 19, 25, 31].map(y => <path key={y} d={`M45 ${y} c13 -7 26 9 45 0`} />)}
        </g>
        <image href={mark} x="18" y="18" width="24" height="18" />
      </svg>
    </div>
  );
}

function Signature() {
 return <span className="signature" aria-label="Clara">
 <svg viewBox="0 0 132 57" width="119" height="50" aria-hidden="true" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
 <path pathLength="1" strokeWidth="2.25" d="M31 19C48 -9 18 4 8 29C-3 55 33 42 47 12C57 -9 46 0 39 18C27 49 40 40 49 29C54 23 58 25 58 27C57 24 51 26 48 32C44 42 54 36 60 25C52 46 71 29 71 22C70 21 68 24 70 26C72 28 80 20 76 26C66 46 86 23 88 24M95 23C89 15 79 39 87 32Q92 29 96 21C90 37 98 35 107 22"/>
 <path pathLength="1" strokeWidth="1.5" d="M29 51Q76 36 123 39M107 11q-1 -6 3 -4q5 1 1 9q11 -15 11 -11q0 4 -11 13q-4 -6 -4 -7"/>
 </svg></span>
}

const headings = {
  agreement: "Matching the verb to the subject",
  story: "Telling a story",
  reason: "Explaining a point of view",
};
export const lessonTitle = item => headings[item.skill] ||
  (item.kind === "fix" ? "Getting the wording right" : item.kind === "wording" ? "Finding the right words" : "Sharing your thoughts");
export const dateOf = item => new Date(item.savedAt).toLocaleDateString("en-GB", { day: "numeric", month: "long" });

export function MemoryLine({ item, memory, lookBack }) {
  const evidence = compareLesson(memory, item);
  if (!evidence) return null;
  return (
    <div className="letter-memory">
      <p>{evidence.message}</p>
      <button className="quiet evidence" onClick={() => lookBack(item.id)}>
        Look back at that moment<Icon name="chevron" size={15} />
      </button>
    </div>
  );
}

export function Moment({ item, audio, short = false }) {
  const [open, setOpen] = useState(false);
  const original = useRef(null);
  const alternative = item.suggestion && item.kind !== "observation";
  if (!item.quote) return null;
  const author = item.source === "speech" ? "You said" : item.source === "edited" ? "Your edited reply" : "You wrote";
  return (
    <section className={"moment" + (short ? " short" : "")}>
      <div className="momentheading"><Icon name="chat" size={19} /><b>From our conversation</b></div>
      <div ref={original} className={alternative ? "original-block" + (open ? " open" : "") : "only-quote"}>
        <div className="topiclabel">{author}</div>
        <p className="yourquote" dir="auto">{item.quote}</p>
        {alternative && <div className="connector"><Icon name="arrow" className="down" size={17} /></div>}
      </div>
      <div className="expression">
        {alternative && <>
          <div className="expresshead">
            <span className="topiclabel">{item.kind === "fix" ? "One small fix" : "Another way to say it"}</span>
            <Hear name={"suggestion-" + item.id} text={item.suggestion} audio={audio} />
          </div>
          <p>{item.suggestion}</p>
        </>}
        {item.explanation && item.explanation !== item.summary && <div className="expl">{item.explanation}</div>}
      </div>
      {alternative && !short && (
        <button className="fold-line quiet" aria-expanded={open} onClick={() => {
          setOpen(!open);
          if (!open) requestAnimationFrame(() => original.current?.scrollIntoView({ block: "nearest" }));
        }}>
          {open ? "Hide" : "Show"} my original wording<Icon name="chevron" size={15} className={open ? "up" : "down"} />
        </button>
      )}
    </section>
  );
}

export function SessionNote({ c, audio, lookBack }) {
  const item = c.note;
  const input = new Set(c.chat.messages.filter(m => m.role === "user").map(m => m.source));
  const source = input.size > 1 ? "Voice & text" : input.has("speech") ? "Voice" : input.has("edited") ? "Edited" : "Typed";
  return (
    <div className="coach coach-screen notev" data-testid="coach-note">
      <CoachHeader screen="note" open={c.setSheet} />
      <main className="shell notegrid come-in">
        <div className="reader">
          <article className="paperletter">
            <Stamp savedAt={item.savedAt} />
            <div className="datecap"><span className="dateline" />{dateOf(item)}<span className="dotdiv" />{source}</div>
            <h1>A note from <em>Clara<img src={swash} className="swash" alt="" /></em></h1>
            <div className="lettercontent">
              {item.quote && <div className="letterlead"><span>Today we practised</span><h2>{lessonTitle(item)}</h2></div>}
              <p>{item.summary}</p>
              <MemoryLine item={item} memory={c.memory} lookBack={lookBack} />
              <Signature />
            </div>
          </article>
          <div className="detail-stack">
            <Moment item={item} audio={audio} />
            <Marker label={c.memory.enabled ? "Save this note" : "Remember my lessons"} on={c.saveNote}
              disabled={!c.canEdit || ["privacy", "unavailable"].includes(c.memory.error)} onClick={() => c.setSaveNote(!c.saveNote)}>
              {c.memory.error === "unavailable" ? "Saving is unavailable in this browser." : c.memory.enabled
                ? "Keep this note and excerpt on this device when you tap Done."
                : "Save this and future notes with short excerpts in this browser. Clara can use them to guide future chats."}
            </Marker>
          </div>
        </div>
        <div className="noteacts">
          <button className="btn-paper" onClick={() => c.setSheet("transcript")}><Icon name="history" />Conversation</button>
          <button className="btn-navy" data-testid="coach-done" onClick={c.done}>Done<Icon name="check" size={19} /></button>
        </div>
      </main>
    </div>
  );
}
