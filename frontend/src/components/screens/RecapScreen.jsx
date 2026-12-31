import { useEffect, useMemo, useState } from "react";
import { REPORT_TIMEOUT_MS } from "../../api.js";
import { topFix } from "../../utils/feedbackView.js";
import { parseReport } from "../../utils/reportView.js";
import { countWords, questionsFor } from "../../utils/sessionView.js";
import { Logo } from "../CoachLayout.jsx";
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
      <h2>This session</h2>
      {summary ? <p className="hint">{summary}</p> : null}
      {questions.length > 1 || !evidence ? (
        <div className="trend-groups">
          {[...groups].map(([part, items]) => (
            <div className="trend-group" key={part}>
              <b className="hint">{part} · Words per question</b>
              <div className="trend">
                {items.map(({ index, words }) => (
                  <div className="trend-col" key={index}>
                    <b>Q{index}</b>
                    <span className="word-track" aria-hidden="true">
                      <span className="trend-bar" style={{ width: `${words / max * 100}%` }} />
                    </span>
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
      <p className="kicker"><Icon name="clock" size={17} />{mock ? "Mock report" : "Practice recap"}</p>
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
      <h2>From your first answers</h2>
      {fixes.map(({ id, part, index, fix }) => (
        <div key={id}>
          <b className="hint">{part} · Q{index}</b>
          <p className="serif">{fix.from} → <strong>{fix.to}</strong></p>
        </div>
      ))}
    </section>
  );
}

function RecapPage({ desktop, testId, actions, notice, children }) {
  return (
    <main className={"screen paper recap" + (desktop ? " recap-desktop" : "")} data-testid={testId}>
      {desktop && (
        <header className="recap-head">
          <div><Logo /><div className="cta">{actions}</div></div>
        </header>
      )}
      <div className="paper-scroll recap-scroll">{notice}{children}</div>
      {!desktop && <footer className="cta">{actions}</footer>}
    </main>
  );
}

function ReportIntro({ mock, parsed }) {
  const estimate = parsed.ok && parsed.band;
  return (
    <section className={"recap-hero ink" + (mock ? " mock-report" : "")}>
      <div className="recap-focus">
        <p className="kicker"><Icon name="target" size={17} />{mock ? "Mock report · Next step" : "Practice recap · Today’s focus"}</p>
        <h1>{parsed.oneThing || "Review this session’s feedback."}</h1>
      </div>
      {estimate && (
        <section className="band" aria-label="Band estimate">
          <p className="kicker">Rough band estimate</p>
          <p>{estimate}</p>
          <p className="disclaimer">Practice feedback only. Not an official IELTS score.</p>
        </section>
      )}
    </section>
  );
}

function Skills({ criteria }) {
  return (
    <section className="recap-block skill-breakdown" aria-label="Four criteria">
      <h2>Skill breakdown</h2>
      <div className="criteria">
        {criteria.map((criterion) => (
          <article key={criterion.key} className={`criterion${criterion.muted ? " is-muted" : ""}`}>
            <h3>{criterion.title}</h3>
            <p>{criterion.comment || "Not enough evidence yet."}</p>
          </article>
        ))}
      </div>
    </section>
  );
}

function Examples({ examples, onListen }) {
  if (!examples.length) return null;
  return (
    <section className="recap-block examples" aria-label="Corrected examples">
      <h2>Corrected examples</h2>
      {examples.map(({ original, better }, i) => (
        <div className="recap-example" key={i}>
          <p className="hint">Original</p>
          <p className="serif">{original}</p>
          <p className="hint">Natural version</p>
          <div className="more-row">
            <p className="serif">{better}</p>
            <button className="spk" type="button" onClick={() => onListen(better)} aria-label={`Listen to example ${i + 1}`}>
              <Icon name="speaker" />
            </button>
          </div>
        </div>
      ))}
    </section>
  );
}

function ReportList({ title, items }) {
  if (!items.length) return null;
  return (
    <section className="recap-block" aria-label={title}>
      <h2>{title}</h2>
      <ol className="tasks">
        {items.map((item, i) => <li key={i}>{item}</li>)}
      </ol>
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

  const progress = useMemo(() => retakeProgress(turns, state.trainingMode), [turns, state.trainingMode]);
  const retakes = <RetakeRecap key="retakes" progress={progress} />;

  const mock = state.trainingMode === "mock";
  const trend = <SessionTrend turns={turns} evidence={parsed.evidence} />;
  // Sparse reviews have no examples below Skills. Use that space for evidence.
  const shortReview = desktop && !parsed.problems.length && !parsed.examples.length;

  if (reportStatus === "loading") {
    return (
      <RecapPage desktop={desktop} testId="recap-loading" notice={voiceNotice} actions={<>
        <button className="btn ghost" type="button" onClick={onDownload}>Save answers</button>
        <button className="btn main" type="button" onClick={onHome} data-testid="recap-home">Home</button>
      </>}>
        <RecapLoading mock={mock} startedAt={startedAt} />
        {!mock && <FirstAnswerFixes turns={turns} />}
        {retakes}
        {trend}
      </RecapPage>
    );
  }

  if (!report) {
    return (
      <RecapPage desktop={desktop} testId="recap-failed" notice={voiceNotice} actions={<>
        <button className="btn ghost" type="button" onClick={onHome}>Home</button>
        <button className="btn main" type="button" onClick={onRetry}>Try again</button>
      </>}>
        <section className="recap-hero ink">
          <p className="kicker">{mock ? "Mock report" : "Practice recap"}</p>
          <h1 className="serif" role="status">We couldn’t finish your {mock ? "report" : "recap"}.</h1>
          <p className="hint">Your answers are still here. Download a copy before closing this tab.</p>
          <button className="btn save-answers" type="button" onClick={onDownload} data-testid="download-answers">
            <Icon name="download" size={18} />Save answers
          </button>
        </section>
        {!mock && <FirstAnswerFixes turns={turns} />}
        {retakes}
        {trend}
      </RecapPage>
    );
  }

  if (parsed.statisticsOnly) {
    return (
      <RecapPage desktop={desktop} testId="recap-statistics" notice={voiceNotice} actions={<>
        <button className="btn ghost" type="button" onClick={onDownload}>Save</button>
        <button className="btn main" type="button" onClick={onHome}>Home</button>
      </>}>
        <section className="recap-hero ink">
          <p className="kicker">Session statistics</p>
          <h1 className="serif">Your answers are here.</h1>
        </section>
        <section className="recap-block assessment-retry">
          <p role="status">{reportStatus === "failed" ? "The retry failed. " : ""}
            Assessment is unavailable. No score was generated.</p>
          <button className="btn main" type="button" onClick={onRetry} data-testid="retry-assessment">
            Retry assessment
          </button>
        </section>
        {!mock && <FirstAnswerFixes turns={turns} />}
        {retakes}
        {trend}
      </RecapPage>
    );
  }

  return (
    <RecapPage desktop={desktop} testId="recap-screen" actions={<>
      <span className="save-hint" id="save-hint">Starting again clears this {mock ? "report" : "recap"}.</span>
      <button className="btn ghost" type="button" onClick={onDownload} aria-label="Save copy of this session">
        <Icon name="download" size={16} />
        Save copy
      </button>
      <button className="btn main" type="button" onClick={onHome} aria-describedby="save-hint" data-testid="practise-again">
        Practise again
      </button>
    </>}>
      {voiceNotice}
      <ReportIntro mock={mock} parsed={parsed} />
      {parsed.ok ? (
        <div className="report-columns">
          <div className="report-column">
            <Skills criteria={parsed.criteria} />
            <ReportList title="Answer feedback" items={parsed.problems} />
            <Examples examples={parsed.examples} onListen={onListen} />
            {shortReview && trend}
          </div>
          <div className="report-column">
            <ReportList title="Next time" items={parsed.tasks} />
            {phrases.length > 0 && (
              <section className="recap-block" aria-label="Phrases to keep">
                <h2>Phrases to keep</h2>
                <ul className="phrases">
                  {phrases.map((phrase) => (
                    <li key={phrase}>
                      <span className="serif">{phrase}</span>
                      <button className="spk" type="button" onClick={() => onListen(phrase)} aria-label={`Listen: ${phrase}`}>
                        <Icon name="speaker" />
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {retakes}
            {!shortReview && trend}
          </div>
        </div>
      ) : (
        <>
          {retakes}
          <pre className="raw-report">{report}</pre>
        </>
      )}
      {!(parsed.ok && parsed.band) && <p className="disclaimer">Practice feedback only. Not an official IELTS score.</p>}
    </RecapPage>
  );
}
