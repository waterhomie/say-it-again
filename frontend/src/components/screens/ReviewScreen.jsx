import { useState } from "react";
import { answerFacts, hasMarks, reviewNotice, topFix, transcriptSegments, verdictChips } from "../../utils/feedbackView.js";
import { MarkedText, TranscriptSheet } from "../TranscriptSheet.jsx";
import { MarkingScreen } from "./MarkingScreen.jsx";
import { RetakeHistory } from "../RetakeProgress.jsx";
import { Chip, Icon, Modal } from "../ui.jsx";
import { countWords, speakableText } from "../../utils/sessionView.js";
import { Clara, CoachActions, Listen, Recording, useReviewAudio } from "../CoachLayout.jsx";

export function FixCard({ fix, onListen, partial = false }) {
  if (fix?.label !== "Top fix") return null;
  return (
    <section className="fix panel" data-testid={partial ? "quick-check" : "top-fix"}>
      <div className="flex">
        <h2 className="eyebrow"><Icon name="target" /> {partial ? "Quick check" : "Top fix"}</h2>
        {partial ? <span className="fix-progress" aria-hidden="true"><i className="studio-spinner" /></span>
          : <Listen text={fix.listen} onListen={onListen} label="the better phrase" />}
      </div>
      {fix.to ? (
        <h3>
          {fix.from && <><del>{fix.from}</del><Icon name="arrow" size={19} /><span className="sr-only"> becomes </span></>}
          <ins>{fix.to}</ins>
        </h3>
      ) : <p>{fix.sentence}</p>}
      {fix.reason && <p>{fix.reason}</p>}
    </section>
  );
}

function Verdict({ feedback }) {
  const chips = verdictChips(feedback);
  return chips.length ? (
    <div className="chip-row">{chips.map(chip => (
      <Chip key={chip.text} tone={chip.tone}>{chip.icon && chip.icon + " "}{chip.text}</Chip>
    ))}</div>
  ) : null;
}

export function ReviewBody({ turn, audio, clip, pending, partial, children, showVerdict = true }) {
  const { feedback, answer, source } = turn;
  // A partial fix belongs on the card. Wait for the full diff before
  // switching the learner's transcript to Changes.
  const marks = !partial && hasMarks(feedback);
  const natural = feedback?.natural_version?.trim();
  const player = audio?.listening;
  const playing = player?.text && player.text === speakableText(natural) && player.status !== "pending";
  const [selectedTab, setTab] = useState(null);
  const waiting = pending ? "checking" : partial ? "quick" : null;
  const tabs = ["Original", ...(marks ? ["Changes"] : []), ...(natural ? ["Natural"] : [])];
  const tab = tabs.includes(selectedTab) ? selectedTab : marks ? "Changes" : "Original";
  const fix = topFix(feedback);
  const notice = pending || partial ? null : reviewNotice(feedback);
  const versionNotice = notice && ["already_natural", "not_provided", "withheld"].includes(feedback?.natural_status);
  const tip = feedback?.content_tip || feedback?.tip;
  const segments = tab === "Changes" ? transcriptSegments(answer, feedback) : [];
  const categories = new Set(segments.map(segment => segment.category));
  const words = countWords(tab === "Natural" ? natural : answer);
  return (
    <div className="reviewgrid">
      <TranscriptSheet source={source} pending={waiting} onRead={setTab}>
        {waiting && (
          <>
            <div className="views-loading" aria-hidden="true"><span>Original</span><i /><i /></div>
            <div className="word-count">{answerFacts(turn)}</div>
          </>
        )}
        {tabs.length > 1 && (
          <div className="tabs" role="group" aria-label="Answer view"
            style={{ "--tab-count": tabs.length, "--active-tab": tabs.indexOf(tab) }}>
            {tabs.map(name => (
              <button key={name} aria-pressed={name === tab} onClick={() => { audio?.stop(); setTab(name); }}>{name}</button>
            ))}
          </div>
        )}
        {tabs.length > 1 && (tab === "Original" || (tab === "Natural" && !audio)) && (
          <div className="word-count">{words} {words === 1 ? "word" : "words"}</div>
        )}
        {tab === "Changes" && (
          <div className="mark-key">
            {categories.has("correction") && <span className="required">Correction</span>}
            {categories.has("suggestion") && <span className="optional">Optional wording</span>}
            {categories.has("fluency") && <span className="fluency">Fluency</span>}
          </div>
        )}
        {audio && tab === "Natural" && (
          <div className="player flex natural-player">
            {playing ? <>
              <span className="hint" role="status">
                {player.status === "waiting" ? "Waiting to continue…" : player.status === "loading" ? "Loading…" : "Playing"}
                {player.total > 1 && " · " + player.part + " / " + player.total}
              </span>
              <button className="sound round" onClick={audio.stop} aria-label="Stop the natural version">
                <Icon name="close" />
              </button>
            </> : <>
              <small>Natural version</small>
              <Listen text={natural} onListen={audio.listen} label="the natural version" />
            </>}
          </div>
        )}
        <p className="answer-copy" data-view={tab} key={tab}>
          {tab === "Changes" ? <MarkedText segments={segments} /> : tab === "Natural" ? natural : answer}
        </p>
        {versionNotice && <p className="version-note" data-testid="review-notice">{notice}</p>}
        {audio && tab !== "Natural" && clip && (
          <div className="player">
            <small>Your recording</small>
            <Recording clip={clip} duration={turn.duration} onPlay={audio.play} label="your recording" />
          </div>
        )}
      </TranscriptSheet>
      {pending || <aside className="coaching">
        {showVerdict && <Verdict feedback={feedback} />}
        <FixCard fix={fix} onListen={audio?.listen} partial={partial} />
        {tip && (
          <section className={feedback.content_tip || fix?.label !== "Top fix" ? "suggestion priority" : "suggestion"}>
            <div className="byline"><Icon name="light" /> {feedback.content_tip
              ? feedback.coverage === "partial" ? "What’s missing" : "Develop your answer"
              : "Next step"}</div>
            <p>{tip}</p>
          </section>
        )}
        {notice && !versionNotice && <p className="notice" data-testid="review-notice">{notice}</p>}
      </aside>}
      {children}
    </div>
  );
}

export function ReviewScreen({ turn, controller, actions, continuation, checking, interrupted }) {
  const audio = useReviewAudio(controller);
  const pending = checking && <MarkingScreen turn={turn} interrupted={interrupted} />;
  return (
    <>
      <section className="banner">
        <div className="byline">
          <span className="speaker-name"><Clara /> Clara{continuation && " · Continued"}</span>
          {!checking && <Verdict feedback={turn.feedback} />}
        </div>
        <h1>{turn.question}</h1>
        {!checking && <Listen text={turn.question} onListen={audio.listen} label="the question" />}
      </section>
      <ReviewBody turn={turn} audio={audio} pending={pending} partial={actions.preparing === "feedback"} showVerdict={false}
        clip={controller.recordings.first}>
        {!checking && (actions.preparing
          ? <footer className="dock byline" role="status" data-testid="preparing-next">
              {actions.preparing === "feedback" ? "Finishing your feedback…" : "Preparing your next question…"}
            </footer>
          : <CoachActions {...actions} />)}
      </ReviewBody>
      {!checking && <RetakeHistory turn={turn} />}
    </>
  );
}

export function ReadOnlyReviewSheet({ turns, index, part, onClose, swipe, step, desktop, dismissRef, offset, total, onBrowse }) {
  if (!turns?.length) return null;
  const content = (
    <section className="bottom-sheet history-review"
      data-testid="history-review" data-step={step} {...swipe}>
      <header className="sheet-bar history-review-head">
        <span className="pill"><Icon name="history" size={16} />{part} · Review · Q{index}</span>
        {total > 1 && (
          <nav aria-label="Review answers">
            <button type="button" className="icon-btn" onClick={() => onBrowse(1)}
              disabled={offset >= total} aria-label="Earlier answer"><Icon name="back" /></button>
            <button type="button" className="icon-btn" onClick={() => onBrowse(-1)}
              disabled={offset <= 1} aria-label="Later answer"><Icon name="chevron" /></button>
          </nav>
        )}
        <button className="icon-btn" type="button" data-dismiss aria-label="Close review" data-testid="close-review">
          <Icon name="close" />
        </button>
      </header>
      <div className="paper-scroll history-review-scroll" key={turns[0].id} tabIndex={0}
        role="region" aria-label="Answer and feedback">
        <h2 className="serif review-question">{turns[0].question}</h2>
        {turns.map((turn, i) => (
          <section key={turn.id} data-testid="history-segment">
            {turns.length > 1 ? <h3 className="kicker">{i === 0 ? "Main answer" : "Continuation"}</h3> : null}
            {i > 0 && <h3 className="serif">{turn.question}</h3>}
            <div className={desktop ? "coach history-wide" : "coach history-coach"}><ReviewBody turn={turn} /></div>
            <RetakeHistory turn={turn} />
          </section>
        ))}
      </div>
    </section>
  );
  return <Modal label={`${part} · Review question ${index}`} dismissRef={dismissRef} onClose={onClose}>{content}</Modal>;
}
