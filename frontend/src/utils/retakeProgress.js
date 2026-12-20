import { phraseRange } from "./feedbackView.js";
import { questionsFor } from "./sessionView.js";

const PROGRESS = {
  resolved: "Top fix applied",
  rephrased: "Natural rephrasing",
  remaining: "Still to practise",
  improved: "Stronger answer",
  unclear: "Compared",
  pending: "Comparing…",
  failed: "Comparison unavailable",
  interrupted: "Comparison interrupted",
  local: "Not assessed",
};

// Describe only checked evidence. A different sentence, or simply including
// the suggested words, doesn't prove that the original error was corrected.
function describe(turn, attempt, number) {
  const result = attempt.comparisonStatus === "ready" ? attempt.comparison : null;
  const fix = turn.feedback.correction;
  const evidence = result?.evidence && phraseRange(attempt.text, result.evidence);
  const anchored = fix?.quote_in_answer && fix.replacement && phraseRange(turn.answer, fix.quote);
  const checked = evidence && ["direct", "partial"].includes(result.coverage);
  let status = result ? "unclear" : attempt.comparisonStatus || "local";
  if (checked && result.change === "improved" && result.focus === "unclear") status = "improved";
  if (anchored && checked) {
    if (result.focus === "remaining" || result.focus === "rephrased") status = result.focus;
    if (result.focus === "resolved" && phraseRange(attempt.text, fix.replacement)) status = "resolved";
  }
  // Evidence can quote a different part of the answer. Only pair phrases
  // when the exact target is known. Show both full answers for a paraphrase.
  const pair = status === "resolved" || status === "remaining";
  return {
    number, text: attempt.text, result, status, label: PROGRESS[status] || PROGRESS.local,
    applied: status === "resolved" || status === "rephrased",
    before: pair ? fix.quote : null,
    after: pair ? fix.replacement : null,
  };
}

export function attemptsFor(turn) {
  if (!turn.feedback?.coaching || !turn.retakes?.length) return [];
  const total = turn.attemptCount ?? turn.retakes.length;
  return turn.retakes.map((item, i) => describe(turn, item, total - turn.retakes.length + i + 2));
}

// Use the most recent retake per answer, even when an older request finishes
// later. Part 2 continuations belong to the same question as the long turn.
export function retakeProgress(turns, mode) {
  if (mode !== "practice") return null;
  const entries = [];
  let total = 0;
  for (const { part, index, turns: segments } of questionsFor(turns)) {
    segments.forEach((turn, i) => {
      const attempts = attemptsFor(turn);
      if (!attempts.length) return;
      total += turn.attemptCount ?? attempts.length;
      const title = part + " · Q" + index + (i ? " · Continued" : "");
      entries.push({ title, turn, attempts, latest: attempts.at(-1) });
    });
  }
  if (!total) return null;
  const fixed = entries.filter(entry => entry.latest.applied);
  const remaining = entries.filter(({ latest }) => latest.status === "remaining" || latest.result?.new_error);
  const highlight = fixed.find(({ latest }) => latest.result.change === "improved")
    || entries.find(({ latest }) => latest.status === "improved") || fixed[0];
  return { total, entries, fixed, remaining, highlight };
}
