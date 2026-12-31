// Only a verified piece of the learner's message can become historical evidence.
// The note endpoint checks the English. The client has the complete timeline,
// including help shown privately, and is responsible for attribution and consent.
const SKILLS = ["agreement", "story", "reason"];
const DAY = 86_400_000;
const HISTORY_LIMIT = 20;
const HISTORY_DAYS = 30;

function day(time) {
  const date = new Date(time);
  return Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / DAY;
}

// Keep the date of the original message separate from the date of the note.
// Older notes predate the per-message clock. A missing timestamp on a *new*
// note is explicitly null and must not fall back to the date it was opened.
function sentTime(lesson) {
  const stamp = Object.hasOwn(lesson, "sentAt") ? lesson.sentAt : lesson.savedAt;
  return Number.isSafeInteger(stamp) && stamp > 0 && stamp <= lesson.savedAt ? stamp : null;
}

function byUtterance(items) {
  return items.filter(item => sentTime(item) !== null).sort((a, b) => sentTime(b) - sentTime(a));
}

function normal(text) {
  return text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

const short = (text, limit) => typeof text === "string" && text.length <= limit ? text.trim() : "";
const skillOf = skill => SKILLS.includes(skill) ? skill : null;
const identifier = id => typeof id === "string" && /^[a-zA-Z0-9_:.~-]{1,96}$/.test(id) ? id : null;

// Even with opt-in, omit the excerpt if a reply contains obvious contact or
// credential details. The preview and the stored version use the same fields.
const privateDetail = /@|https?:\/\/|(?:\d[\s().-]*){9}|\b(?:password|api[ _-]?key|access token)\b/i;

// The API checks grammar. For cross-day attribution, match the actual
// subject/verb pair it singled out, not a stray "s" word elsewhere in the text.
const pair = /\b(it|he|she|(?:my|our|the) (?:brother|sister|mum|mother|dad|father|friend|teacher)) (?:(?:often|usually|always|sometimes|really|never|also|still) )?([a-z]+)\b/g;
function subjectVerbs(text) {
  return [...text.toLowerCase().matchAll(pair)].filter(match =>
    !/\b(?:does|did|can|could|will|would|should|might|let|make|made|(?:suggest|insist|recommend)(?:s|ed)?(?: that)?) $/i.test(text.slice(0, match.index)));
}

function presentPairs(text) {
  return subjectVerbs(text).filter(([, , verb]) => verb.endsWith("s") && !["is", "was"].includes(verb));
}

function thirdPerson(verb) {
  if (verb === "have") return "has";
  if (/[^aeiou]y$/.test(verb)) return verb.slice(0, -1) + "ies";
  return verb + (/(?:s|x|z|ch|sh|^do|^go)$/.test(verb) ? "es" : "s");
}

function repairedVerb(quote, suggestion) {
  const original = subjectVerbs(quote);
  for (const [i, [, subject, verb]] of subjectVerbs(suggestion).entries()) {
    if (original[i]?.[1] === subject && thirdPerson(original[i][2]) === verb) return verb;
  }
  return null;
}

function wasPrompted(messages, helps, index, skill, quote) {
  const relevant = cue => !skillOf(cue) || cue === skill;
  const earlier = messages.slice(0, index);
  // A help panel opened AFTER the quoted turn must not change that turn's status.
  for (const hint of helps) {
    if (!relevant(hint.cue)) continue;
    const next = messages.findIndex(message => message.id === hint.before_id);
    if (next <= index) return true; // An unresolved hint cannot establish independence.
  }
  const pairs = skill === "agreement" ? presentPairs(quote) : [];
  return earlier.some(message => message.role === "assistant" && (
    (message.cue && message.cue !== "none" && relevant(message.cue))
    || normal(message.text).includes(normal(quote))
    || (pairs.length && subjectVerbs(message.text).some(([, subject, verb]) =>
      pairs.some(([, s, v]) => s === subject && v === verb)))
  ));
}

// Copy only fields the person can inspect on a note. Never persist controller
// state, a transcript, a help prompt, API responses wholesale, or older quotes.
export function lessonFields(item) {
  const id = identifier(item?.id);
  if (!id || !Number.isSafeInteger(item.savedAt) || item.savedAt < 0) return null;
  if ([item.summary, item.quote, item.suggestion, item.explanation].some(text => privateDetail.test(text))) {
    item = { savedAt: item.savedAt, summary: "Personal details left out of this saved note." };
  }
  const summary = short(item.summary, 500);
  const quote = short(item.quote, 280);
  if (!summary && !quote) return null;
  const turn_id = quote ? identifier(item.turn_id) : null;
  const source = ["typed", "speech", "edited"].includes(item.source) ? item.source : null;
  const kind = quote && ["fix", "wording"].includes(item.kind) ? item.kind : "observation";
  const suggestion = quote ? short(item.suggestion, 400) : "";
  const context = typeof item.context === "string" && /^[a-z][a-z0-9_-]{0,47}$/.test(item.context)
    ? item.context : "other";
  const sentAt = sentTime(item);
  const skill = quote && turn_id && source && sentAt !== null ? skillOf(item.skill) : null;
  const canCorrect = kind === "fix" && source === "typed" && repairedVerb(quote, suggestion);
  const difficulty = item.result === "needs_work" && kind !== "wording" &&
    (skill !== "agreement" || canCorrect);
  const evidence = ["supported", "used"].includes(item.result) && kind !== "fix"
    && (skill !== "agreement" || presentPairs(quote).length);
  const result = skill && (difficulty || evidence) ? item.result : "none";
  return {
    id, savedAt: item.savedAt, source, focus: skillOf(item.focus),
    ...(Object.hasOwn(item, "sentAt") ? { sentAt } : {}),
    summary, turn_id, quote, kind, suggestion,
    explanation: quote ? short(item.explanation, 400) : "",
    skill: result === "none" ? null : skill, result, context,
    ...(Object.hasOwn(item, "previousId") ? { previousId: identifier(item.previousId) } : {}),
  };
}

export function buildLesson({ session_id, messages, helps = [], focus, note, sentAt }, now = Date.now()) {
  const user = m => m.role === "user" && m.text?.trim() && !m.pending && m.confirmed !== false;
  if (!note || !messages.some(user)) return null;
  const index = messages.findIndex(m => m.id === note.turn_id);
  const turn = messages[index];
  const quote = short(note.quote, 280);
  if (note.quote && (!quote || !turn || !user(turn) || !turn.text.includes(quote)
    || messages.filter(m => m.id === note.turn_id).length !== 1)) return null;
  const fields = { ...note, id: session_id, savedAt: now, source: quote ? turn.source || "typed" : null, focus };
  // Never accept a date or a comparison link from a generated note.
  delete fields.sentAt;
  delete fields.previousId;
  if (sentAt !== undefined) {
    const message = quote ? turn : messages.filter(user).at(-1);
    fields.sentAt = sentAt?.[message.id] ?? null;
  }
  const lesson = lessonFields(fields);
  if (!lesson) return null;
  // A clipped "it help" might be part of the valid question "Does it help?".
  if (lesson.skill === "agreement" && lesson.result === "needs_work"
    && !repairedVerb(turn.text, turn.text.replace(quote, () => lesson.suggestion))) {
    lesson.skill = null;
    lesson.result = "none";
  }
  if (lesson.result === "used" && wasPrompted(messages, helps, index, lesson.skill, quote)) {
    lesson.result = "supported";
  }
  return lesson;
}

export function recentLessons(items, now = Date.now()) {
  const seen = new Set();
  const kept = items.map(lessonFields)
    .filter(item => item && now - item.savedAt < HISTORY_DAYS * DAY && item.savedAt <= now)
    .sort((a, b) => b.savedAt - a.savedAt)
    .filter(item => {
      if (seen.has(item.id)) return false;
      seen.add(item.id);
      return true;
    })
    .slice(0, HISTORY_LIMIT);
  for (const item of kept) {
    if (item.previousId && !kept.some(other => other.id === item.previousId)) item.previousId = null;
  }
  return kept;
}

function distinctContexts(a, b) {
  return a.context !== "other" && b.context !== "other" && a.context !== b.context
    && normal(a.quote) !== normal(b.quote) && day(sentTime(a)) !== day(sentTime(b));
}

// When a correction was for a specific verb, a different perfectly good
// expression ("Swimming clears my head") says nothing about that verb.
function usedCorrectedVerb(previous, lesson) {
  if (previous.skill !== "agreement") return true;
  const verbs = previous.kind === "fix" ? [repairedVerb(previous.quote, previous.suggestion)]
    : presentPairs(previous.quote).map(([, , verb]) => verb);
  return presentPairs(lesson.quote).some(([, , verb]) => verbs.includes(verb));
}

// A single unresolved observation earns one opportunity. Passing on a prompt
// never becomes a failure and must not lead to the same opener every day.
export function selectTarget(memory, now = Date.now()) {
  if (!memory?.enabled || memory.error) return null;
  const lessons = byUtterance(recentLessons(memory.lessons, now));
  const candidates = [];
  for (const skill of SKILLS) {
    const evidence = lessons.filter(item => item.skill === skill);
    const issues = evidence.filter(item => item.result === "needs_work" || item.result === "supported");
    if (!issues.length) continue;
    const lastAttempt = lessons.find(item => item.focus === skill);
    if (lastAttempt && day(sentTime(lastAttempt)) === day(now)) continue;
    const latest = issues[0];
    const repeated = issues.some(item => day(sentTime(item)) !== day(sentTime(latest))
      && normal(item.quote) !== normal(latest.quote));
    const uses = evidence.filter(item => item.result === "used" && sentTime(item) > sentTime(latest)
      && item.source === latest.source && usedCorrectedVerb(latest, item));
    if (lastAttempt && sentTime(lastAttempt) > sentTime(latest) && !uses.includes(lastAttempt)
      && (!repeated || now - sentTime(lastAttempt) < 7 * DAY)) continue;
    if (uses.length) {
      // One more answer on the same day must not erase an earlier valid pair.
      const twice = uses.some((item, index) => uses.slice(index + 1).some(other => distinctContexts(item, other)));
      if (now - sentTime(uses[0]) < (twice ? 14 : 3) * DAY) continue;
    }
    candidates.push({ skill, repeated, last: lastAttempt ? sentTime(lastAttempt) : 0, seen: sentTime(latest) });
  }
  candidates.sort((a, b) => b.repeated - a.repeated || a.last - b.last || b.seen - a.seen);
  return candidates[0]?.skill || null;
}

// Resolve the earlier observation when rendering, never embed it in the newer
// note. Forgetting a source or switching memory off removes the comparison too.
export function compareLesson(memory, lesson) {
  if (!memory?.enabled || memory.error || !lesson?.skill || lesson.result !== "used" || sentTime(lesson) === null) return null;
  const stored = memory.lessons.find(item => item.id === lesson.id);
  if (!stored && Object.hasOwn(lesson, "previousId")) return null;
  const previous = byUtterance(memory.lessons).find(item => item.id !== lesson.id && sentTime(item) < sentTime(lesson)
    && Math.abs(lesson.savedAt - item.savedAt) < HISTORY_DAYS * DAY
    && item.skill === lesson.skill && item.source === lesson.source);
  if (!previous || !["needs_work", "supported"].includes(previous.result)
    || !distinctContexts(previous, lesson) || !usedCorrectedVerb(previous, lesson)) return null;
  if (stored && Object.hasOwn(stored, "previousId") && stored.previousId !== previous.id) return null;
  const message = {
    agreement: "This time, you matched the verb to the subject without a prompt.",
    story: "This time, you told me how the story ended before I asked.",
    reason: "This time, you explained your view before I asked why.",
  }[lesson.skill];
  return { previous, message };
}
