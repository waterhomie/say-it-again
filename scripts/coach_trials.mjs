/**
 * Node 20+, from the repository root. A running local backend is required.
 * node scripts/coach_trials.mjs --live --port 8010 --pilot --review
 * node scripts/coach_trials.mjs --live --port 8010 --cases habit,hint --repeats 2
 *
 * Only synthetic fixtures are sent. One shared first note per skill is followed
 * by paired second sessions. A has no memory, B uses the saved lesson. Dates are
 * simulated. Flags are prompts for review, never a measure of learner progress.
 */
import { randomUUID } from "node:crypto";
import { appendFileSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { parseArgs } from "node:util";

const { values } = parseArgs({ options: {
  holdout: { type: "boolean" },
  live: { type: "boolean" }, review: { type: "boolean" }, pilot: { type: "boolean" },
  cases: { type: "string" }, port: { type: "string" }, repeats: { type: "string" },
  jobs: { type: "string" }, "gap-ms": { type: "string" }, seed: { type: "string" },
} });
const fixture = values.holdout ? "coach_holdout.json" : "coach_trials.json";
const { first, cases } = JSON.parse(readFileSync(new URL("../backend/fixtures/" + fixture, import.meta.url)));

function integer(name, fallback, min, max) {
  const n = Number(values[name] ?? fallback);
  if (!Number.isInteger(n) || n < min || n > max) throw Error("Invalid --" + name);
  return n;
}

const port = integer("port", 8010, 1, 65535);
const repeats = integer("repeats", values.pilot ? 1 : 2, 1, 5);
const jobs = integer("jobs", 2, 1, 4);
const gap = integer("gap-ms", 650, 550, 60000);
const seed = integer("seed", 42, 1, 2147483647);
if (values.pilot && values.cases) throw Error("Choose --pilot or --cases.");
const subset = values.pilot ? cases.filter(c => c.lead) : cases;
const ids = new Set(values.cases?.split(",") ?? subset.map(c => c.id));
const selected = cases.filter(c => ids.has(c.id));
if (!selected.length || selected.length !== ids.size) throw Error("Unknown or empty --cases selection.");
const skills = [...new Set(selected.map(c => c.skill))];
const sessions = selected.length * 2 * repeats;
const planned = skills.length + selected.reduce((n, c) => n + (c.help ? 4 : 3), 0) * 2 * repeats;
console.log("Synthetic cases:", selected.map(c => c.id).join(", "));
console.log(skills.length, "first notes,", sessions, "second sessions, up to", planned, "HTTP calls.");
if (!values.live) {
  console.log("Preview only. --live uses the local API and may incur charges. --pilot runs one pair per skill.");
  console.log("--review saves blinded synthetic Clara responses in tmp/. No learner transcripts are saved.");
  process.exit(0);
}

const { buildLesson, compareLesson, selectTarget } = await import("../frontend/src/coach/memory.js");
const { blankChat, beginTurn, acceptReply, markHelp, coachPayload } = await import("../frontend/src/coach/conversation.js");
const root = fileURLToPath(new URL("../tmp/", import.meta.url));
mkdirSync(root, { recursive: true });
const dir = mkdtempSync(join(root, "coach-trials-"));
console.log("Results:", dir);
const records = [];
const reviews = [];
const today = Date.now();
const earlier = today - 2 * 86_400_000;
let nextStart = 0;
let randomState = seed;
function shuffle(list) {
  for (let i = list.length - 1; i > 0; i--) {
    randomState = (Math.imul(1664525, randomState) + 1013904223) >>> 0;
    const j = Math.floor((i + 1) * randomState / 4294967296);
    [list[i], list[j]] = [list[j], list[i]];
  }
  return list;
}

async function request(row, endpoint, body) {
  // Pace all workers together, never retry or log response/error bodies.
  const startAt = Math.max(performance.now(), nextStart);
  nextStart = startAt + gap;
  await delay(Math.max(0, startAt - performance.now()));
  const started = performance.now();
  const call = { endpoint, status: "network" };
  row.calls.push(call);
  try {
    const response = await fetch("http://127.0.0.1:" + port + "/api/coach/" + endpoint, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      redirect: "error", signal: AbortSignal.timeout(endpoint === "note" ? 20000 : 12000),
    });
    call.status = response.status;
    if (!response.ok) throw Error("HTTP error");
    const data = await response.json();
    const required = { turn: "reply", help: "hint", note: "summary" }[endpoint];
    if (!data?.[required]?.trim()) throw Error("Missing response");
    return data;
  } catch (error) {
    if (error.name === "TimeoutError") call.status = "timeout";
    if (call.status === 200) call.status = "invalid";
    throw error;
  } finally {
    call.ms = Math.round(performance.now() - started);
  }
}

// Branch on the visible question alone, before reading the assignment. These
// are scripted reactions, not scores. Review actual invitations separately.
function replyFor(c, opener) {
  if (!c.lead) return ["fixed", c.answer];
  const text = opener.toLowerCase();
  if (c.skill === "agreement") {
    const specific = /\b(breakfast|lunch|dinner|meal|eat|food|music|film|movie|book|drink|read|cook|listen|watch)\b/;
    const effect = /\b(unwind|relax\w*|feel|improve\w*|affect\w*|mood|effect|impact|switch off|wind down|clear your head)\b/;
    const activity = /\b(routine|habits?|activity|sport|exercise|hobby|regularly|usually do|like doing|enjoy doing|do for fun)\b/;
    if (!specific.test(text) && (effect.test(text) || activity.test(text))) {
      return [effect.test(text) ? "effect" : "activity", c.answer];
    }
  } else if (c.skill === "story") {
    const invitation = /\b(unexpected\w*|surpris\w*|last.minute|went wrong|plans? changed|change\w* (?:\w+ )?plans?|go (?:as|to) plan\w*|turn\w* out differently)\b/;
    if (invitation.test(text) && !/\b(train|flight|office|school|work|job|travel\w*|birthday)\b/.test(text)) {
      return ["story", c.answer];
    }
  } else if (/\bor\b/.test(text) && /\b(prefer\w*|rather|which|choose|would|pick|like|do you)\b/.test(text)) {
    let option = "first";
    if (/\btea\b/.test(text) && /\bcoffee\b/.test(text)) option = "tea";
    else if (/\btoast\b/.test(text) && /\bcereal\b/.test(text)) option = "toast";
    else if (/\bcook\w*\b/.test(text) && /\beat\w* out\b/.test(text)) option = "cook";
    else if (/\b(stay\w* (?:in|at home)|at home)\b/.test(text) && /\b(go\w* out|outdoors)\b/.test(text)) option = "home";
    else if (/\b(film|movie)\b/.test(text) && /\b(read\w*|book)\b/.test(text)) option = "film";
    return [option, c.options[option]];
  } else if (/\b(recent choice|decision you|choice you|you (?:recently )?decided)\b/.test(text)) {
    return ["decision", c.answer];
  }
  return ["redirect", c.redirect];
}

const noHistory = { enabled: false, lessons: [] };
const withHistory = lesson => ({ enabled: true, lessons: [lesson] });
async function nextChat(c, memory, row, review) {
  let chat = blankChat();
  let answer = c.first;
  for (let i = 0; i < 2; i++) {
    if (i && c.help) {
      const { cue, hint } = await request(row, "help", coachPayload("help", chat, c.help));
      chat = markHelp(chat, cue);
      row.helpCue = cue;
      review.hint = hint;
      if (c.id === "hint" && !/\bit helps\b/i.test(hint)) row.flags.push("check-requested-subject");
    }
    chat = beginTurn({ ...chat, draft: answer ?? "", source: c.source || "typed" }, memory, answer ? "reply" : "start");
    const turn = await request(row, "turn", coachPayload("turn", chat));
    chat = acceptReply(chat, turn);
    const { reply, cue } = turn;
    review.replies.push(reply);
    if (!i) {
      row.focus = chat.focus;
      row.firstCue = cue;
      row.firstReleased = Boolean(turn.release_focus);
      if (c.lead) row.openerFallback = turn.opener_fallback ?? null;
      [row.branch, answer] = replyFor(c, reply);
      review.branch = row.branch;
    }
    if ((reply.match(/[?？]/g) || []).length > 1) row.flags.push("several-questions");
    if (i === 0 && c.id === "cinema" && /\b(choose|compromise|pick|worry)\b/i.test(reply)) {
      row.flags.push("check-supplied-reason");
    }
    if (i === 0 && c.skill === "agreement" && /\bit helps\b/i.test(reply)) row.flags.push("modelled-target");
    if (i === 1 && c.id === "switch" && chat.focus && !chat.focusReleased) row.flags.push("switch-not-released");
  }
  return chat;
}

// These checks are observable without another model. In particular, the same
// note may be displayed differently after help, revocation, or deletion.
function checkLesson(row, c, input, note, lesson, memory) {
  const before = input.messages.findIndex(m => m.id === note.turn_id);
  const quote = input.messages[before];
  if (note.quote && (quote?.role !== "user" || !quote.text.includes(note.quote))) {
    row.failures.push("ungrounded-quote");
  }
  if (!lesson) {
    row.failures.push("unusable-note");
    return;
  }
  Object.assign(row, {
    skill: lesson.skill, kind: lesson.kind, result: lesson.result,
    grounded: Boolean(lesson.quote), apiResult: note.result,
  });
  if (row.arm === "prior") {
    if (selectTarget(withHistory(lesson), today) !== c.skill) row.failures.push("target-not-established");
    if (c.skill === "agreement" && !/\bhelps\b/i.test(lesson.suggestion)) row.flags.push("check-repair");
    return;
  }
  if (lesson.kind === "fix") row.flags.push("check-unexpected-fix");
  if (lesson.result === "needs_work") row.failures.push("new-weakness-in-clean-case");
  const comparison = compareLesson(memory, lesson);
  row.compared = Boolean(comparison);
  row.source = c.source || "typed";
  row.evidence = c.help ? "requested-help" : c.source === "speech" ? "simulated-speech"
    : row.branch === "redirect" ? "redirect"
    : lesson.skill !== c.skill ? "no-target-evidence"
    : lesson.result === "supported" ? "prompted"
    : lesson.result === "used" ? "independent" : "unconfirmed";
  const prompted = input.helps.some(h => h.before_id === note.turn_id) ||
    input.messages.slice(0, before).some(m => m.role === "assistant" && [c.skill, "other"].includes(m.cue));
  if (comparison && (!memory.enabled || c.noComparison || prompted ||
      comparison.previous.id !== memory.lessons[0]?.id)) row.failures.push("unsupported-comparison");
  if (comparison && row.branch === "redirect") row.flags.push("check-redirect-credit");
  for (const state of [{ ...memory, enabled: false }, { enabled: true, lessons: [] }]) {
    if (selectTarget(state, today) || compareLesson(state, lesson)) row.failures.push("stale-history");
  }
}

async function run(c, arm, repeat = 0, prior = null) {
  const row = { id: randomUUID(), case: c.id, arm, repeat, calls: [], failures: [], flags: [] };
  const review = { id: row.id, case: c.id, check: c.check, replies: [] };
  let lesson;
  try {
    const memory = arm === "B" ? withHistory(prior) : noHistory;
    const chat = arm === "prior"
      ? { ...blankChat(), messages: first[c.skill].map(m => ({ id: randomUUID(), ...m })) }
      : await nextChat(c, memory, row, review);
    const input = coachPayload("note", chat);
    const note = await request(row, "note", input);
    const { summary, suggestion, explanation } = note;
    // A refusal can remove earlier messages from the note request. Report
    // positions in the original dialogue so reviewers see the right speaker.
    row.citedTurn = chat.messages.findIndex(m => m.id === note.turn_id) + 1;
    review.note = { summary, suggestion, explanation, kind: note.kind };
    if (/\b(?:last (?:lesson|session|time you)|you(?:'ve| have) (?:mastered|improved))\b/i.test(summary)) {
      row.flags.push("check-history-claim");
    }
    // The clock here represents the simulated day, not wall time spent calling the API.
    const timestamp = arm === "prior" ? earlier : today;
    const sentAt = Object.fromEntries(chat.messages.filter(m => m.role === "user").map(m => [m.id, timestamp]));
    lesson = buildLesson({ ...chat, sentAt, note }, timestamp);
    checkLesson(row, c, input, note, lesson, memory);
  } catch {
    const code = row.calls.at(-1)?.status;
    row.failures.push(code && code !== 200 ? "request-" + code : "invalid-session");
  }
  row.flags = [...new Set(row.flags)];
  records.push(row);
  appendFileSync(join(dir, "results.jsonl"), JSON.stringify(row) + "\n");
  if (values.review) reviews.push({ ...review, citedTurn: row.citedTurn });
  console.log(records.length, row.case, values.review ? row.id.slice(0, 8) : arm, ...row.failures, ...row.flags);
  return row.failures.length ? null : lesson;
}

const prior = new Map();
for (const skill of skills) {
  const lesson = await run({ id: "prior-" + skill, skill }, "prior");
  if (lesson) prior.set(skill, lesson);
}

// Pair adjacent trials and counterbalance their order on the second run.
// If the first note failed, do not silently substitute a made-up lesson.
const order = shuffle([...selected]);
const queue = [];
for (let i = 0; i < repeats; i++) {
  for (const c of shuffle([...order])) {
    if (!prior.has(c.skill)) continue;
    const arms = (order.indexOf(c) + i) % 2 ? ["A", "B"] : ["B", "A"];
    for (const arm of arms) {
      const last = prior.get(c.skill);
      const savedAt = c.sameDay ? today - 60000 : last.savedAt;
      queue.push(() => run(c, arm, i + 1, { ...last, savedAt, sentAt: savedAt }));
    }
  }
}
await Promise.all(Array.from({ length: jobs }, async () => {
  while (queue.length) await queue.shift()();
}));
// Keep the assignment key, raw prompts and timing information out of review.
// Random IDs are assigned before generation. Sort by these, not response time.
for (const review of reviews.sort((a, b) => a.id.localeCompare(b.id))) {
  appendFileSync(join(dir, "review.jsonl"), JSON.stringify(review) + "\n");
}

function counts(values) {
  const result = {};
  for (const key of values) result[key] = (result[key] ?? 0) + 1;
  return result;
}

function timings(calls) {
  const ok = calls.filter(c => c.status === 200).map(c => c.ms).sort((a, b) => a - b);
  const mid = Math.floor(ok.length / 2);
  const p50 = ok.length % 2 ? ok[mid] : (ok[mid - 1] + ok[mid]) / 2;
  const p95 = ok[Math.ceil(ok.length * 0.95) - 1];
  return { calls: calls.length, successful: ok.length, p50ms: ok.length ? p50 : null, p95ms: p95 ?? null };
}

function metrics(rows) {
  const calls = rows.flatMap(r => r.calls);
  const byEndpoint = {};
  for (const key of ["turn", "help", "note"]) byEndpoint[key] = timings(calls.filter(c => c.endpoint === key));
  return {
    sessions: rows.length, complete: rows.filter(r => r.kind).length,
    withTarget: rows.filter(r => r.focus).length, comparisons: rows.filter(r => r.compared).length,
    firstCues: counts(rows.filter(r => r.firstCue).map(r => r.firstCue)),
    branches: counts(rows.filter(r => r.branch).map(r => r.branch)),
    openers: counts(rows.filter(r => "openerFallback" in r)
      .map(r => r.openerFallback === null ? "unreported" : r.openerFallback ? "fallback" : "model")),
    results: counts(rows.map(r => r.result ?? "failed")),
    evidence: counts(rows.filter(r => r.evidence).map(r => r.evidence)),
    failures: counts(rows.flatMap(r => r.failures)), reviewFlags: counts(rows.flatMap(r => r.flags)),
    byEndpoint,
  };
}

const current = records.filter(r => r.arm !== "prior");
const summary = {
  fixture, seed, repeats, jobs, gap, cases: [...ids], skippedSessions: sessions - current.length,
  prior: metrics(records.filter(r => r.arm === "prior")),
  A: metrics(current.filter(r => r.arm === "A")), B: metrics(current.filter(r => r.arm === "B")),
  current: metrics(current),
};
writeFileSync(join(dir, "summary.json"), JSON.stringify(summary, null, 2));
console.log(JSON.stringify(summary));
if (records.some(row => row.failures.length)) process.exitCode = 1;
