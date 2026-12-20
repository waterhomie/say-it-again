import { useEffect, useMemo, useState } from "react";
import { REPORT_TIMEOUT_MS } from "../../api.js";
import { topFix } from "../../utils/feedbackView.js";
import { parseReport } from "../../utils/reportView.js";
import { countWords, questionsFor } from "../../utils/sessionView.js";
import { Icon } from "../ui.jsx";
import { RetakeRecap } from "../RetakeProgress.jsx";
import { retakeProgress } from "../../utils/retakeProgress.js";

function SessionTrend({ turns, evidence }) {
  const questions = questionsFor(turns);
  if (!questions.length && !evidence) return null;
  const hasContinuation = questions.some((question) => question.turns.length > 1);
  const summary = hasContinuation
    ? (evidence || "").replace(/^(\d+) (?:scored )?answers?\b/, `${questions.length} ${questions.length === 1 ? "question" : "questions"}, $1 submissions`)
    : evidence;
  const groups = new Map();
  let max = 1;
  for (const { part, index, turns: segments } of questions) {
    const words = segments.reduce((sum, turn) => sum + (turn.feedback?.word_count ?? countWords(turn.answer)), 0);
    if (!groups.has(part)) groups.set(part, []);
    groups.get(part).push({ index, words });
    max = Math.max(max, words);
  }
  return (
    <section className="recap-block session-trend" aria-label="This session">
      <p className="kicker">THIS SESSION</p>
      {summary ? <p className="hint">{summary}</p> : null}
      {questions.length > 1 || !evidence ? (
        <div className="trend-groups">
          {[...groups].map(([part, items]) => (
            <div className="trend-group" key={part}>
              <b className="hint">{part} · Words per question</b>
              <div className="trend">
                {items.map(({ index, words }) => (
                  <div className="trend-col" key={index}>
                    <span className="trend-bar" style={{ height: `${Math.max(8, (words / max) * 64)}px` }} />
                    <b>Q{index}</b>
                    <small>{words}</small>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      ) : null}
      {hasContinuation ? (
        <p className="hint">Part 2 Q1 includes your continuation.</p>
      ) : null}
      {questions.length > 0 && (
        <details className="session-answers">
          <summary>{questions.length === 1 ? "Read your answer" : "Read your answers"}</summary>
          {questions.map(({ part, index, turns: segments }) => (
            <div className="recap-example" key={segments[0].id}>
              <b className="hint">{part} · Q{index}</b>
              <p>{segments[0].question}</p>
              {segments.map(turn => <p className="serif" key={turn.id}>{turn.answer}</p>)}
            </div>
          ))}
        </details>
      )}
    </section>
  );
}

function RecapLoading({ mock, startedAt }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const elapsed = Math.max(0, Math.floor((now - (startedAt ?? now)) / 1000));
  return (
    <section className="recap-hero ink">
      <p className="kicker">{mock ? "Mock report" : "Practice recap"}</p>
      <h1 className="serif" role="status">Clara is writing your {mock ? "report" : "recap"}…</h1>
      <p className="hint" role="timer">{elapsed}s elapsed · Up to {REPORT_TIMEOUT_MS / 1000}s</p>
      <p className="hint">You can go home while you wait. Keep this tab open.</p>
    </section>
  );
}

function FirstAnswerFixes({ turns }) {
  const fixes = questionsFor(turns).flatMap(({ part, index, turns: segments }) =>
    segments.flatMap(turn => {
      const fix = topFix(turn.feedback);
      return fix?.to && turn.feedback?.correction?.quote_in_answer
        ? [{ id: turn.id, part, index, fix }] : [];
    }));
  if (!fixes.length) return null;
  return (
    <section className="recap-block first-fixes" aria-label="First answer fixes">
      <p className="kicker">From your first answers</p>
      {fixes.map(({ id, part, index, fix }) => (
        <div key={id}>
          <b className="hint">{part} · Q{index}</b>
          <p className="serif">{fix.from} → <strong>{fix.to}</strong></p>
        </div>
      ))}
    </section>
  );
}

export function RecapScreen({ state, startedAt, voiceNotice, desktop = false, onRetry, onHome, onDownload, onListen }) {
  const { report, reportStatus, turns } = state;
  const parsed = useMemo(() => parseReport(report), [report]);
  const phrases = useMemo(() => {
    const fromTurns = turns.map((turn) => topFix(turn.feedback)).filter((fix) => fix?.to).map((fix) => fix.to);
    const examples = new Set(parsed.examples.map((example) => example.better));
    return [...new Set(fromTurns)].filter((phrase) => !examples.has(phrase)).slice(0, 6);
  }, [parsed.examples, turns]);

  const layout = desktop ? " recap-desktop" : "";
  const progress = useMemo(() => retakeProgress(turns, state.trainingMode), [turns, state.trainingMode]);
  const retakes = <RetakeRecap key="retakes" progress={progress} />;

  if (reportStatus === "loading") {
    const mock = state.trainingMode === "mock";
    return (
      <main className={"screen paper recap" + layout} data-testid="recap-loading">
        <div className="paper-scroll recap-scroll">
          <RecapLoading mock={mock} startedAt={startedAt} />
          {retakes}
          <SessionTrend turns={turns} />
          {!mock && <FirstAnswerFixes turns={turns} />}
        </div>
        <footer className="cta">
          <button className="btn ghost" type="button" onClick={onDownload}>Save answers</button>
          <button className="btn main" type="button" onClick={onHome} data-testid="recap-home">Home</button>
        </footer>
      </main>
    );
  }

  if (!report) {
    return (
      <main className={"screen paper recap" + layout} data-testid="recap-failed">
        <div className="paper-scroll recap-scroll">
          <section className="recap-hero ink">
            <h1 className="serif">We couldn't make your recap.</h1>
            <p className="hint">Your answers are still saved on this device.</p>
          </section>
          {retakes}
          <SessionTrend turns={turns} />
          {state.trainingMode === "practice" && <FirstAnswerFixes turns={turns} />}
        </div>
        <footer className="cta">
          <button className="btn ghost" type="button" onClick={onHome}>Home</button>
          <button className="btn main" type="button" onClick={onRetry}>Try again</button>
        </footer>
      </main>
    );
  }

  if (parsed.statisticsOnly) {
    return (
      <main className={"screen paper recap" + layout} data-testid="recap-statistics">
        <div className="paper-scroll recap-scroll">
          <section className="recap-hero ink">
            <p className="kicker">SESSION STATISTICS</p>
            <h1 className="serif">Your answers are here.</h1>
          </section>
          {retakes}
          <SessionTrend turns={turns} evidence={parsed.evidence} />
          {state.trainingMode === "practice" && <FirstAnswerFixes turns={turns} />}
          <section className="recap-block">
            <p role="status">{reportStatus === "failed" ? "The retry failed. " : ""}
              Assessment is unavailable. No score was generated.</p>
            <button className="btn main" type="button" onClick={onRetry} data-testid="retry-assessment">
              Retry assessment
            </button>
          </section>
        </div>
        <footer className="cta">
          <button className="btn ghost" type="button" onClick={onDownload}>Save</button>
          <button className="btn main" type="button" onClick={onHome}>Home</button>
        </footer>
      </main>
    );
  }

  return (
    <main className={"screen paper recap" + layout} data-testid="recap-screen">
      <div className="paper-scroll recap-scroll">
        {voiceNotice}
        <section className="recap-hero ink">
          <p className="kicker">{state.trainingMode === "mock" ? "MOCK REPORT" : "PRACTICE RECAP"} · NEXT PRACTICE</p>
          <h1 className="serif">{parsed.oneThing || "Review this session’s feedback."}</h1>
        </section>

        {retakes}
        {parsed.ok ? (
          <>
            <section className="criteria" aria-label="Four criteria">
              {parsed.criteria.map((criterion) => (
                <article key={criterion.key} className={`criterion${criterion.muted ? " is-muted" : ""}`}>
                  <b>{criterion.title}</b>
                  <p>{criterion.comment || "Not enough evidence yet."}</p>
                </article>
              ))}
            </section>

            <SessionTrend turns={turns} evidence={parsed.evidence} />

            {parsed.problems.length ? (
              <section className="recap-block" aria-label="Answer feedback">
                <p className="kicker">ANSWER FEEDBACK</p>
                <ol className="tasks">
                  {parsed.problems.map((problem, i) => <li key={i}>{problem}</li>)}
                </ol>
              </section>
            ) : null}

            {parsed.examples.length ? (
              <section className="recap-block" aria-label="Corrected examples">
                <p className="kicker">CORRECTED EXAMPLES</p>
                {parsed.examples.map(({ original, better }, i) => (
                  <div className="recap-example" key={i}>
                    <p className="hint">Original</p>
                    <p className="serif">{original}</p>
                    <p className="hint">Natural version</p>
                    <div className="more-row">
                      <p className="serif">{better}</p>
                      <button className="spk" type="button" onClick={() => onListen(better)} aria-label={`Listen to example ${i + 1}`}>
                        <Icon name="speaker" size={16} />
                      </button>
                    </div>
                  </div>
                ))}
              </section>
            ) : null}

            {phrases.length ? (
              <section className="recap-block" aria-label="Phrases to keep">
                <p className="kicker">PHRASES TO KEEP</p>
                <ul className="phrases">
                  {phrases.map((phrase) => (
                    <li key={phrase}>
                      <span className="serif">{phrase}</span>
                      <button className="spk" type="button" onClick={() => onListen(phrase)} aria-label={`Listen: ${phrase}`}>
                        <Icon name="speaker" size={16} />
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}

            {parsed.tasks.length ? (
              <section className="recap-block" aria-label="Next time">
                <p className="kicker">NEXT TIME</p>
                <ol className="tasks">
                  {parsed.tasks.map((task, i) => <li key={i}>{task}</li>)}
                </ol>
              </section>
            ) : null}

            {parsed.band ? (
              <section className="recap-block band" aria-label="Band estimate">
                <p className="kicker">ROUGH BAND ESTIMATE</p>
                <p>{parsed.band}</p>
              </section>
            ) : null}
          </>
        ) : (
          <pre className="raw-report">{report}</pre>
        )}

        <p className="disclaimer">Practice feedback only. Not an official IELTS score.</p>
      </div>

      <footer className="cta">
        <button className="btn ghost" type="button" onClick={onDownload} aria-label="Download record">
          <Icon name="download" size={16} />
          Save
        </button>
        <button className="btn main" type="button" onClick={onHome} data-testid="practise-again">
          Practise again
        </button>
      </footer>
    </main>
  );
}
