import { useLayoutEffect, useRef } from "react";
import { sceneFor } from "../../assets/scenes.js";
import { browserSpeechTranscriptionIsSupported } from "../../browserSpeechTranscriber.js";
import { PART2_MAX_SECONDS, PART2_MIN_SECONDS } from "../../config/appConfig.js";
import { topFix } from "../../utils/feedbackView.js";
import { displayQuestion, formatClock, isSessionComplete, parseCueCard, partLabel, progressFor } from "../../utils/sessionView.js";
import { Icon, Monogram, ProgressDots } from "../ui.jsx";

function CueCard({ prompt }) {
  const card = parseCueCard(prompt);
  return (
    <section className="cue-card" aria-label="Cue card">
      <h1 className="cue-title">{card.title}</h1>
      {card.bullets.length ? (
        <>
          <p className="cue-say">You should say:</p>
          <ul>
            {card.bullets.map((bullet) => <li key={bullet}>{bullet}</li>)}
          </ul>
        </>
      ) : null}
    </section>
  );
}

function Part2Timeline({ elapsed }) {
  const bar = useRef(null);
  const progress = Math.min(1, elapsed / PART2_MAX_SECONDS);
  const minPercent = (PART2_MIN_SECONDS / PART2_MAX_SECONDS) * 100;
  // A sleeping tab can skip seconds. Bring the visual timeline back to the
  // recorder clock without replaying missed time or restarting each tick.
  useLayoutEffect(() => {
    const motion = bar.current.getAnimations?.()[0];
    if (motion && Math.abs(motion.currentTime - elapsed * 1000) >= 1000) {
      motion.currentTime = elapsed * 1000;
    }
  }, [elapsed]);
  return (
    <div className="timeline" role="group" aria-label="Speaking time limits">
      <div className="timeline-track">
        <i ref={bar} className="timeline-fill" style={{ "--recorded": progress, "--limit": PART2_MAX_SECONDS + "s" }} />
        <i className="timeline-mark" style={{ left: `${minPercent}%` }} />
      </div>
      <div className="timeline-labels">
        <span>0:00</span>
        <span style={{ left: `${minPercent}%` }}>{formatClock(PART2_MIN_SECONDS)} minimum</span>
        <span>{formatClock(PART2_MAX_SECONDS)} limit</span>
      </div>
    </div>
  );
}

function LiveCaptions({ text }) {
  const box = useRef(null);
  const follow = useRef(true);
  useLayoutEffect(() => {
    if (follow.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [text]);
  if (!text && !browserSpeechTranscriptionIsSupported()) {
    return <p className="caption-note" data-testid="live-captions">Live captions unavailable</p>;
  }
  return (
    <div className="caption-window">
      <p ref={box} className="captions" aria-live="polite" data-testid="live-captions"
        onScroll={({ currentTarget: el }) => {
          follow.current = el.scrollHeight - el.clientHeight - el.scrollTop < 12;
        }}>
        {text || "…"}
      </p>
    </div>
  );
}

// Recording and submission always take priority over outgoing speech.
function turnPrompt(recorder, sending, preparing, playback) {
  if (recorder.starting) return { status: "Opening microphone…", action: "Cancel", label: "Cancel microphone request" };
  if (recorder.recording) return { status: "Recording", action: "Stop & send", label: "Stop and send" };
  if (recorder.transcribing) return { status: "Transcribing your answer…", action: "Please wait" };
  if (sending) return { status: "Sending your answer…", action: "Please wait" };
  if (preparing) return { status: "Prepare", action: "Start now" };
  return { status: playback || "Your turn", action: "Speak", label: "Speak to start answering" };
}

export function ExamScreen({
  state,
  recorder,
  speechState,
  voiceNotice,
  captionsOn,
  desktop = false,
  typing = false,
  onToggleMic,
  onReplay,
  onType,
  onOpenSettings,
  onStartPart2,
  onCueCardShown,
  onCancelRetake,
  reviewableTurns = {},
  reviewDisabled = false,
  onSelectTurn,
  onPreviousPart,
  swipe,
}) {
  const { session, trainingMode, retake, busy, prepEndsAt, part2Started, clockTick } = state;
  const progress = progressFor(session);
  const retakeTurn = retake ? state.turns.find((turn) => turn.id === retake.turnId) : null;
  const attempt = (retakeTurn?.attemptCount || retakeTurn?.retakes?.length || 0) + 2;
  const longTurn = (retakeTurn?.phase || session?.phase) === "part2_long";
  const now = clockTick || Date.now();
  const prepLeft = prepEndsAt ? Math.max(0, Math.ceil((prepEndsAt - now) / 1000)) : 0;
  const preparing = longTurn && prepLeft > 0 && !part2Started && !recorder.recording && !retake;
  const speaking = speechState.status === "playing";
  const loading = speechState.status === "loading" || speechState.status === "waiting";
  const sending = busy === "sending" || (desktop && Boolean(state.marking));
  const finished = desktop && isSessionComplete(session) && !retake;
  const topic = session?.phase === "part1" ? session.part1_topic?.replace(/\b\w/g, (ch) => ch.toUpperCase()) : "";
  const mode = trainingMode === "mock" ? "Mock" : "Practice";
  const showCueCard = !finished && longTurn && !retake;
  useLayoutEffect(() => {
    if (showCueCard && state.prepPending) onCueCardShown();
  }, [showCueCard, state.prepPending, onCueCardShown]);
  const fix = retakeTurn ? topFix(retakeTurn.feedback) : null;
  const missing = retakeTurn?.feedback?.coverage === "partial" && retakeTurn.feedback.content_tip;
  const question = retakeTurn ? retakeTurn.question : displayQuestion(session);
  const processing = recorder.transcribing || sending;
  const micBusy = recorder.starting || recorder.recording || processing;
  const part = retakeTurn ? partLabel(retakeTurn.phase) : progress.label;
  const playback = speaking ? "Clara is speaking" : loading ? "Loading audio…" : "";
  const showPlaybackByName = (typing || preparing) && playback && !micBusy;
  const { status, action, label } = turnPrompt(recorder, sending, preparing, playback);
  const turnStatus = (
    <div className={`turn-label${recorder.recording ? " is-live" : ""}`}>
      <span role="status">{status}</span>
      {(preparing || recorder.recording) && (
        <time role="timer" aria-label={preparing ? "Preparation time left" : "Recording time"}>
          {formatClock(preparing ? prepLeft : recorder.elapsed)}
        </time>
      )}
    </div>
  );

  return (
    <main className={`screen ink exam${desktop ? " is-desktop" : ""}${typing ? " is-typing" : ""}`} data-testid="exam-screen" {...swipe}>
      <img className="exam-scene" src={sceneFor(state)} alt="" draggable="false" />
      <header className="bar">
        <div className="exam-mode">
          {onPreviousPart ? (
            <button type="button" className="prior-part" disabled={reviewDisabled} onClick={onPreviousPart}
              aria-label="Review previous part" title="Review previous part"><Icon name="history" size={19} /></button>
          ) : <Icon name={retake ? "replay" : trainingMode === "mock" ? "clock" : "book"} />}
          <b>{retake ? `Try ${attempt}` : mode}</b>
          <span>{part}</span>
          {desktop && !typing && topic && <span className="exam-topic">{topic}</span>}
        </div>
        {retake ? <span /> : <ProgressDots total={progress.total} current={progress.current} clickable={reviewableTurns} disabled={reviewDisabled} onSelectTurn={onSelectTurn} />}
        <button className="icon-btn" type="button" onClick={onOpenSettings} aria-label="Settings">
          <Icon name="settings" />
        </button>
      </header>

      <div className="exam-body" key={retakeTurn?.id || question}>
        {voiceNotice}
        <div className="exam-who">
          <Monogram size="sm" speaking={speaking && !micBusy} />
          <b>Clara</b>
          {showPlaybackByName ? <span role="status" aria-label={playback}>{speaking ? "Speaking" : playback}</span>
          : retake ? <span>Say it again</span> : !finished && progress.total > 0 && (
            <span>Question {progress.current} of {progress.total}</span>
          )}
          {typing && !retake && !finished && (
            <button type="button" onClick={onReplay} className="icon-btn" aria-label="Replay question" disabled={micBusy}>
              <Icon name="speaker" size={20} />
            </button>
          )}
        </div>

        {finished ? <h1 className="serif exam-question">Practice complete</h1> : null}
        {showCueCard ? <CueCard prompt={session.cue_card?.prompt} /> : null}
        {!finished && (!longTurn || retake) ? <h1 className="serif exam-question" data-testid="question-text">{question}</h1> : null}
        {longTurn && !retake && /^please continue/i.test(state.nextSpeech || "") ? (
          <p className="exam-nudge">{state.nextSpeech}</p>
        ) : null}

        {missing ? <p className="retake-hint">{missing}</p> : fix ? (
          <p className="retake-hint">
            {fix.to ? <>Try to use <b>“{fix.to}”</b></> : fix.sentence}
          </p>
        ) : null}

        {typing && !finished && preparing && turnStatus}
      </div>

      {!finished && !typing ? <footer className="exam-controls">
        {captionsOn && recorder.recording && <LiveCaptions text={recorder.liveCaption} />}
        {longTurn && recorder.recording ? <Part2Timeline elapsed={recorder.elapsed} /> : null}
        {turnStatus}
        <div className="mic-row">
          {retake ? (
            <button className="side" type="button" onClick={onCancelRetake} aria-label="Cancel retake">
              <Icon name="close" />
              <span>Cancel</span>
            </button>
          ) : (
            <button className="side" type="button" onClick={onReplay} disabled={micBusy} aria-label="Replay question">
              <Icon name="replay" />
              <span>Replay</span>
            </button>
          )}

          <button type="button" className="exam-record"
            onClick={preparing ? onStartPart2 : onToggleMic}
            disabled={processing}
            aria-label={label}
            data-testid={preparing ? "start-part2" : "mic-button"}
          >
            <span className={`mic${recorder.recording ? " is-recording" : ""}`}>
              {processing ? <i className="studio-spinner" /> : recorder.starting ? <Icon name="close" size={28} />
                : recorder.recording ? <span className="sq" /> : <Icon name="mic" size={32} />}
            </span>
            <span>{action}</span>
          </button>
          <button className="side" type="button" onClick={onType} disabled={micBusy} aria-label="Type your answer">
            <Icon name="keyboard" />
            <span>Type</span>
          </button>
        </div>
        {desktop && <p className="hold-hint" hidden={processing}>Hold <kbd>Space</kbd> to talk, release to send</p>}
      </footer> : null}
    </main>
  );
}
