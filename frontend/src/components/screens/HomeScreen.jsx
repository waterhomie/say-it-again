import { useLayoutEffect } from "react";
import { PRACTICE_TYPES, TRAINING_MODES } from "../../config/appConfig.js";
import { greeting, greetingIcon, isSessionComplete, progressFor, questionsFor } from "../../utils/sessionView.js";
import { Icon } from "../ui.jsx";
import { hasSavedWork } from "../../utils/sessionStorage.js";
import { Sheet } from "../Sheets.jsx";
import { TopicBrowser } from "../TopicBrowser.jsx";
import { Clara } from "../CoachLayout.jsx";
import { HomeArtwork } from "../HomeArtwork.jsx";
import { sceneFor } from "../../assets/scenes.js";
import underline from "../../assets/underline.svg";

function PartPreview({ type, mock, scene, selected, hint, artwork }) {
  const title = mock && type.mockTitle ? "Full mock" : type.title;
  const part = type.value === "full" ? "All parts" : type.label;
  const choice = type.value === "part1" ? "Selected topic" : "Selected cue card";
  return (
    <aside className="part-preview" aria-live="polite" aria-atomic="true">
      <div className="scene" data-scene={type.value}>
        <HomeArtwork artwork={artwork} src={scene} mode={mock ? "mock" : "practice"} part={type.value} />
        <div className="scene-caption" key={scene}>
          <span>{part}<i />{type.minutes}</span>
          <h2>{title}</h2>
          <p className="scene-meta">{type.meta}</p>
          <p className="scene-rule">{hint}</p>
        </div>
      </div>
      <div className="preview-body">
        <div className="preview-copy" key={scene}>
          <p>{mock && type.mockDescription ? type.mockDescription : type.description}</p>
          {/* Selected labels are safe to show in both modes. Never reveal a live prompt here. */}
          <div className="preview-example">
            {selected ? (
              <><span><Icon name={type.value === "part1" ? "tag" : "card"} />{choice}</span>
                <strong className="topic-label">{selected}</strong></>
            ) : mock ? (
              <><span><Icon name="book" />Question selection</span>
                <strong>{type.value === "full" ? "All three parts, in order" : "Drawn from your question bank"}</strong></>
            ) : (
              <><span><Icon name="chat" />{type.exampleLabel || "Example question"}</span>
                <blockquote>{type.example}</blockquote></>
            )}
          </div>
        </div>
        {mock ? (
          <div className="exam-rule">
            <Icon name="clock" size={22} />
            <div><b>Exam conditions</b>
              <p>Answer each question once. Your feedback comes after the final question.</p></div>
          </div>
        ) : (
          <div className="clara-tip">
            <Clara />
            <div><b>Clara’s tip</b><p>{type.hint}</p></div>
          </div>
        )}
      </div>
    </aside>
  );
}

function ContinueCard({ resume, waiting, onResume }) {
  const { session } = resume;
  const recap = resume.atRecap || resume.report || (!resume.reviewTurnId && isSessionComplete(session));
  const reviewing = questionsFor(resume.turns || []).find(q => q.turns.some(t => t.id === resume.reviewTurnId));
  const progress = progressFor(reviewing ? { ...session, phase: reviewing.turns[0].phase } : session);
  const title = recap ? "Your recap" : (progress.label === "Part 1" && session?.part1_topic) || progress.label;
  const mode = resume.trainingMode === "mock" ? "Mock" : "Practice";
  const position = reviewing?.index || progress.current;
  const detail = recap ? mode : [progress.label !== title && progress.label,
    position && `Q${position} of ${progress.total}`].filter(Boolean).join(" · ");
  const action = !recap ? "Resume" : waiting ? "View progress" : resume.report ? "Open recap" : "Retry recap";
  return (
    <button className="resume-row" onClick={onResume} data-testid="resume-session">
      <Icon name="history" />
      <span><strong>{title}</strong>{detail && ` · ${detail}`}</span>
      <b>{action}</b> <Icon name="arrow" size={17} />
    </button>
  );
}

export function HomeScreen({ state, memo, resume, waiting, onChange, onStart, onResume, onRetryBank, sheet, setSheet, artwork }) {
  const saved = resume?.previous || resume;
  const savedMode = saved?.trainingMode === "mock" ? "mock" : "practice";
  const savedLabel = saved?.report || saved?.atRecap || isSessionComplete(saved?.session)
    ? "recap" : progressFor(saved?.session).label + " session";
  useLayoutEffect(() => { window.scrollTo(0, 0); }, []);
  const { trainingMode, practiceType, part1Topic, cueCardTitle, practiceOptions, questionBankSeason } = state;
  const seasons = practiceOptions.seasons || [];
  const season = seasons.find(option => option.id === (questionBankSeason || practiceOptions.default_season));
  const topics = season?.part1_topics || (practiceOptions.part1_topics || []).map(name => ({ name }));
  const cards = season?.cue_cards || practiceOptions.cue_cards || [];
  const interview = practiceType === "part1";
  const full = practiceType === "full";
  const selected = full ? "" : interview ? part1Topic : cueCardTitle;
  const options = (interview ? topics : cards).map(item => ({ ...item, label: item.name || item.title }));
  const mock = trainingMode === "mock";
  const type = PRACTICE_TYPES.find(item => item.value === practiceType);
  const hint = TRAINING_MODES.find(mode => mode.value === trainingMode)?.hint;
  const resumeMode = resume?.trainingMode === "mock" ? "mock" : "practice";
  const close = () => setSheet("");
  const ready = state.bankStatus === "ready";
  const chooseSeason = id => {
    if (id !== season?.id) onChange({ questionBankSeason: id, part1Topic: "", cueCardTitle: "" });
  };
  return (
    <>
      <div className="coach exam-home" data-mode={trainingMode} data-testid="home-screen">
        <main className="shell home start-page" data-saved={Boolean(resume)}>
          <div className="intro">
            {resume && trainingMode === resumeMode ? <ContinueCard {...{ resume, waiting, onResume }} />
              : <div className="eyebrow"><Icon name={greetingIcon()} />{greeting()}</div>}
            <h1>{mock ? "Ready for a " : "Ready to speak "}<em>{mock ? "mock?" : "again?"}<img className="swash" src={underline} alt="" /></em></h1>
            <p className="hint"><Icon name={mock ? "clock" : "chat"} size={18} />{hint}</p>
          </div>
          <PartPreview {...{ type, mock, selected, hint, artwork }} scene={sceneFor(state)} />
          <section className="setup" aria-label="New session">
            <div className="parts" role="group" aria-label="What to practise">
              {PRACTICE_TYPES.map(part => (
                <button key={part.value} aria-pressed={type === part} onClick={() => onChange({ practiceType: part.value })}
                  data-testid={"part-" + part.value}>
                  {type === part && <span className="chosen"><Icon name="check" size={13} strokeWidth={3} /></span>}
                  <span className="particon"><Icon name={part.icon} size={24} /></span>
                  <span className="part-text"><small>{part.value === "full" ? "All parts" : part.label}</small>
                    <strong>{mock && part.mockTitle ? "Full mock" : part.title}</strong></span>
                  <span className="dur"><Icon name="clock" size={14} />{part.minutes}</span>
                </button>
              ))}
            </div>
            <div className="rows">
              {ready ? (
                <>
                  <button className="row" data-testid="question-bank-season" onClick={() => setSheet("season")}>
                    <Icon name="book" />Question bank<b>{season?.label.split(" · ")[0] || practiceOptions.question_bank_label}</b><Icon name="chevron" />
                  </button>
                  {full && <div className="row auto-topics">
                    <Icon name="card" />Topics<b>Automatic</b>
                  </div>}
                  {!full && <button className="row" data-testid="topic-select" onClick={() => setSheet("topics")}>
                    <Icon name={interview ? "tag" : "card"} />{interview ? "Topic" : "Cue card"}
                    <b className="topic-label">{selected || "Any"}</b><Icon name="chevron" />
                  </button>}
                </>
              ) : state.bankStatus === "failed" ? (
                <button className="row" onClick={onRetryBank} data-testid="retry-bank">Couldn’t load the question bank. Try again</button>
              ) : <p className="row" role="status">Loading the question bank…</p>}
            </div>
            <div className="dock">
              <button className="primary" disabled={!ready} data-testid="start-button"
                onClick={() => hasSavedWork(resume) ? setSheet("new") : onStart()}>
                Start {trainingMode}<Icon name="arrow" size={20} />
              </button>
            </div>
          </section>
        </main>
      </div>
      {sheet === "new" && (
        <Sheet title="Start a new session?" onClose={close} testId="new-session-sheet">
          <div className="end-sheet-body">
            <p className="hint">
              Your first answer will replace the saved {savedMode} {savedLabel} on this device once it’s accepted.
              {resume.previous && " Starting over will also discard your current draft."}
            </p>
            <div className="end-sheet-actions">
              <button className="btn main" onClick={onResume}>Open saved session</button>
              <button className="btn ghost" data-testid="confirm-new-session" onClick={onStart}>Start new session</button>
            </div>
          </div>
        </Sheet>
      )}
      {sheet === "season" && (
        <Sheet title="Question bank" onClose={close}>
          <div className="bank-options">
            {seasons.map(item => (
              <button key={item.id} data-dismiss aria-pressed={item === season} onClick={() => chooseSeason(item.id)}>
                <span>{item.label}<small>{item.note}</small>
                  <small>{item.part1_topics.length} Part 1 topics · {item.cue_cards.length} cue cards</small></span>
                {item === season && <Icon name="check" />}
              </button>
            ))}
            {!seasons.length && <p>{practiceOptions.question_bank_label} · {topics.length} topics · {cards.length} cards</p>}
          </div>
        </Sheet>
      )}
      {sheet === "topics" && <TopicBrowser title={interview ? "Choose a topic" : "Choose a cue card"} options={options}
        selected={selected} interview={interview} showPreview={!mock && practiceType === "part2"} onClose={close}
        onSelect={value => onChange(interview ? { part1Topic: value } : { cueCardTitle: value })} />}
      {sheet === "history" && (
        <Sheet title="On this device" onClose={close}>
          <div className="bank-options">
            {resume && <button onClick={onResume}>Open saved {resumeMode} <Icon name="arrow" /></button>}
            {memo?.text && <p data-testid="memo"><b>From last time</b><br />{memo.text}</p>}
          </div>
        </Sheet>
      )}
    </>
  );
}
