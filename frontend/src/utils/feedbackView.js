import { SCREENS } from "../state/initialState.js";
import { countWords } from "./sessionView.js";

// Turns the backend `feedback` payload (see backend/answer_feedback_service.py)
// into what the review, retake and recap screens render. Pure functions only.
//
// Honesty rules (from the V2.2 design review):
// - never invent a correction, category, or "not heard" mark the backend did not send;
// - pace and hesitations are descriptive (neutral colour), not judgements;
// - pronunciation is never scored from text.

const FILLERS = new Set(["um", "umm", "uh", "uhh", "er", "erm", "hmm", "ah", "eh"]);

export const COVERAGE_CHIPS = {
  direct: { tone: "mint", text: "Direct answer", icon: "✓" },
  partial: { tone: "amber", text: "Partially answered" },
  off_topic: { tone: "rose", text: "Off topic" },
  insufficient: { tone: "neutral", text: "Too short to judge" },
};

const KIND_CHIPS = {
  relevant: { tone: "mint", text: "On topic" },
  off_topic: { tone: "rose", text: "Off topic" },
  insufficient: { tone: "amber", text: "Too short to judge" },
  transcript_uncertain: { tone: "amber", text: "Check the transcript" },
  clarification: { tone: "neutral", text: "You asked for help" },
  instruction: { tone: "neutral", text: "Not an answer yet" },
  system_copy: { tone: "amber", text: "Use your own words" },
};

const PACE_TEXT = {
  slow: "Pace: a bit slow",
  good: "Pace: natural",
  fast: "Pace: a bit fast",
};

export function shouldReview(mode, turn) {
  return mode === "practice" && Boolean(turn.feedback?.coaching)
    && !(turn.phase === "part3" && turn.feedback.kind === "clarification");
}

// The transcript, first fix and full review share a layout. Only the
// final answer can advance the session or enter turn history.
export function reviewForWorkspace({ trainingMode, screen, marking, busy, turns, activeTurnId, retake }) {
  if (trainingMode !== "practice") return null;
  if (screen === SCREENS.MARKING && marking) {
    if (busy === "sending" && marking.turn?.feedback?.available && shouldReview(trainingMode, marking.turn)
      && (!marking.partial || phraseRange(marking.transcript, marking.turn.feedback.correction?.quote))) {
      return { turn: marking.turn, preparing: marking.partial ? "feedback" : "question" };
    }
    const { id, question, phase, source, duration, transcript } = marking;
    return { turn: { id, question, phase, source, duration, answer: transcript }, checking: true };
  }
  if (screen !== SCREENS.REVIEW && screen !== SCREENS.RETAKE) return null;
  const comparing = screen === SCREENS.RETAKE;
  const id = comparing ? retake?.turnId : activeTurnId;
  const turn = turns.find(item => item.id === id);
  return turn && shouldReview(trainingMode, turn) ? { turn, comparing } : null;
}

export function verdictChips(feedback) {
  if (!feedback) return [];
  const chips = [];
  // Older saved reviews only know relevance. Don't upgrade them to "Direct answer".
  if (feedback.coaching) {
    const coverage = COVERAGE_CHIPS[feedback.coverage];
    const kind = KIND_CHIPS[feedback.kind];
    if (coverage) chips.push(coverage);
    else if (kind) chips.push({ ...kind, icon: feedback.kind === "relevant" ? "✓" : "" });
  }
  if (feedback.pace) {
    const wpm = feedback.words_per_minute ? ` · ${Math.round(feedback.words_per_minute)} wpm` : "";
    chips.push({ tone: "neutral", text: `${PACE_TEXT[feedback.pace]}${wpm}` });
  }
  if (feedback.hesitations?.length !== undefined && feedback.pace) {
    const count = feedback.hesitation_count || 0;
    chips.push({ tone: "neutral", text: count === 1 ? "1 hesitation" : `${count} hesitations` });
  }
  return chips;
}

function cleanEditText(text) {
  // Older saved edits added spaces between every token, including punctuation.
  return text.replace(/\s+([,.!?;:])/g, "$1")
    .replace(/(\p{L})\s+(['’])\s+(?=(?:t|s|m|d|re|ve|ll)\b)/giu, "$1$2");
}

// Track source words only. Insertions never shift audio hesitation offsets.
export function transcriptSegments(answer, feedback) {
  const segments = [];
  const hesitations = new Map(feedback?.hesitations?.map(h => [h.word_index, h.text.toLowerCase()]));
  let word = 0;
  function original(text, category) {
    const type = category ? "del" : "text";
    let start = 0;
    function append(part) {
      const punctuation = !/[\p{L}\p{N}]/u.test(part);
      segments.push(punctuation ? { type: "text", text: part } : { type, category, text: part });
    }
    for (const match of text.matchAll(/[A-Za-z']+/g)) {
      if (hesitations.get(word++) !== match[0].toLowerCase()) continue;
      if (match.index > start) append(text.slice(start, match.index));
      segments.push({ type: "filler", category: "fluency", text: match[0] });
      start = match.index + match[0].length;
    }
    if (start < text.length) append(text.slice(start));
  }
  const edits = feedback?.edits || [];
  if (edits.length) {
    for (const edit of edits) {
      const category = edit.category || "suggestion";
      // The Natural tab keeps formatting edits. Don't grade a comma as a language change.
      if (edit.op !== "equal" && !/[\p{L}\p{N}]/u.test(edit.text + (edit.replacement || ""))) {
        if (edit.op !== "delete") segments.push({ type: "text", text: edit.replacement || edit.text });
        continue;
      }
      if (segments.length) segments.push({ type: "text", text: " " });
      if (edit.op !== "insert") original(cleanEditText(edit.text), edit.op === "equal" ? null : category);
      if (edit.op === "replace") segments.push({ type: "text", text: " " });
      if (edit.op === "insert" || edit.op === "replace") {
        segments.push({ type: "ins", category, text: cleanEditText(edit.replacement || edit.text) });
      }
    }
    return tidyPunctuation(segments);
  }
  const correction = feedback?.correction;
  if (correction?.quote && correction.quote_in_answer) {
    const range = phraseRange(answer, correction.quote);
    if (range) {
      original(answer.slice(0, range[0]));
      original(answer.slice(...range), "correction");
      segments.push({ type: "text", text: " " });
      segments.push({ type: "ins", category: "correction", text: correction.replacement?.replace(/[.,;:!?…]+$/u, "") || "" });
      original(answer.slice(range[1]));
      return segments;
    }
  }
  original(answer);
  return segments;
}

function tidyPunctuation(segments) {
  // Closing punctuation can start a new edit and should still hug the previous word.
  const out = [];
  segments.forEach((segment) => {
    const previous = out[out.length - 1];
    if (/^[,.!?;:]/.test(segment.text) && previous?.type === "text" && previous.text === " ") {
      out.pop();
    }
    out.push(segment);
  });
  return out;
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function hasMarks(feedback) {
  return Boolean(feedback?.hesitations?.length || feedback?.edits?.some((edit) => edit.op !== "equal") || feedback?.correction?.quote_in_answer);
}

// Older saved reviews only have natural_version. Never reconstruct a
// correction from coloured spans, which can also contain optional edits.
export function answerVersions(feedback) {
  if (!feedback || feedback.coaching === false || feedback.available === false ||
      feedback.natural_status === "unavailable") return {};
  const corrected = feedback.corrected_version?.trim();
  const natural = feedback.natural_version?.trim();
  const versions = {};
  if (corrected) versions.Corrected = corrected;
  if (natural && !feedback.correction_only && natural !== corrected) versions.Natural = natural;
  return versions;
}

// A missing Natural tab alone says nothing about how good the answer was.
export function reviewNotice(feedback) {
  if (feedback?.coaching === false) return null;
  if (!feedback?.available || feedback.natural_status === "unavailable") {
    return "Feedback isn’t available for this answer. You can still review your answer here.";
  }
  if (feedback.natural_version?.trim()) return null;
  if (feedback.corrected_version?.trim() && feedback.natural_status !== "withheld") return null;
  switch (feedback.natural_status) {
    case "already_natural":
      return "Clara thinks your wording already sounds natural.";
    case "withheld":
      return "Clara couldn’t verify that a full rewrite would keep your meaning.";
    case "not_provided":
      return "Clara didn’t provide a full rewrite this time.";
    default:
      // Disabled rewrites and older sessions share the neutral empty state.
      return feedback.correction || hasMarks(feedback) || feedback.tip || feedback.content_tip
        ? null : "No specific correction was suggested for this answer.";
  }
}

// The one thing shown open on the review screen.
export function topFix(feedback) {
  if (!feedback?.coaching) return null;
  const correction = feedback.correction;
  if (correction?.replacement) {
    return {
      label: "Top fix",
      from: correction.quote,
      to: correction.replacement,
      sentence: correction.sentence,
      listen: correction.replacement,
      reason: correction.reason || correction.sentence?.match(/["”]\s+because\s+(.+)$/i)?.[1]?.replace(/^[a-z]/, letter => letter.toUpperCase()),
    };
  }
  if (correction?.sentence) {
    return { label: "Top fix", sentence: correction.sentence, listen: null };
  }
  if (feedback.tip) {
    return { label: "Next step", sentence: feedback.tip, listen: null };
  }
  return null;
}

export function countHesitations(text) {
  const words = (String(text || "").match(/[A-Za-z']+/g) || []).map((word) => word.toLowerCase());
  let count = 0;
  words.forEach((word, index) => {
    if (FILLERS.has(word)) count += 1;
    else if (index > 0 && word === words[index - 1] && !["very", "really", "so"].includes(word)) count += 1;
  });
  return count;
}

// Immediate, descriptive feedback while the model checks the answer.
export function answerFacts({ answer, source, duration }) {
  const words = countWords(answer);
  const facts = [words + (words === 1 ? " word" : " words")];
  if (source === "audio") {
    if (duration > 0) facts.push(Math.round(duration) + "s");
    const hesitations = countHesitations(answer);
    if (hesitations) facts.push(hesitations + (hesitations === 1 ? " possible hesitation" : " possible hesitations"));
  }
  return facts.join(" · ");
}

// Only an explicit, changed practice attempt can request coaching.
// Keep the session, recording and unrelated turns off the wire.
export function retakePayload(mode, turn, latest) {
  if (mode !== "practice" || !turn?.feedback?.coaching || turn.phase === "identity") return null;
  const words = text => text.toLowerCase().replace(/’/g, "'").replace(/[^\p{L}\p{N}']+/gu, " ").trim();
  if (!words(latest) || words(turn.answer) === words(latest)) return null;
  const { correction, content_tip } = turn.feedback;
  const fix = correction?.quote_in_answer && correction.quote?.length <= 200 && correction.replacement?.length <= 200;
  return {
    practice_mode: true, phase: turn.phase, question: turn.question,
    first_answer: turn.answer, latest_answer: latest,
    ...(fix && { fix_quote: correction.quote, fix_replacement: correction.replacement }),
    ...(content_tip && { content_tip }),
  };
}

// Always available immediately, including offline. Word overlap alone
// cannot establish whether an answer addressed the question better.
export function compareRetake(turn, retake) {
  const rows = [];
  let headline = "Compare your two answers";
  const fix = topFix(turn.feedback);
  if (fix?.to) {
    const normalize = (value) => String(value).replace(/’/g, "'").replace(/\s+/g, " ").trim();
    const answer = normalize(retake.text);
    const replacements = phraseMatches(answer, fix.to);
    const used = replacements.length > 0;
    // An expansion can contain the entire original phrase, e.g. "I play" → "I play chess".
    const originals = phraseMatches(answer, fix.from);
    const stillOld = originals.some((old) => !replacements.some((replacement) =>
      replacement.index <= old.index && replacement.index + replacement[0].length >= old.index + old[0].length));
    const unchanged = normalize(turn.answer).toLowerCase() === answer.toLowerCase();
    headline = unchanged ? "Compare your two answers" : stillOld ? "The original phrase is still there"
      : used ? "You used the suggested phrase" : "You used different wording";
    rows.push({
      key: "fix", label: "Top fix", first: fix.from || "—",
      second: stillOld ? fix.from : used ? fix.to : unchanged ? "Same wording" : "Different wording",
      improved: used && !stillOld && !unchanged,
    });
  }
  rows.push({
    key: "length", label: "Length",
    first: lengthText({ words: turn.feedback?.word_count ?? countWords(turn.answer), duration: turn.duration }),
    second: lengthText({ words: countWords(retake.text), duration: retake.duration }),
  });
  if (turn.source === "audio" && retake.source === "audio") {
    const first = turn.feedback?.hesitation_count ?? countHesitations(turn.answer);
    const second = countHesitations(retake.text);
    rows.push({ key: "hesitations", label: "Hesitations", first, second });
  }
  return { rows, headline };
}

// Compare and highlight the same word boundaries. A model sometimes
// includes sentence punctuation inside a quoted phrase used mid-sentence.
function phraseMatches(text, phrase) {
  const words = phrase?.trim().replace(/[.,;:!?…]+$/u, "").trim();
  if (!words) return [];
  const tokens = words.replace(/’/g, "'").split(/\s+/).map(escapeRegExp);
  const pattern = new RegExp("(?<![\\w'])" + tokens.join("\\s+") + "(?![\\w'])", "gi");
  return [...text.replace(/’/g, "'").matchAll(pattern)];
}

export function phraseRange(text, phrase) {
  const [match] = phraseMatches(text, phrase);
  return match ? [match.index, match.index + match[0].length] : null;
}

function lengthText({ words, duration }) {
  return duration ? `${words} words · ${Math.round(duration)}s` : `${words} words`;
}
