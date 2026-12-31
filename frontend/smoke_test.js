// V4 frontend smoke test: pure logic only (reducer, view helpers, API error
// mapping). Run with `pnpm test:smoke`. No browser and no network needed.
import assert from "node:assert/strict";
import "./speech_playback_test.js";
import "./audio_silence_test.js";
import "./recap_request_test.js";
import "./coach_memory_test.js";
import "./coach_conversation_test.js";
import { readFileSync } from "node:fs";

import { buildReport, fetchRuntimeDiagnostics, healthCheck, ANSWER_TIMEOUT_MS, REPORT_TIMEOUT_MS, sendAnswer, sendTelemetryEvent, synthesizeSpeech, TTS_TIMEOUT_MS } from "./src/api.js";
import { browserSpeechTranscriptionIsSupported } from "./src/browserSpeechTranscriber.js";
import { createAnswerRecorder } from "./src/recorder.js";
import { PRACTICE_TYPES, STORAGE_KEY } from "./src/config/appConfig.js";
import { sceneFor } from "./src/assets/scenes.js";
import {
  answerFailed,
  answerSending,
  answerSucceeded,
  cueCardShown,
  goHome,
  nextQuestion,
  patch,
  restored,
  retakeDone,
  retakeComparison,
  retakeStarted,
  reportFailed,
  reportRequested,
  sessionStarted,
  sessionStarting,
} from "./src/state/actions.js";
import { appReducer } from "./src/state/appReducer.js";
import { initialState, SCREENS } from "./src/state/initialState.js";
import { ERROR_KINDS, answerRetryKind, friendlyError, INVALID_ANSWER_MESSAGE, transcriptionRecovery, VOICE_UNAVAILABLE_MESSAGE } from "./src/utils/errors.js";
import { endSessionPlan } from "./src/utils/endSession.js";
import { previewLevels } from "./src/utils/audioSilence.js";
import { shouldReview, reviewForWorkspace, compareRetake, phraseRange, hasMarks, topFix, transcriptSegments, verdictChips, retakePayload } from "./src/utils/feedbackView.js";
import { parseReport } from "./src/utils/reportView.js";
import { attemptsFor, retakeProgress } from "./src/utils/retakeProgress.js";
import { answerFacts, answerVersions, reviewNotice } from "./src/utils/feedbackView.js";
import { buildPracticeRecordText } from "./src/utils/downloads.js";
import { buildSessionSnapshot, readSessionRecord, snapshotForStorage, writeSessionRecord } from "./src/utils/sessionStorage.js";
import { analyzeUserAgent, buildDiagnosticCopyText } from "./src/utils/runtimeDiagnostics.js";
import { reviewDragOffset, reviewSwipeStep, reviewWheelStep } from "./src/hooks/useReviewSwipe.js";
import { daylight, displayQuestion, greeting, greetingIcon, parseCueCard, reviewHistoryFor, progressFor, progressReviewDisabled, questionsFor, reviewableTurnsForProgress, speakableText, stripMarkdown } from "./src/utils/sessionView.js";

function setNavigator(value) {
  Object.defineProperty(globalThis, "navigator", { value, configurable: true });
}

function installWindow() {
  globalThis.window = { clearTimeout, setTimeout, innerHeight: 667, innerWidth: 375, SpeechRecognition: function SpeechRecognition() {} };
}

function session(overrides = {}) {
  return {
    session_id: "s-1",
    phase: "part1",
    practice_mode: true,
    practice_type: "part1",
    test_active: true,
    current_question: "Do you like music?",
    part1_queue: ["Do you like music?", "When do you listen?", "Who taught you?", "Do you sing?"],
    part1_index: 1,
    messages: [{ role: "assistant", content: "Do you like music?", phase: "part1" }],
    candidate_answers: [],
    answer_stats: [],
    ...overrides,
  };
}

const PRACTICE_FEEDBACK = {
  mode: "practice",
  coaching: true,
  available: true,
  kind: "relevant",
  correction: { sentence: 'Say "I really like" instead of "I very like".', quote: "I very like", replacement: "I really like", quote_in_answer: true },
  tip: null,
  natural_version: null,
  edits: [],
  hesitations: [{ kind: "filler", text: "um", word_index: 0 }],
  hesitation_count: 1,
  word_count: 6,
  duration: 4,
  words_per_minute: 90,
  pace: "good",
};

function assertProductMetadata() {
  const indexHtml = readFileSync("./index.html", "utf8");
  const manifest = JSON.parse(readFileSync("./public/manifest.webmanifest", "utf8"));
  assert.match(indexHtml, /<title>Say It Again · IELTS Speaking Practice<\/title>/);
  assert.equal(manifest.name, "Say It Again");
  assert.equal(manifest.short_name, manifest.name);
  assert.ok(indexHtml.includes(`name="theme-color" content="${manifest.theme_color}"`));
  assert.equal(manifest.background_color, manifest.theme_color);
  assert.match(indexHtml, /rel="icon"[^>]+href="\/say-it-again\.svg"/);
  // The favicon adapts to dark tabs but must use the same silhouettes as the wordmark.
  const paths = file => readFileSync(file, "utf8").match(/<path [^>]+>/g);
  const mark = paths("./src/assets/logo.svg");
  assert.ok(mark?.length);
  assert.deepEqual(paths("./public/say-it-again.svg"), mark);
  const checkIcon = (path, size) => {
    const png = readFileSync("./public" + path);
    assert.equal(png.toString("hex", 0, 8), "89504e470d0a1a0a", path);
    assert.equal(png.readUInt32BE(16), size, path);
    assert.equal(png.readUInt32BE(20), size, path);
  };
  for (const [rel, size] of [["icon", 32], ["apple-touch-icon", 180]]) {
    const link = indexHtml.match(new RegExp(`rel="${rel}"[^>]+sizes="${size}x${size}"[^>]+href="([^"]+)"`));
    assert.ok(link, `Missing ${rel} PNG`);
    checkIcon(link[1], size);
  }
  for (const [purpose, size] of [["any", 192], ["any", 512], ["maskable", 512]]) {
    const icon = manifest.icons.find(item => item.purpose === purpose && item.sizes === `${size}x${size}`);
    assert.ok(icon, `Missing ${purpose} icon at ${size}px`);
    checkIcon(icon.src, size);
  }
  assert.equal(STORAGE_KEY, "examiner-victoria-v4-state");
  // The one-click launcher looks for this literal in the production bundle.
  const modes = readFileSync("./src/components/SessionModeTabs.jsx", "utf8");
  assert.match(modes, /["']mode-coach["']/);
  // The V4 UI is English only; no Chinese UI copy except WeChat menu names.
  const app = readFileSync("./src/App.jsx", "utf8");
  assert.doesNotMatch(app, /[一-鿿]/);
  const tokens = readFileSync("./src/styles/tokens.css", "utf8");
  for (const color of ["#0E1424", "#F7F5F0", "#E8663A", "#D63F27", "#B42328", "#0A7552", "#8A5600", "#4B4BD8"]) {
    assert.ok(tokens.includes(color), `token ${color} must stay in the palette`);
  }
}

function assertSessionScenes() {
  const seen = new Set();
  for (const { value: practiceType } of PRACTICE_TYPES) {
    const practice = sceneFor({ practiceType, trainingMode: "practice" });
    const mock = sceneFor({ practiceType, trainingMode: "mock" });
    assert.equal(sceneFor({ practiceType }), practice);
    assert.ok(!readFileSync(new URL(practice)).equals(readFileSync(new URL(mock))),
      `Mock must have its own illustration for ${practiceType}`);
    seen.add(practice);
    seen.add(mock);
  }
  assert.equal(seen.size, PRACTICE_TYPES.length * 2);
}

function assertSessionView() {
  const localHour = (hour) => new Date(2026, 11, 30, hour);
  assert.deepEqual([4, 5, 14, 15, 18, 19].map(hour => daylight(localHour(hour))),
    ["night", "morning", "morning", "sunset", "sunset", "night"]);
  assert.equal(greetingIcon(localHour(22)), "moon");
  assert.equal(greeting(localHour(11)), "Good morning");
  assert.equal(greeting(localHour(17)), "Good afternoon");
  assert.equal(stripMarkdown("**Part 1 - Introduction and Interview**\n\nGood afternoon."), "Good afternoon.");
  assert.equal(speakableText("Thank you. That is the end of Part 1 practice. Tap **Score** to view your report."), "Thank you. That is the end of Part 1 practice.");
  const card = parseCueCard("Describe a building.\n\nYou should say:\n- what it is\n- where it is");
  assert.equal(card.title, "Describe a building.");
  assert.deepEqual(card.bullets, ["what it is", "where it is"]);
  assert.deepEqual(progressFor(session()), { label: "Part 1", total: 4, current: 1 });
  assert.equal(progressFor(session({ phase: "part3", part3_target_count: 4, part3_index: 2 })).current, 3);
  const mock = session({ practice_mode: false, part1_index: 0, part1_queue: [], part1_secondary_questions: ["a", "b", "c"] });
  assert.equal(progressFor({ ...mock, phase: "identity" }).total, 0);
  assert.deepEqual(progressFor(mock), { label: "Part 1", total: 6, current: 1 });
  const queued = { ...mock, part1_queue: ["personal1", "personal2", ...mock.part1_secondary_questions] };
  for (const index of [1, 2, 3, 4, 5]) {
    const progress = progressFor({ ...queued, part1_index: index });
    assert.equal(progress.current, index + 1);
    assert.equal(progress.total, endSessionPlan("mock", queued).totalQuestions);
  }
  const longTurn = session({ phase: "part2_long", current_question: "**Part 2 - Long Turn**\n\nDescribe a building.", cue_card: { prompt: "Describe a building.\n\nYou should say:\n- what it is" } });
  assert.equal(displayQuestion(longTurn), "Describe a building.");
  assert.match(displayQuestion({ ...longTurn, current_question: "Please continue - you still have time." }), /^Please continue/);
}

function assertProgressReview() {
  assert.equal(reviewSwipeStep(90, 5, 300), 1);
  assert.equal(reviewSwipeStep(-90, 5, 300), -1);
  assert.equal(reviewSwipeStep(75, 120, 300), 0);
  assert.equal(reviewSwipeStep(25, 5, 300), 0);
  assert.equal(reviewSwipeStep(90, 5, 1200), 0);
  assert.equal(reviewSwipeStep(-90, 5, 300, true), 1, "desktop left goes back");
  assert.equal(reviewSwipeStep(90, 5, 300, true), -1, "desktop right returns");
  assert.ok(reviewDragOffset(45, 4, false, 0, 2) > 0, "mobile follows the finger before the threshold");
  assert.ok(reviewDragOffset(-45, 4, true, 0, 2) < 0, "desktop history moves left");
  assert.equal(reviewDragOffset(45, 4, true, 0, 2), 0, "cannot go beyond the live question");
  assert.equal(reviewDragOffset(45, 4, false, 2, 2), 0, "cannot go beyond the first answer");
  assert.equal(reviewDragOffset(-45, 60, true, 0, 2), 0, "vertical scroll has no preview");
  assert.equal(reviewDragOffset(900, 0, true, 2, 2), 26, "limit drag travel");
  const gesture = {};
  const wheel = (timeStamp, deltaX, deltaY = 0, ctrlKey = false) =>
    reviewWheelStep(gesture, { timeStamp, deltaX, deltaY, ctrlKey });
  assert.equal(wheel(0, 100, 150), null);
  assert.equal(wheel(5, 100, 0, true), null);
  assert.equal(wheel(20, 32), 0);
  assert.equal(wheel(50, 30), 1);
  assert.equal(wheel(80, 100), 0, "momentum must not skip a second question");
  assert.equal(wheel(130, -100), -1, "changing direction starts a new gesture");
  assert.equal(wheel(400, -100), -1);
  const savedTurn = { id: "q1", phase: "part1", answer: "I like music.", feedback: { coaching: true } };
  const currentSession = session({ part1_index: 2 });
  assert.deepEqual(reviewableTurnsForProgress({ session: currentSession, turns: [savedTurn], trainingMode: "practice" })[1], [savedTurn]);
  const longTurns = ["main", "continuation"].map((id) => ({ ...savedTurn, id, phase: "part2_long" }));
  const submitted = [savedTurn, ...longTurns, { phase: "part2_followup" }, { phase: "part3" }];
  const grouped = questionsFor([{ phase: "identity" }, ...submitted]);
  assert.deepEqual(grouped.map(({ part, index }) => [part, index]),
    [["Part 1", 1], ["Part 2", 1], ["Part 2", 2], ["Part 3", 1]]);
  assert.deepEqual(grouped[1].turns, longTurns);
  const part2 = session({ practice_type: "part2", practice_mode: false, candidate_answers: longTurns });
  assert.deepEqual(endSessionPlan("mock", part2), { answerCount: 1, totalQuestions: 2, action: "home" });
  assert.equal(endSessionPlan("practice", { ...part2, practice_mode: true }).answerCount, 2);
  const followup = { session: session({ phase: "part2_followup" }), turns: [savedTurn, ...longTurns], trainingMode: "practice" };
  assert.deepEqual(reviewableTurnsForProgress(followup)[1], longTurns);
  const history = state => reviewHistoryFor(state, reviewableTurnsForProgress(state));
  const previous = state => history(state).at(-1) ?? null;
  const q2 = { ...followup, session: currentSession, turns: [savedTurn] };
  assert.deepEqual(previous(q2), { part: "Part 1", index: 1, turns: [savedTurn] });
  assert.equal(previous({ ...q2, trainingMode: "mock" }), null);
  assert.equal(previous({ ...q2, turns: [{ ...savedTurn, feedback: { coaching: false } }] }), null);
  const firstLong = { ...q2, session: session({ phase: "part2_long" }) };
  assert.deepEqual(previous(firstLong), previous(q2));
  assert.deepEqual(history({ ...firstLong, turns: [savedTurn, ...longTurns] }), history(q2));
  assert.equal(history(followup).length, 2);
  assert.deepEqual(previous(followup).turns, longTurns);
  const discussion = { ...q2, session: session({ phase: "part3", part3_index: 1, part3_history: [savedTurn] }),
    turns: [{ ...savedTurn, phase: "part3", answer: "Sorry?" }, { ...savedTurn, phase: "part3" }] };
  assert.equal(previous(discussion).turns[0].answer, savedTurn.answer);
  assert.deepEqual(reviewableTurnsForProgress({ session: currentSession, turns: [savedTurn], trainingMode: "mock" }), {});
  assert.equal(progressReviewDisabled({ recording: true, transcribing: false, busy: "", retake: null }), true);
}

function assertFeedbackView() {
  const answer = "Um I very like pop music.";
  const segments = transcriptSegments(answer, PRACTICE_FEEDBACK);
  assert.ok(segments.some((s) => s.type === "del" && s.text === "I very like"));
  assert.ok(segments.some((s) => s.type === "ins" && s.text === "I really like"));
  assert.ok(segments.some((s) => s.type === "filler"));
  assert.equal(hasMarks({ hesitations: [{ word_index: 0, text: "um" }] }), true);
  assert.ok(!transcriptSegments("Um I go.", { hesitations: [] }).some(s => s.type === "filler"));
  assert.ok(!transcriptSegments("Yes", { edits: [{ op: "equal", text: "Yes" }, { op: "insert", text: "." }] })
    .some(s => s.category));
  const marked = transcriptSegments("Um he go go alone", {
    hesitations: [{ word_index: 0, text: "um" }, { word_index: 3, text: "go" }],
    edits: [
      { op: "delete", text: "Um", category: "suggestion" },
      { op: "equal", text: "he" },
      { op: "replace", text: "go", replacement: "goes", category: "correction" },
      { op: "delete", text: "go", category: "suggestion" },
      { op: "replace", text: "alone", replacement: "by himself", category: "suggestion" },
    ],
  });
  assert.deepEqual(marked.filter(s => s.type === "filler").map(s => s.text), ["Um", "go"]);
  assert.deepEqual(marked.filter(s => s.type === "del").map(s => s.category), ["correction", "suggestion"]);
  assert.equal(hasMarks(PRACTICE_FEEDBACK), true);
  const fix = topFix(PRACTICE_FEEDBACK);
  assert.equal(fix.label, "Top fix");
  assert.equal(fix.to, "I really like");
  const explained = topFix({ coaching: true, correction: {
    quote: "Trailers has", replacement: "Trailers have",
    sentence: 'Change “Trailers has” to “Trailers have” because “trailers” is plural.',
  } });
  assert.equal(explained.reason, '“trailers” is plural.');
  assert.equal(explained.listen, "Trailers have");
  const tipOnly = topFix({ ...PRACTICE_FEEDBACK, correction: null, tip: "Give one reason." });
  assert.equal(tipOnly.label, "Next step");
  assert.equal(topFix({ ...PRACTICE_FEEDBACK, coaching: false }), null, "mock answers never show a fix");
  const notice = (status, overrides = {}) => reviewNotice({
    available: true, coaching: true, natural_status: status, ...overrides,
  });
  assert.match(notice("already_natural"), /already sounds natural/);
  assert.match(notice("not_provided"), /didn’t provide/);
  assert.match(notice("withheld", { correction: PRACTICE_FEEDBACK.correction }), /keep your meaning/);
  assert.match(notice("unavailable", { available: false }), /isn’t available/);
  assert.match(notice(undefined), /No specific correction/, "legacy answers get no unearned praise");
  assert.equal(notice("shown", { natural_version: "I live nearby." }), null);
  assert.match(notice("disabled"), /No specific correction/);
  for (const content of [
    { correction: PRACTICE_FEEDBACK.correction }, { tip: "Give one reason." },
    { content_tip: "Explain why." }, { edits: [{ op: "insert", text: "a", category: "correction" }] },
    { hesitations: [{ word_index: 0, text: "um" }] },
  ]) {
    assert.equal(notice("disabled", content), null);
    assert.equal(notice(undefined, content), null);
  }
  assert.equal(notice("not_provided", { coaching: false }), null);
  const fixesOnly = {
    available: true, coaching: true, natural_status: "not_provided", natural_version: null,
    correction: { quote: "sister ride", replacement: "sister rides", quote_in_answer: true },
    edits: [
      { op: "equal", text: "My sister" },
      { op: "replace", text: "ride", replacement: "rides", category: "correction" },
      { op: "equal", text: "to work. Her brother" },
      { op: "replace", text: "live", replacement: "lives", category: "correction" },
      { op: "equal", text: "nearby." },
    ],
  };
  assert.match(reviewNotice(fixesOnly), /didn’t provide/);
  const corrected = "My sister rides to work. Her brother lives nearby.";
  const natural = "My sister rides to work and her brother lives close by.";
  const withFixes = { ...fixesOnly, corrected_version: corrected };
  assert.deepEqual(answerVersions(withFixes), { Corrected: corrected });
  assert.equal(reviewNotice(withFixes), null);
  assert.match(reviewNotice({ ...withFixes, natural_status: "withheld" }), /keep your meaning/);
  assert.deepEqual(answerVersions({ ...withFixes, natural_version: corrected }), { Corrected: corrected });
  assert.deepEqual(answerVersions({ ...withFixes, natural_version: corrected.slice(0, -1), correction_only: true }),
    { Corrected: corrected });
  assert.deepEqual(answerVersions({ ...withFixes, natural_version: natural }), { Corrected: corrected, Natural: natural });
  assert.deepEqual(answerVersions({ natural_version: natural }), { Natural: natural }, "saved reviews before split");
  assert.deepEqual(answerVersions({ ...withFixes, coaching: false, natural_version: natural }), {});
  assert.deepEqual(answerVersions({ ...withFixes, available: false }), {});
  assert.equal(hasMarks(fixesOnly), true);
  assert.equal(topFix(fixesOnly).to, "sister rides");
  const fixes = transcriptSegments("My sister ride to work. Her brother live nearby.", fixesOnly);
  assert.deepEqual(fixes.filter(s => s.type === "ins" && s.category === "correction").map(s => s.text),
    ["rides", "lives"]);
  const chips = verdictChips(PRACTICE_FEEDBACK).map((chip) => chip.text);
  assert.ok(chips.includes("On topic"));
  for (const [coverage, label] of Object.entries({ direct: "Direct answer", partial: "Partially answered",
    off_topic: "Off topic", insufficient: "Too short to judge" })) {
    const labels = verdictChips({ ...PRACTICE_FEEDBACK, coverage }).map(chip => chip.text);
    assert.equal(labels[0], label);
    assert.ok(!labels.includes("On topic"));
    assert.deepEqual(verdictChips({ coaching: false, coverage }), []);
  }
  assert.ok(chips.some((text) => text.startsWith("Pace")));
  assert.ok(chips.includes("1 hesitation"));
  // Diff edits from the backend render in order.
  const diff = transcriptSegments("I go there yesterday.", { edits: [
    { op: "equal", text: "I" }, { op: "replace", text: "go", replacement: "went" }, { op: "equal", text: "there yesterday ." },
  ] });
  assert.deepEqual(diff.filter((s) => s.type !== "text").map((s) => `${s.type}:${s.text}`), ["del:go", "ins:went"]);
  const formatted = transcriptSegments("A noodle.", { edits: [
    { op: "insert", text: "It ’ s" }, { op: "equal", text: "a noodle" },
    { op: "insert", text: ", but I don ’ t like it ." },
  ] });
  assert.equal(formatted.map((segment) => segment.text).join(""), "It’s a noodle, but I don’t like it.");
  assert.deepEqual(formatted.filter((segment) => segment.type === "ins").map((segment) => segment.text),
    ["It’s", ", but I don’t like it."]);
  // Retake compares locally and never invents improvements.
  const turn = { answer, source: "audio", duration: 4, feedback: PRACTICE_FEEDBACK };
  assert.deepEqual(previewLevels([0, 0, 0.5, 1], 2), [3, 27]);
  assert.deepEqual(phraseRange("I don’t  mind.", "don't mind"), [2, 13]);
  assert.equal(phraseRange("likelihood", "like"), null);
  const rephrased = compareRetake(turn, { text: "Jazz is my favourite.", source: "text" });
  assert.equal(rephrased.headline, "You used different wording");
  assert.equal(rephrased.rows[0].improved, false);
  assert.equal(shouldReview("mock", turn), false);
  assert.equal(shouldReview("practice", turn), true);
  assert.equal(shouldReview("practice", { phase: "part3", feedback: { coaching: true, kind: "clarification" } }), false);
  const better = compareRetake(turn, { text: "I really like pop music.", source: "audio", duration: 3 });
  assert.equal(better.rows[0].improved, true);
  assert.match(better.headline, /used the suggested phrase/);
  assert.ok(better.rows.some((row) => row.key === "hesitations"));
  const repeated = compareRetake(turn, { text: answer + " " + answer, source: "text" });
  assert.deepEqual(repeated.rows.map((row) => row.key), ["fix", "length"]);
  assert.ok(repeated.rows.every((row) => !row.improved));
  assert.match(repeated.headline, /original phrase/);
  const checkPhrase = (quote, replacement, text) => compareRetake({
    ...turn, feedback: { coaching: true, correction: { quote, replacement } },
  }, { source: "text", text }).rows[0].improved;
  assert.equal(checkPhrase("are tend to", "tend to", "They are tend to buy it."), false);
  assert.equal(checkPhrase("I play", "I play chess", "I play chess."), true);
  assert.equal(checkPhrase("I play", "I play chess", "I play chess. I play."), false);
  assert.equal(checkPhrase("who teach me", "who taught me.", "My dad, who taught me to ride."), true);
  assert.equal(checkPhrase("teach me", "taught me.", "She taught mechanics."), false);
  assert.deepEqual(phraseRange("I don’t  agree.", "I don't agree."), [0, 14]);
}

function assertReportParsing() {
  const report = [
    "## Overall band estimate", "Around 6.0 based on short answers.",
    "## Skill breakdown",
    "- **Fluency and Coherence:** answers are short.",
    "- **Lexical Resource:** some repetition.",
    "- **Grammar:** mostly accurate.",
    "## Three recurring spoken-language problems", "1. Short answers.", "2. Vague words.", "3. Tense slips.",
    "## Corrected examples", "> Original: I very like it.", "> Better: I really like it.",
    "## Next-session practice tasks", "1. Add one reason.", "2. Add an example.",
    "---", "## Session learning summary", "**Next-session focus:** Extend short answers with a clear reason.",
  ].join("\n");
  const parsed = parseReport(report);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.oneThing, "Extend short answers with a clear reason.");
  assert.deepEqual(parsed.criteria.map((c) => c.title), ["Fluency", "Vocabulary", "Grammar", "Pronunciation"]);
  assert.equal(parsed.criteria[3].comment, "Can't be judged from text.");
  assert.equal(parsed.examples[0].better, "I really like it.");
  assert.equal(parsed.tasks.length, 2);
  assert.deepEqual(parsed.problems, ["Short answers.", "Vague words.", "Tense slips."]);
  const examples = parseReport([
    "## Corrected examples", "> **Original:** It is not available.", "> **Better:** It isn't available.",
    "> Original: not available in rule-based fallback.", "> Better: generate a model report.",
    "## Session learning summary", "**Evidence used:** 1 scored answers, 12 words.",
  ].join("\n"));
  assert.deepEqual(examples.examples, [{ original: "It is not available.", better: "It isn't available." }]);
  assert.equal(examples.evidence, "1 scored answer, 12 words.");
  for (const text of [
    "## Session statistics\n## Session learning summary\n**Evidence used:** 1 answer (0 recorded, 1 typed), 20 words.",
    "## Overall band estimate\nThe AI scoring model was temporarily unavailable, so this rule-based fallback uses the saved raw answers and timing data only.\n**Estimated band range:** around 5.5-6.0, pending human/model review\n## Session learning summary\n**Evidence used:** 1 scored answers, 20 words.\n**Next-session focus:** Complete Part 3.",
  ]) {
    const stats = parseReport(text);
    assert.equal(stats.statisticsOnly, true);
    assert.match(stats.evidence, /^1 answer\b.*20 words/);
    assert.equal(stats.band, "");
    assert.equal(stats.oneThing, "");
    assert.doesNotMatch(buildPracticeRecordText({}, text), /5\.5-6\.0|scored answers|Complete Part 3/);
  }
  const personal = parseReport([
    "## Answer feedback", "1. Check agreement in answer 1.",
    "## Session learning summary", "**Next-session focus:** In answer 1, try “people are” instead of “people is”.",
    "**Practice reminder:** Repeat the correction from answer 1 in a new sentence.",
  ].join("\n"));
  assert.match(personal.oneThing, /people are/);
  assert.deepEqual(personal.problems, ["Check agreement in answer 1."]);
  assert.equal(personal.reminder, "Repeat the correction from answer 1 in a new sentence.");
  assert.doesNotMatch(personal.reminder, /people/);
  assert.equal(parseReport("plain text").ok, false);
}

function assertReducerFlow() {
  let state = appReducer(initialState, patch({ trainingMode: "practice", practiceType: "part1" }));
  state = appReducer(state, sessionStarting());
  assert.equal(state.busy, "starting");
  state = appReducer(state, sessionStarted(session()));
  assert.equal(state.screen, SCREENS.EXAM);
  state = appReducer(state, answerSending({ question: "Do you like music?", phase: "part1", transcript: "I very like it.", source: "audio", duration: 4 }));
  assert.equal(state.screen, SCREENS.MARKING);
  assert.equal(state.marking.source, "audio");
  const pending = reviewForWorkspace(state);
  assert.equal(pending.checking, true);
  assert.equal(pending.turn.answer, state.marking.transcript);
  assert.equal(pending.turn.feedback, undefined);
  const preview = { id: "p3", phase: "part3", feedback: PRACTICE_FEEDBACK };
  const streamed = { ...state, marking: { ...state.marking, phase: "part3", turn: preview } };
  assert.deepEqual(reviewForWorkspace(streamed), { turn: preview, preparing: "question" });
  const firstFix = { ...streamed, marking: { ...streamed.marking, partial: true } };
  assert.deepEqual(reviewForWorkspace(firstFix), { turn: preview, preparing: "feedback" });
  assert.equal(reviewForWorkspace({ ...firstFix, trainingMode: "mock" }), null);
  assert.equal(reviewForWorkspace({ ...firstFix, marking: { ...firstFix.marking, transcript: "A different answer." } }).checking, true);
  const snapshot = buildSessionSnapshot(firstFix);
  assert.equal(snapshot.pendingAnswer.answer, firstFix.marking.transcript);
  assert.equal(snapshot.turns.length, 0);
  assert.equal(snapshot.reviewTurnId, null);
  const interrupted = appReducer(firstFix, answerFailed({ kind: ERROR_KINDS.CONNECTION }, snapshot.pendingAnswer));
  assert.equal(reviewForWorkspace(interrupted).checking, true);
  assert.equal(reviewForWorkspace(interrupted).turn.feedback, undefined);
  assert.equal(interrupted.pendingAnswer.answer, firstFix.marking.transcript);
  assert.equal(streamed.turns.length, 0, "preview isn't saved as a second turn");
  assert.equal(reviewForWorkspace({ ...streamed, busy: "" }).turn.feedback, undefined, "hide interrupted previews");
  const next = session({ part1_index: 2, current_question: "When do you listen?" });
  const turn = { id: "t1", question: "Do you like music?", phase: "part1", answer: "I very like it.", source: "audio", duration: 4, feedback: PRACTICE_FEEDBACK, retakes: [] };
  state = appReducer(state, answerSucceeded({ session: next, spoken_text: "When do you listen?", feedback: PRACTICE_FEEDBACK }, turn));
  assert.equal(state.marking, null);
  assert.equal(state.nextSpeech, "When do you listen?");
  assert.equal(state.screen, SCREENS.REVIEW);
  assert.equal(reviewForWorkspace(state).turn, turn);
  const clarified = appReducer(state, answerSucceeded({ session: session({ phase: "part3" }), spoken_text: "A simpler question?" },
    { id: "clarify", phase: "part3", feedback: { coaching: false, kind: "clarification" } }));
  assert.equal(clarified.screen, SCREENS.EXAM);
  assert.equal(clarified.turns, state.turns);
  assert.equal(clarified.activeTurnId, state.activeTurnId);
  const beforeEarlyReport = state.session;
  state = appReducer(state, reportRequested());
  state = appReducer(state, reportFailed({ kind: ERROR_KINDS.GENERIC, message: "report unavailable" }, SCREENS.REVIEW));
  assert.equal(state.screen, SCREENS.REVIEW, "early report failure returns to the previous screen");
  assert.equal(state.session, beforeEarlyReport, "report failure keeps submitted answers");
  state = appReducer(state, retakeStarted("t1"));
  assert.equal(state.screen, SCREENS.EXAM);
  assert.equal(retakePayload("mock", turn, "I really like it."), null);
  assert.equal(retakePayload("practice", turn, "I very like IT!"), null);
  const payload = retakePayload("practice", turn, "I enjoy it.");
  assert.equal(payload.latest_answer, "I enjoy it.");
  assert.ok(!("session" in payload));
  state = appReducer(state, retakeDone("t1", "I really like it.", null, "text", "check1"));
  assert.equal(appReducer(initialState, restored(buildSessionSnapshot(state))).retake.comparisonStatus, "interrupted");
  const failed = appReducer(state, retakeComparison("check1", "failed"));
  assert.equal(failed.retake.text, state.retake.text);
  const compared = appReducer(state, retakeComparison("check1", "ready", { change: "improved" }));
  assert.equal(compared.session, state.session);
  assert.equal(compared.turns[0].retakes[0].comparison.change, "improved");
  assert.equal(appReducer(initialState, restored(buildSessionSnapshot(compared))).retake.comparison.change, "improved");
  assert.equal(state.screen, SCREENS.RETAKE);
  assert.equal(state.session.part1_index, 2, "retake must not advance the session");
  assert.equal(state.turns[0].retakes[0].source, "text");
  assert.equal(state.retake.source, "text");
  assert.equal(state.turns[0].attemptCount, 1);
  const third = appReducer(appReducer(state, retakeStarted("t1")), retakeDone("t1", "Jazz is great.", null, "text"));
  assert.equal(third.turns[0].attemptCount, 2);
  const earlier = appReducer(third, retakeComparison("check1", "ready", { change: "similar" }));
  assert.equal(earlier.retake, third.retake);
  assert.equal(earlier.turns[0].retakes[0].comparison.change, "similar");
  assert.equal(third.turns[0].answer, turn.answer);
  assert.equal(third.session, state.session);
  state = appReducer(state, nextQuestion());
  assert.equal(state.screen, SCREENS.EXAM);

  // Offline: the answer is kept for retry and the session is unchanged.
  const before = state.session;
  state = appReducer(state, answerSending({ question: "q", phase: "part1", transcript: "Hello there", source: "text", duration: null }));
  state = appReducer(state, answerFailed({ kind: ERROR_KINDS.OFFLINE, message: "offline" }, { answer: "Hello there", source: "text", duration: null }));
  assert.equal(state.session, before);
  assert.equal(state.pendingAnswer.answer, "Hello there");

  // Mock: no marking screen, straight to the next question.
  let mock = appReducer({ ...initialState, trainingMode: "mock" }, sessionStarted(session({ practice_mode: false, phase: "identity" })));
  mock = appReducer(mock, answerSending({ question: "q", phase: "identity", transcript: "Alex", source: "text", duration: null }));
  assert.equal(mock.screen, SCREENS.EXAM);
  assert.equal(reviewForWorkspace(mock), null);
  mock = appReducer(mock, answerSucceeded({ session: session({ practice_mode: false }), spoken_text: "Do you work?" }, { id: "m1", feedback: { coaching: false } }));
  assert.equal(mock.screen, SCREENS.EXAM);
  mock = appReducer(mock, answerSucceeded({ session: session({ phase: "complete", test_active: false }), spoken_text: "Thank you." }, { id: "m2", feedback: { coaching: false } }));
  assert.equal(mock.screen, SCREENS.RECAP);

  // Part 2 prep starts when the long turn begins.
  const p2 = appReducer(initialState, sessionStarted(session({ phase: "part2_long" })));
  assert.equal(p2.prepEndsAt, null);
  assert.equal(p2.prepPending, true);
  const shown = { ...cueCardShown(), now: 10000 };
  const preparing = appReducer(p2, shown);
  assert.equal(preparing.prepEndsAt, 70000);
  assert.equal(appReducer(preparing, { ...shown, now: 50000 }), preparing);

  // Restore keeps the client-held session (incl. adaptive profile) untouched.
  const profile = { version: 1, state: "guided", observations: [], last_processed_answer_index: 3 };
  const saved = session({ learner_support_profile: profile });
  const restoredState = appReducer(initialState, restored({ session: saved, turns: [turn], trainingMode: "practice" }));
  assert.equal(restoredState.session.learner_support_profile, profile);
  const chosen = { ...initialState, questionBankSeason: "sep-dec", part1Topic: "work", cueCardTitle: "A painting" };
  const otherBank = appReducer(chosen, restored({ session: saved }));
  assert.deepEqual([otherBank.part1Topic, otherBank.cueCardTitle], ["", ""]);
  const sameBank = appReducer(chosen, restored({ session: { ...saved, question_bank_season: "sep-dec" } }));
  assert.deepEqual([sameBank.part1Topic, sameBank.cueCardTitle], ["work", "A painting"]);
  assert.equal(restoredState.screen, SCREENS.EXAM);
  assert.equal(appReducer(restoredState, goHome()).session, null);
}

function assertRefreshRecovery() {
  installWindow();
  const values = new Map();
  const storage = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  };
  const reload = (state) => {
    writeSessionRecord(storage, "test-slot", buildSessionSnapshot(state));
    return appReducer(initialState, restored(readSessionRecord(storage, "test-slot").snapshot));
  };
  const started = appReducer(initialState, sessionStarted(session()));
  const previousSession = buildSessionSnapshot({ ...started, turns: [{ phase: "part1" }], draftText: "My second answer" });
  const next = { ...started, session: session({ session_id: "new" }) };
  assert.equal(snapshotForStorage(next, previousSession), previousSession);
  const identity = { ...next, session: { ...next.session, candidate_answers: [{ phase: "identity" }] } };
  assert.equal(snapshotForStorage(identity, previousSession), previousSession);
  const firstDraft = snapshotForStorage({ ...next, draftText: "New draft" }, previousSession);
  assert.equal(firstDraft.previous.draftText, "My second answer");
  assert.equal(snapshotForStorage({ ...next, busy: "sending", marking: { transcript: "Test" } }, previousSession).previous, previousSession);
  assert.equal(snapshotForStorage({ ...next, session: { ...next.session, candidate_answers: [{ phase: "part1" }] } }, previousSession).previous, undefined);
  const p2 = appReducer(initialState, sessionStarted(session({ phase: "part2_long" })));
  assert.equal(reload(p2).prepPending, true);
  const preparing = appReducer(p2, cueCardShown());
  assert.equal(reload(preparing).prepEndsAt, preparing.prepEndsAt);
  assert.equal(reload(preparing).prepPending, false);
  assert.equal(reload({ ...p2, prepEndsAt: Date.now() - 1 }).prepEndsAt, null);
  assert.equal(reload({ ...p2, part2Started: true }).prepEndsAt, null);
  for (const savedSession of [started.session, session({ phase: "complete", test_active: false })]) {
    const recap = { ...started, session: savedSession, screen: SCREENS.RECAP };
    assert.equal(reload(recap).reportStatus, "failed", "an interrupted recap offers a retry");
    const ready = reload({ ...recap, report: "Saved report" });
    assert.equal(ready.screen, SCREENS.RECAP);
    assert.equal(ready.report, "Saved report");
  }
  const draftText = "A half-written answer";
  const request = "Could you repeat the question?";
  const legacyTurn = { id: "repeat", phase: "part3", answer: request };
  const genuine = { id: "normal", phase: "part3", answer: "Music connects us." };
  const legacy = { ...started, turns: [legacyTurn, genuine], session: session({
    phase: "part3", messages: [{ role: "user", phase: "part3", content: request },
      { role: "assistant", content: "No problem. Let me ask it more simply: Why music?" }],
    candidate_answers: [legacyTurn, genuine], answer_stats: [{ word_count: 5 }, { word_count: 3 }],
    part3_history: [{ answer: genuine.answer }],
  }) };
  const migrated = reload(legacy);
  assert.deepEqual(migrated.turns, [genuine]);
  assert.deepEqual(migrated.session.answer_stats, [{ word_count: 3 }]);
  assert.equal(endSessionPlan("practice", migrated.session).answerCount, 1);
  assert.equal(migrated.session.messages.length, 2);
  const outdatedReport = reload({ ...legacy, screen: SCREENS.RECAP, report: "Previously generated band" });
  assert.equal(outdatedReport.report, "");
  assert.equal(outdatedReport.reportStatus, "failed");
  const drafting = appReducer(started, patch({ draftText, sheet: "type" }));
  const restoredDraft = reload(drafting);
  assert.equal(restoredDraft.draftText, draftText);
  assert.equal(restoredDraft.sheet, "type");
  assert.equal(restoredDraft.pendingAnswer, null);

  const sending = appReducer(drafting, answerSending({
    question: "Do you like music?", phase: "part1", transcript: draftText, source: "text", duration: null,
  }));
  const interrupted = reload(sending);
  assert.deepEqual(interrupted.pendingAnswer, { answer: draftText, source: "text", duration: null });
  assert.equal(interrupted.error.kind, ERROR_KINDS.SUBMISSION_INTERRUPTED);
  assert.equal(interrupted.session.part1_index, 1);

  const turn = { id: "saved-review", answer: draftText, feedback: PRACTICE_FEEDBACK };
  const saved = appReducer(sending, answerSucceeded({
    session: session({ part1_index: 2 }), spoken_text: "When do you listen?",
  }, turn));
  const restoredReview = reload(saved);
  assert.equal(restoredReview.screen, SCREENS.REVIEW, "saved feedback survives refresh during audio prefetch");
  assert.equal(restoredReview.activeTurnId, turn.id);
  assert.equal(restoredReview.turns[0].answer, draftText);
  assert.equal(restoredReview.pendingAnswer, null);
  assert.equal(restoredReview.draftText, "");
  for (const current of [saved.session, session({ phase: "complete", test_active: false })]) {
    const retaking = appReducer({ ...saved, session: current }, retakeStarted(turn.id));
    const resumed = reload({ ...retaking, draftText: "Trying again", sheet: "type" });
    assert.equal(resumed.screen, SCREENS.EXAM);
    assert.equal(resumed.retake.turnId, turn.id);
    assert.equal(resumed.draftText, "Trying again");
    assert.equal(resumed.sheet, "type");
    assert.equal(reload(appReducer(resumed, retakeDone(turn.id, "Done", null, "text"))).screen, SCREENS.RETAKE);
  }
  assert.equal(appReducer(restoredReview, nextQuestion()).screen, SCREENS.EXAM);
}

function assertEarlyEndPlans() {
  assert.equal(endSessionPlan("practice", session()).action, "home", "zero answers do not request a report");
  const answered = session({ candidate_answers: [{ phase: "part1" }] });
  assert.deepEqual(endSessionPlan("practice", answered),
    { answerCount: 1, totalQuestions: 4, action: "recap" });
  assert.equal(endSessionPlan("practice", answered, { withRecap: false }).action, "home");
  const mock = session({ practice_mode: false, practice_type: "full", part1_queue: ["q2", "q3", "q4"], part3_target_count: 4,
    candidate_answers: [{ phase: "identity" }, { phase: "part1" }] });
  assert.deepEqual(endSessionPlan("mock", mock), { answerCount: 1, totalQuestions: 10, action: "home" });
}

async function assertProgressiveAnswer() {
  installWindow();
  const data = { session: session({ practice_mode: true, phase: "part3" }), answer: "I very like it.", source: "text" };
  const review = { coaching: true, available: true, correction: PRACTICE_FEEDBACK.correction, content_tip: "Explain why it’s helpful." };
  const final = { session: { ...data.session, part3_index: 1 }, feedback: review };
  const headers = { "Content-Type": "application/x-ndjson" };
  const first = { coaching: true, available: true, correction: PRACTICE_FEEDBACK.correction };
  const partial = { review: { ...first, natural_version: "Not yet verified." }, partial: true };
  const received = [];
  globalThis.fetch = async (_, opts) => {
    assert.equal(opts.headers.Accept, "application/x-ndjson");
    const records = [
      { review: { ...first, correction: null }, partial: true }, { review: { ...first, available: false }, partial: true },
      partial, partial, { review }, partial, { review }, { answer: final },
    ].map(event => JSON.stringify(event));
    return new Response(new ReadableStream({
      start(c) {
        const bytes = new TextEncoder().encode(records.join("\n"));
        const split = bytes.indexOf(0xe2) + 1;
        c.enqueue(bytes.slice(0, split));
        c.enqueue(bytes.slice(split));
        c.close();
      },
    }), { headers });
  };
  const result = await sendAnswer(data, (feedback, isPartial) => received.push([feedback, isPartial]));
  assert.deepEqual(received, [[first, true], [review, false]]);
  assert.deepEqual(result, final);

  for (const phase of ["part1", "part2_long", "part2_followup"]) {
    const fixes = [];
    globalThis.fetch = async (_, opts) => {
      assert.equal(opts.headers.Accept, "application/x-ndjson");
      return new Response(JSON.stringify(partial) + "\n" + JSON.stringify({ answer: final }), { headers });
    };
    await sendAnswer({ ...data, session: session({ phase }) }, feedback => fixes.push(feedback));
    assert.deepEqual(fixes, [first]);
  }
  for (const settings of [{ practice_mode: false }, { phase: "identity" }]) {
    globalThis.fetch = async (_, opts) => {
      assert.equal(opts.headers.Accept, undefined);
      return new Response(JSON.stringify(partial) + "\n" + JSON.stringify({ answer: final }), { headers });
    };
    await sendAnswer({ ...data, session: session(settings) }, () => assert.fail("No coaching previews outside Practice"));
  }
  globalThis.fetch = async () => new Response(JSON.stringify(partial) + "\n" + '{"error":"busy","retry_after":3}\n', { headers });
  await assert.rejects(sendAnswer(data, () => {}), error =>
    error.status === 503 && error.retryAfterMs === 3000 && answerRetryKind(error) === ERROR_KINDS.RATE_LIMIT);
  assert.equal(transcriptionRecovery({ status: 503, retryAfterMs: 3000 }).retryAudio, true);
  for (const tail of ["", '{"error":"answer_failed"}', '{"answer":']) {
    globalThis.fetch = async () => new Response(JSON.stringify(partial) + "\n" + tail, { headers });
    await assert.rejects(sendAnswer(data, () => {}), tail.includes("answer_failed")
      ? { name: "AnswerInterruptedError" } : /not reachable/);
  }
  globalThis.fetch = async () => new Response(JSON.stringify(final), { headers: { "Content-Type": "application/json" } });
  assert.deepEqual(await sendAnswer(data, () => assert.fail("Old backend must not emit a partial result")), final);

  // A first fix must not cancel or restart the deadline for the final answer.
  let expire;
  window.setTimeout = (callback, ms) => {
    assert.equal(ms, ANSWER_TIMEOUT_MS);
    expire = callback;
  };
  window.clearTimeout = () => { expire = null; };
  globalThis.fetch = async (_, { signal }) => new Response(new ReadableStream({
    start(stream) {
      stream.enqueue(new TextEncoder().encode(JSON.stringify(partial) + "\n"));
      signal.addEventListener("abort", () => stream.error(signal.reason));
    },
  }), { headers });
  await assert.rejects(sendAnswer(data, () => expire()), { name: "TimeoutError" });
  assert.equal(expire, null);
  installWindow();
}

async function assertReportDeadline() {
  installWindow();
  globalThis.fetch = async () => Response.json({ report: "Saved recap" });
  assert.equal((await buildReport(session())).report, "Saved recap");
  globalThis.fetch = async () => Response.json({ report: " " });
  await assert.rejects(buildReport(session()), /Empty recap/);
  // Headers arrived, but the body never finished loading. Advance the deadline
  // deterministically, including the error-response path.
  for (const ok of [true, false]) {
    let expire;
    window.setTimeout = (callback, ms) => {
      assert.equal(ms, REPORT_TIMEOUT_MS);
      expire = callback;
    };
    window.clearTimeout = () => { expire = null; };
    globalThis.fetch = async (_, { signal }) => ({
      ok,
      json() {
        return new Promise((_, reject) => {
          signal.addEventListener("abort", () => reject(signal.reason));
          expire();
        });
      },
    });
    await assert.rejects(buildReport(session()), { name: "TimeoutError" });
    assert.equal(expire, null);
  }
}

async function assertApiErrorMapping() {
  installWindow();
  setNavigator({ maxTouchPoints: 0, onLine: true, platform: "Win32", userAgent: "Node" });
  globalThis.fetch = async () => {
    const error = new Error("aborted");
    error.name = "AbortError";
    throw error;
  };
  await assert.rejects(healthCheck(), /timed out/);
  globalThis.fetch = async () => {
    throw new Error("network down");
  };
  await assert.rejects(healthCheck(), /not reachable/);
  globalThis.fetch = async () => ({ ok: false, status: 422, statusText: "Unprocessable Entity", json: async () => ({ detail: INVALID_ANSWER_MESSAGE }) });
  await assert.rejects(sendAnswer({ session: session(), answer: "... 123 ...", source: "text", duration: null }), { message: INVALID_ANSWER_MESSAGE });
  assert.equal(transcriptionRecovery(new Error("Clearly silent recording.")).kind, ERROR_KINDS.SILENT);
  assert.equal(transcriptionRecovery(new Error("Microphone permission denied")).kind, ERROR_KINDS.MIC);
  assert.equal(transcriptionRecovery(Object.assign(new Error("Audio transcription is temporarily unavailable"), { status: 502 })).retryAudio, true);
  assert.equal(transcriptionRecovery(new Error("Clara's server is not reachable")).kind, ERROR_KINDS.CONNECTION);
  assert.equal(transcriptionRecovery(new Error("Request timed out")).kind, ERROR_KINDS.TIMEOUT);
  setNavigator({ onLine: false });
  assert.equal(transcriptionRecovery(new Error("Failed to fetch")).kind, ERROR_KINDS.OFFLINE);
  setNavigator({ onLine: true });
  const throttled = transcriptionRecovery(Object.assign(new Error("Too many requests"), { status: 429 }));
  assert.equal(throttled.kind, ERROR_KINDS.RATE_LIMIT);
  assert.equal(throttled.retryAudio, true, "the learner may retry the saved recording manually");
  assert.equal(friendlyError(new Error(INVALID_ANSWER_MESSAGE), "fallback"), INVALID_ANSWER_MESSAGE);

  let deadline;
  window.setTimeout = (_, ms) => { deadline = ms; };
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ session: session() }) });
  await sendAnswer({ session: session(), answer: "I like walking." });
  assert.equal(deadline, 90000);
  window.setTimeout = setTimeout;
  globalThis.fetch = async () => ({ ok: false, status: 429, headers: new Headers({ "Retry-After": "13" }) });
  await assert.rejects(synthesizeSpeech("Hello", "s-1"), { status: 429, retryAfterMs: 13000 });
  const voiceRequests = [];
  globalThis.fetch = async (_, opts) => {
    voiceRequests.push(JSON.parse(opts.body));
    return new Response(new Blob(["audio"], { type: "audio/mpeg" }));
  };
  await synthesizeSpeech("Hello", "s-1", true);
  await synthesizeSpeech("Hello", "s-1");
  assert.deepEqual(voiceRequests.map(r => r.prefetch), [true, undefined]);
  globalThis.fetch = async () => new Response(null, { status: 204 });
  assert.equal(await synthesizeSpeech("Hello", "s-1", true), null);
  await assert.rejects(synthesizeSpeech("Hello", "s-1"));
  assert.equal(TTS_TIMEOUT_MS, 12000);
  globalThis.fetch = async () => {
    const error = new Error("aborted");
    error.name = "AbortError";
    throw error;
  };
  await assert.rejects(synthesizeSpeech("Hello", "s-1"), /can't speak right now/);
  assert.equal(friendlyError(new Error(VOICE_UNAVAILABLE_MESSAGE), "fallback"), VOICE_UNAVAILABLE_MESSAGE);

  globalThis.fetch = async (url) => {
    assert.match(String(url), /\/api\/diagnostics\/runtime$/);
    return { ok: true, json: async () => ({ status: "ok" }) };
  };
  assert.equal((await fetchRuntimeDiagnostics()).status, "ok");

  setNavigator({ maxTouchPoints: 1, onLine: true, platform: "iPhone", sendBeacon: () => false, userAgent: "Node" });
  globalThis.fetch = () => Promise.reject(new Error("telemetry down"));
  assert.doesNotThrow(() => sendTelemetryEvent("smoke-test", { durationMs: 1 }));
}

function assertBrowserGuards() {
  installWindow();
  setNavigator({ maxTouchPoints: 5, platform: "iPhone", userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)" });
  assert.equal(browserSpeechTranscriptionIsSupported(), false, "iOS uses the server transcription path");
  assert.equal(analyzeUserAgent("Mozilla/5.0 MicroMessenger/8.0", "iPhone", 5).isWeChat, true);
  const copy = buildDiagnosticCopyText({ environment: {}, recording: {}, api: { status: "ok", token: "secret-token" }, playback: {}, storage: {} });
  assert.doesNotMatch(copy, /secret-token/);
}

async function assertLateMicrophonePermission() {
  for (const platform of ["Win32", "iPhone"]) {
    installWindow();
    window.isSecureContext = true;
    window.MediaRecorder = class {};
    let grantPermission;
    setNavigator({ platform, userAgent: platform, mediaDevices: {
      getUserMedia: () => new Promise((resolve) => { grantPermission = resolve; }),
    } });
    const controller = new AbortController();
    const recorder = createAnswerRecorder();
    const starting = recorder.start(controller.signal);
    controller.abort();
    recorder.cleanup();
    let stopped = false;
    grantPermission({ getTracks: () => [{ stop: () => { stopped = true; } }] });
    await assert.rejects(starting, { name: "AbortError" });
    assert.equal(stopped, true, platform + " releases a late microphone stream");
    assert.equal(recorder.recording, false);
  }
}

function assertRetakeProgress() {
  const turn = { id: "q1", phase: "part1", question: "Music?", answer: "I very like jazz.",
    feedback: PRACTICE_FEEDBACK, source: "text", retakes: [] };
  const start = { ...initialState, session: session(), turns: [turn], activeTurnId: turn.id, screen: SCREENS.REVIEW };
  const attempt = (state, id, text) => appReducer(appReducer(state, retakeStarted(turn.id)),
    retakeDone(turn.id, text, null, "text", id));
  const report = state => retakeProgress(state.turns, state.trainingMode);
  const reload = state => appReducer(initialState, restored(JSON.parse(JSON.stringify(buildSessionSnapshot(state)))));
  const improved = { change: "improved", coverage: "direct", focus: "resolved",
    evidence: "really like", observation: "You fixed the word order." };
  const first = attempt(start, "slow", "I really like jazz.");
  assert.equal(report(first).fixed.length, 0, "do not grade local word matches");
  const next = appReducer(first, nextQuestion());
  const pending = reload(next);
  assert.equal(pending.retake, null);
  assert.equal(report(pending).entries[0].latest.status, "interrupted");
  const arrived = appReducer(next, retakeComparison("slow", "ready", improved));
  assert.equal(arrived.screen, SCREENS.EXAM);
  assert.equal(arrived.retake, null);
  assert.equal(arrived.session, start.session, "retakes never enter the scored session");
  assert.equal(report(reload(arrived)).highlight.latest.after, "I really like");
  assert.equal(report(reload(arrived)).total, 1);
  const saved = buildPracticeRecordText(arrived.session, "Test report", arrived.turns);
  assert.match(saved, /Total retakes: 1/);
  assert.match(saved, /You fixed the word order/);
  assert.match(saved, /Candidate answers: 0/);
  const failedDownload = buildPracticeRecordText(session(), "", [{ question: "Why?", answer: "It’s fun." }]);
  assert.ok(failedDownload.includes("A: It’s fun."));
  assert.ok(failedDownload.includes("The recap was not ready"));
  assert.equal(retakeProgress(arrived.turns, "mock"), null);
  assert.doesNotMatch(buildPracticeRecordText(session({ practice_mode: false }), "", arrived.turns), /Total retakes/);

  const second = attempt(first, "fast", "I very like jazz and pop.");
  const newer = appReducer(second, retakeComparison("fast", "ready",
    { ...improved, change: "similar", focus: "remaining", evidence: "very like" }));
  const recap = appReducer(appReducer(newer, nextQuestion()), reportRequested());
  const late = appReducer(recap, retakeComparison("slow", "ready", improved));
  assert.equal(late.screen, SCREENS.RECAP);
  assert.equal(late.reportStatus, "loading");
  assert.equal(report(late).total, 2);
  assert.equal(report(late).fixed.length, 0, "an older success cannot hide a repeated mistake");
  assert.equal(report(late).remaining[0].latest.before, "I very like");
  assert.equal(attemptsFor(late.turns[0])[0].result.observation, improved.observation);
  assert.equal(appReducer(late, retakeComparison("slow", "failed")), late);
  const home = appReducer(late, goHome());
  assert.equal(appReducer(home, retakeComparison("slow", "ready", improved)), home);

  const retry = appReducer(reload(first), retakeComparison("slow", "pending"));
  const ready = appReducer(retry, retakeComparison("slow", "ready", improved));
  assert.equal(report(ready).total, 1);
  const legacy = { ...ready, turns: [{ ...turn, retakes: [{ text: ready.retake.text, source: "text" }] }] };
  assert.equal(report(reload(legacy)).fixed.length, 1, "restore comparison from old active snapshot");
  assert.equal(report(reload({ ...legacy, retake: null })).fixed.length, 0);
  const third = attempt(newer, "other", "I love jazz but he like pop.");
  const mixed = appReducer(third, retakeComparison("other", "ready", { ...improved, focus: "rephrased",
    change: "mixed", evidence: "I love jazz", new_error: "he like", correction: "he likes" }));
  assert.equal(report(mixed).fixed.length, 1);
  assert.equal(report(mixed).remaining[0].latest.result.new_error, "he like");
  const fourth = attempt(mixed, null, turn.answer);
  assert.equal(report(fourth).total, 4);
  assert.deepEqual(attemptsFor(fourth.turns[0]).map(item => item.number), [3, 4, 5]);
  assert.equal(report(fourth).fixed.length, 0);
  assert.equal(appReducer(fourth, retakeComparison("slow", "ready", improved)), fourth);
  assert.equal(report(appReducer(first, retakeComparison("slow", "failed"))).fixed.length, 0);
  assert.equal(report(appReducer(first, retakeComparison("slow", "ready", { ...improved, evidence: "fiction" }))).fixed.length, 0);

  assert.equal(answerFacts({ answer: "Um I like it", source: "text" }), "4 words");
  assert.equal(answerFacts({ answer: "Um I like it", source: "audio", duration: 3.6 }), "4 words · 4s · 1 possible hesitation");
}

assertRetakeProgress();
await assertLateMicrophonePermission();
await assertProgressiveAnswer();
await assertReportDeadline();
await assertApiErrorMapping();
assertProductMetadata();
assertSessionScenes();
assertSessionView();
assertProgressReview();
assertFeedbackView();
assertReportParsing();
assertReducerFlow();
assertRefreshRecovery();
assertEarlyEndPlans();
assertBrowserGuards();

await import("./answer_recovery_test.js");
await import("./api_timeout_test.js");
await import("./transcript_completeness_test.js");
await import("./session_storage_test.js");
await import("./diagnostics_test.js");
console.log("Frontend smoke test passed");
