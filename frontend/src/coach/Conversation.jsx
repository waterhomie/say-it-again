import { memo, useLayoutEffect, useRef, useState } from "react";
import { Clara } from "../components/CoachLayout.jsx";
import { HomeArtwork } from "../components/HomeArtwork.jsx";
import { Icon } from "../components/ui.jsx";
import { daylight, greeting, greetingIcon } from "../utils/sessionView.js";
import { CoachHeader, Turn, Waiting } from "./CoachPieces.jsx";
import { MESSAGE_LIMIT, wantsToFinish } from "./conversation.js";
import { roomAt } from "./room.js";
import swash from "../assets/underline.svg";

// The first message sits in a scrolling page rather than the chat dock.
// Reveal both the caret and Send when the keyboard covers the bottom edge.
function revealFirstMessage(editor) {
  const viewport = window.visualViewport;
  if (!viewport || viewport.scale !== 1 || document.activeElement !== editor) return;
  if (window.innerHeight - viewport.height < 2) return;
  const { bottom, top } = editor.parentElement.getBoundingClientRect();
  const overflow = bottom + 10 - viewport.offsetTop - viewport.height;
  const above = top - viewport.offsetTop - 10;
  if (overflow > 0) window.scrollBy(0, overflow);
  else if (above < 0) window.scrollBy(0, above);
}

function Composer({ c, audio, home = false }) {
  const { chat, setChat, editor, canEdit } = c;
  const disabled = !canEdit || !!c.busy || !!chat.pending;
  const tooLong = chat.draft.length > MESSAGE_LIMIT;
  const hasDraft = Boolean(chat.draft.trim());
  const selected = chat.caret && chat.caret[0] !== chat.caret[1];

  useLayoutEffect(() => {
    const el = editor.current;
    // Native autosizing avoids shrinking, measuring and expanding the entire
    // conversation on each keystroke. Keep the fallback for older WebViews.
    if (window.CSS?.supports("field-sizing", "content")) {
      if (home) revealFirstMessage(el);
      return;
    }
    const fit = () => {
      const scroll = el.scrollTop;
      el.style.height = "1px";
      el.style.height = Math.max(46, el.scrollHeight + 2) + "px";
      el.scrollTop = scroll;
      if (home) revealFirstMessage(el);
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [chat.draft, editor, home]);

  useLayoutEffect(() => {
    const viewport = window.visualViewport;
    if (!home || !viewport) return;
    const input = editor.current;
    const reveal = () => revealFirstMessage(input);
    viewport.addEventListener("resize", reveal);
    return () => viewport.removeEventListener("resize", reveal);
  }, [home, editor]);

  useLayoutEffect(() => {
    const el = editor.current;
    if (c.sheet || !el) return;
    const [start, end, top] = chat.caret || [el.value.length, el.value.length, 0];
    el.setSelectionRange(start, end);
    el.scrollTop = top;
  }, [c.sheet, chat.session_id, editor]);

  function rememberCaret(event) {
    const el = event.currentTarget;
    const value = el.value;
    const caret = [el.selectionStart, el.selectionEnd, el.scrollTop];
    setChat(old => old.draft === value && !old.caret?.every((v, i) => v === caret[i]) ? { ...old, caret } : old);
  }

  function send() {
    if (disabled || tooLong || !chat.draft.trim()) return;
    audio.stop();
    if (!home && wantsToFinish(chat.draft)) {
      c.setSheet("end");
      return;
    }
    c.submit();
    if (window.matchMedia("(min-width: 761px)").matches) c.focusEditor();
  }

  return (
    <div className={"compose " + (home ? "open-input" : "chat-input")}>
      <textarea ref={editor} rows={2} id="coach-draft" aria-invalid={tooLong} readOnly={!canEdit}
        value={chat.draft} aria-label={home ? "Start a conversation" : "Your reply"}
        placeholder={home ? "What would you like to talk about?" : "Write a reply…"}
        onSelect={rememberCaret} onBlur={rememberCaret}
        onChange={e => {
          const el = e.currentTarget;
          const draft = el.value;
          const caret = [el.selectionStart, el.selectionEnd, el.scrollTop];
          setChat(old => ({ ...old, draft, caret, source: !draft || old.source === "typed" ? "typed" : "edited" }));
        }}
        onKeyDown={e => {
          if (e.key !== "Enter" || e.nativeEvent.isComposing || e.keyCode === 229 || e.shiftKey) return;
          if (window.matchMedia("(min-width: 761px)").matches || e.ctrlKey || e.metaKey) {
            e.preventDefault();
            send();
          }
        }} />
      {tooLong && <small role="alert">Your draft is here. Shorten it to {MESSAGE_LIMIT} characters to send.</small>}
      <div className="write-tools">
        <button className="voicetap" onClick={audio.record} disabled={disabled}>
          <span className="voicemark"><Icon name="mic" size={17} /></span>Speak
        </button>
        {!home && <>
          <i className="sep" />
          <button className="helplink" data-testid="coach-ask" onClick={() => c.setSheet("ask")} disabled={disabled}>
            <Icon name="chat" />{selected ? "Ask about this" : "Ask Clara"}
          </button>
        </>}
        {hasDraft && !tooLong && <span className="compose-key" aria-hidden="true">Enter to send</span>}
        <button className="sendbtn" data-testid="coach-send" aria-label="Send" disabled={disabled || tooLong || !hasDraft} onClick={send}>
          <span>Send</span><Icon name="arrow" className="send-up" />
        </button>
      </div>
    </div>
  );
}

export function CoachHome({ c, audio, artwork }) {
  const now = new Date();
  const room = roomAt(now);
  return (
    <div className="coach coach-screen entryview" data-testid="coach-home">
      <main className="shell landing start-page">
        <div className="intro">
          <div className="eyebrow"><Icon name={greetingIcon(now)} />{greeting(now)}</div>
          <h1>What’s on your <em>mind?<img className="swash" src={swash} alt="" /></em></h1>
          <p className="hint"><Icon name="note" size={18} />A personal note when you finish</p>
        </div>
        <figure className="roomart" data-light={daylight(now)}>
          <HomeArtwork artwork={artwork} src={room.chairs} mode="coach" alt="Two armchairs and tea overlooking the river" />
          <figcaption><Clara />Clara <span>Your English coach</span></figcaption>
        </figure>
        <section className="welcome come-in">
          {c.paused && <button className="pickup" onClick={() => c.resume()} data-testid="coach-resume" disabled={!c.canEdit}>
            <Icon name="history" /><span>Resume <b>{c.paused.topic || "our conversation"}</b>
              {c.paused.draft.trim() && <small>Draft saved on this device</small>}</span><Icon name="arrow" />
          </button>}
          <p className="introline">Pick your own topic or let me ask the first question.</p>
          <Composer c={c} audio={audio} home />
          <div className="lead-choice">
            <button className={(c.chat.draft.trim() ? "btn-paper" : "btn-navy") + " startteacher"}
              disabled={!c.canEdit} data-testid="coach-start" onClick={c.start}>
              <Icon name="discuss" size={19} />Let Clara start<Icon name="arrow" />
            </button>
          </div>
        </section>
      </main>
    </div>
  );
}

function ListenSwitch({ audio }) {
  return (
    <button className={"soundcheck" + (audio.automatic ? " active" : "")} role="switch"
      aria-checked={audio.automatic} aria-label="Play Clara’s replies" onClick={audio.toggleAuto}
      title={audio.automatic ? "Stop playing replies automatically" : "Play replies automatically"}>
      <Icon name={audio.automatic ? "speaker" : "muted"} /><span>Play replies</span><i aria-hidden="true" />
    </button>
  );
}

// The composer updates every keystroke. Only message and playback changes
// should rebuild the thread, including the listen/stop controls.
const Transcript = memo(function Transcript({ messages, listen, playing }) {
  const voice = { listen, playing };
  return messages.map(m => <Turn key={m.id} message={m} audio={voice} />);
});

function useFollowReplies(last, waiting, failure) {
  const area = useRef(null);
  const lastId = useRef(null);
  const height = useRef(0);
  const atEnd = useRef(true);
  const followingFrom = useRef(null);
  const [far, setFar] = useState(false);

  function scrollDown(animate) {
    const el = area.current;
    height.current = el.clientHeight;
    const top = el.scrollHeight - height.current;
    const distance = top - el.scrollTop;
    atEnd.current = true;
    setFar(false);
    // Restore a long chat or resize for a keyboard in one frame. Only follow
    // short additions with motion, and allow the reader to interrupt it.
    const smooth = animate && distance > 1 && distance < height.current
      && window.matchMedia("(prefers-reduced-motion: no-preference)").matches;
    followingFrom.current = smooth ? el.scrollTop : null;
    el.scrollTo({ top, behavior: smooth ? "smooth" : "instant" });
  }

  function readPosition(el) {
    // An expanding editor can fire a scroll event before ResizeObserver.
    // That is a layout change, not a decision to read an older message.
    if (window.ResizeObserver && atEnd.current && height.current !== el.clientHeight) return;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    // A scrollbar, assistive technology or a restored position can reverse
    // smooth scrolling without a preceding wheel, key or pointer event.
    if (followingFrom.current !== null && el.scrollTop >= followingFrom.current && distance > 1) {
      followingFrom.current = el.scrollTop;
      return;
    }
    followingFrom.current = null;
    atEnd.current = distance < 46;
    setFar(!atEnd.current);
  }

  function interrupt() {
    if (followingFrom.current === null) return;
    followingFrom.current = null;
    const el = area.current;
    el.scrollTo({ top: el.scrollTop, behavior: "instant" });
    readPosition(el);
  }

  useLayoutEffect(() => {
    const sent = last?.role === "user" && last.id !== lastId.current;
    if (sent || atEnd.current) scrollDown(!!lastId.current);
    lastId.current = last?.id;
  }, [last?.id, last?.role, waiting, failure]);
  useLayoutEffect(() => {
    const el = area.current;
    if (!el || !window.ResizeObserver) return;
    const observer = new ResizeObserver(() => {
      if (atEnd.current) scrollDown(false);
      else height.current = el.clientHeight;
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return {
    scrollProps: { ref: area, onScroll: e => readPosition(e.currentTarget),
      onWheel: interrupt, onPointerDown: interrupt, onKeyDown: interrupt },
    far, jump: () => scrollDown(true),
  };
}

function MessageList({ c, audio }) {
  const waiting = c.busy === "turn";
  const { scrollProps, far, jump } = useFollowReplies(c.chat.messages.at(-1), waiting, c.failureText);
  return <>
    <div className="textflow" {...scrollProps} role="log" aria-label="Conversation" aria-live="polite" aria-relevant="additions">
      <Transcript messages={c.chat.messages} playing={audio.playing} listen={audio.listen} />
      {waiting ? <Waiting label="Clara is typing" /> : c.chat.pending && (
        <div className="reply-retry">
          <p role="alert">{c.failureText || "The reply was interrupted. You can retry without sending a second message."}</p>
          <button className="quiet" onClick={c.submit} disabled={!c.canEdit}>Try again</button>
          <button className="quiet" onClick={c.editPending} disabled={!c.canEdit}>
            {c.chat.pending === "start" ? "Back to home" : "Edit message"}
          </button>
        </div>
      )}
    </div>
    <div className="chatbottom">
      {far && <button className="jump" onClick={jump}>
        {!waiting && c.chat.pending ? "Reply interrupted" : "Latest reply"}<Icon name="arrow" className="down" size={15} />
      </button>}
      <Composer c={c} audio={audio} />
    </div>
  </>;
}

export function Conversation({ c, audio }) {
  const title = c.chat.topic || "Our conversation";
  const [room] = useState(() => roomAt(Date.now()));
  return (
    <div className="coach coach-screen talk" data-testid="coach-conversation">
      <CoachHeader screen="chat" open={c.setSheet} />
      <main className="shell talkgrid come-in" style={{ "--room-art": `url("${room.chairs}")` }}>
        <aside className="room">
          <picture>
            <source media="(min-width: 761px)" srcSet={room.desk} />
            <img className="tea" src={room.chairs} alt="" />
          </picture>
          <div className="side-inside">
            <div className="roomwho"><Clara />Clara <span className="dotdiv" /> English coach</div>
            <h1>{title}</h1><ListenSwitch audio={audio} />
          </div>
        </aside>
        <div className="littleheader">
          <button className="backquiet" aria-label="Pause and go back" onClick={() => c.setSheet("end")}>
            <Icon name="back" size={21} />
          </button>
          <div className="mobilewho"><div><b>Clara</b><h1>{title}</h1></div></div>
          <ListenSwitch audio={audio} />
          <button className="end" onClick={() => c.setSheet("end")}>End</button>
        </div>
        <div className="chatpaper">
          <MessageList c={c} audio={audio} />
        </div>
      </main>
    </div>
  );
}
