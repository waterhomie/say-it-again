import { compareRetake, COVERAGE_CHIPS, phraseRange } from "../../utils/feedbackView.js";
import { Chip, Icon } from "../ui.jsx";
import { Clara, CoachActions, Listen, Recording, useReviewAudio } from "../CoachLayout.jsx";

const HEADLINES = {
  improved: "A stronger answer",
  mixed: "Some progress, one more step",
  similar: "A similar answer",
  needs_work: "Let’s revisit the question",
};

function Comparison({ number, retake, headline, fix, previousCoverage, onRetry }) {
  const result = retake.comparison;
  const pending = retake.comparisonStatus === "pending";
  const retry = ["failed", "interrupted"].includes(retake.comparisonStatus);
  const coverage = COVERAGE_CHIPS[result?.coverage];
  const previous = COVERAGE_CHIPS[previousCoverage];
  const improved = result?.change === "improved";
  return (
    <section className={"result comparison" + (improved ? "" : " neutral-result")}
      data-testid="retake-comparison" aria-live="polite">
      <div className="seal"><Icon name={improved ? "check" : pending ? "clock" : "chat"} size={26} /></div>
      <div className="comparison-body" key={retake.comparisonStatus}>
        <div className="eyebrow">Attempt {number}</div>
        <h1>{result ? HEADLINES[result.change] : headline}.</h1>
        {result ? <>
          <div className="chip-row">
            {previous && coverage && previous !== coverage && <>
              <Chip tone="neutral">{previous.text}</Chip><Icon name="arrow" size={15} />
            </>}
            {coverage && <Chip tone={coverage.tone}>{coverage.text}</Chip>}
            {result.focus === "resolved" && <Chip tone="mint">Top fix applied</Chip>}
            {result.focus === "rephrased" && <Chip tone="mint">Natural rephrasing</Chip>}
            {result.focus === "remaining" && <Chip tone="amber">Top fix still needed</Chip>}
          </div>
          <p>{result.observation}</p>
          {result.new_error && <p className="new-fix"><strong>New fix</strong> <del>{result.new_error}</del> → <ins>{result.correction}</ins></p>}
          {result.next_step && <p className="next-prompt"><Icon name="light" size={18} />{result.next_step}</p>}
        </> : <>
          {fix?.improved && <p>You said <strong>“{fix.second}”</strong>.</p>}
          {pending && <p className="comparing" role="status">Clara is comparing your answers. You can move on anytime.</p>}
          {retry && <p className="comparison-retry">Clara’s comparison is unavailable. <button className="link" onClick={onRetry}
            data-testid="retry-comparison"><Icon name="replay" size={16} />Retry comparison</button></p>}
          {!pending && !retry && <p>Compare both versions at your own pace.</p>}
        </>}
      </div>
    </section>
  );
}

function Attempt({ number, text, phrase, meta, duration, clip, audio, improved }) {
  const first = number === 1;
  const range = phraseRange(text, phrase);
  const label = first ? "First answer" : number === 2 ? "Second answer" : "Latest answer";
  return (
    <article className={"panel attempt" + (first ? "" : " second") + (improved ? " improved" : "")}>
      <div className="flex">
        <h2><span className="counter">{number}</span>{label}</h2>
        <span className="meta">{meta}</span>
      </div>
      <p>{range ? (
        <>{text.slice(0, range[0])}<mark className={first ? "old" : improved ? "" : "evidence"}>{text.slice(...range)}</mark>{text.slice(range[1])}</>
      ) : text}</p>
      <Recording clip={clip} duration={duration} label={label} onPlay={audio.play} />
    </article>
  );
}

export function RetakeScreen({ turn, retake, controller, actions }) {
  const audio = useReviewAudio(controller);
  const { headline, rows } = compareRetake(turn, retake);
  const fix = rows.find(item => item.key === "fix");
  const length = rows.find(item => item.key === "length");
  const pauses = rows.find(item => item.key === "hesitations");
  const number = (turn.attemptCount || turn.retakes?.length || 1) + 1;
  return (
    <>
      <Comparison {...{ number, retake, headline, fix }} previousCoverage={turn.feedback?.coverage}
        onRetry={controller.retryComparison} />
      <div className="comparetitle">
        <h3>{turn.question}</h3>
        <Listen text={turn.question} onListen={audio.listen} label="the question" />
      </div>
      <div className="attempt-grid">
        <Attempt number={1} text={turn.answer} phrase={turn.feedback?.correction?.quote} meta={length.first}
          duration={turn.duration} clip={controller.recordings.first} audio={audio} />
        <Attempt number={number} text={retake.text} meta={length.second}
          phrase={retake.comparison?.evidence || (fix?.improved ? fix.second : null)}
          improved={retake.comparison?.change === "improved"}
          duration={retake.duration} clip={controller.recordings.second} audio={audio} />
      </div>
      <div className="insight">
        <div className="byline"><Clara />This is practice only. Your first answer stays in the recap.</div>
        {pauses && <span className="meta">Hesitations · {pauses.first} → {pauses.second}</span>}
      </div>
      <CoachActions {...actions} comparing onBack={controller.cancelRetake} />
    </>
  );
}
