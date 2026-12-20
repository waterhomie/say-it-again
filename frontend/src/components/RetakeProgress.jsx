import { attemptsFor } from "../utils/retakeProgress.js";

function AttemptNote({ item }) {
  const { result, label, text, number, applied, before, after } = item;
  return (
    <article className="retake-note">
      <strong>Attempt {number} · {label}</strong>
      <p className="serif">{text}</p>
      {before && <p className={applied ? "applied" : "needed"}>{before} → {after}</p>}
      {result?.observation && <p>{result.observation}</p>}
      {result?.new_error && <p className="needed">New fix · {result.new_error} → {result.correction}</p>}
      {result?.next_step && <p>{result.next_step}</p>}
    </article>
  );
}

export function RetakeHistory({ turn }) {
  const items = attemptsFor(turn);
  if (!items.length) return null;
  return (
    <section className="recap-block retake-history" aria-label="Retakes">
      <p className="kicker">Your retakes</p>
      {items.slice().reverse().map(item => <AttemptNote key={item.number} item={item} />)}
    </section>
  );
}

export function RetakeRecap({ progress }) {
  if (!progress) return null;
  const { total, entries, fixed, remaining, highlight } = progress;
  const pending = entries.filter(({ latest }) => latest.status === "pending").length;
  return (
    <section className="recap-block retake-summary" data-testid="retake-summary" aria-label="Retake progress">
      <p className="kicker">Your retakes · {total} {total === 1 ? "try" : "tries"}</p>
      <p>Only first answers count towards your assessment. Here’s how your latest retakes went.</p>
      {pending > 0 && <p className="hint" role="status">Clara is still comparing {pending === 1 ? "one answer" : pending + " answers"}…</p>}
      {highlight && (
        <div className="retake-highlight">
          <strong>Keep this change · {highlight.title}</strong>
          {highlight.latest.before ? (
            <p className="serif">{highlight.latest.before} → <b>{highlight.latest.after}</b></p>
          ) : (
            <details>
              <summary>Compare the two answers</summary>
              <strong>First answer</strong>
              <p className="serif">{highlight.turn.answer}</p>
              <strong>Latest retake</strong>
              <p className="serif">{highlight.latest.text}</p>
            </details>
          )}
          <p>{highlight.latest.result.observation}</p>
        </div>
      )}
      {fixed.filter(entry => entry !== highlight).map(({ turn, latest, title }) => (
        <p key={turn.id} className="applied"><b>{title} · {latest.label}</b> · {latest.before
          ? latest.before + " → " + latest.after : latest.result.observation}</p>
      ))}
      {remaining.length > 0 && <div className="retake-remaining">
        <strong>Still to practise</strong>
        {remaining.map(({ turn, latest, title }) => (
          <div key={turn.id}>
            {latest.status === "remaining" && <p>{title} · {latest.before} → {latest.after}</p>}
            {latest.result.new_error && <p>{title} · New fix · {latest.result.new_error} → {latest.result.correction}</p>}
          </div>
        ))}
      </div>}
      {entries.map(({ title, turn, latest, attempts }) => (
        <details key={turn.id}>
          <summary>{title} · {latest.label}</summary>
          <strong>{turn.question}</strong>
          <p className="serif">{turn.answer}</p>
          {turn.attemptCount > attempts.length && <p className="hint">Showing the last three retakes.</p>}
          {attempts.map(item => <AttemptNote key={item.number} item={item} />)}
        </details>
      ))}
    </section>
  );
}
