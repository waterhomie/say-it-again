import { SCREENS } from "../state/initialState.js";

export function hasSavedWork(snapshot) {
  return Boolean(snapshot?.report || snapshot?.draftText?.trim() || snapshot?.pendingAnswer
    || snapshot?.turns?.some(turn => turn.phase !== "identity")
    || snapshot?.session?.candidate_answers?.some(answer => answer.phase !== "identity"));
}

// A tentative new call must not erase the last practice. Keep at most one
// previous snapshot while saving a new draft or an interrupted first answer.
export function snapshotForStorage(state, previous) {
  const current = buildSessionSnapshot(state);
  if (!hasSavedWork(previous) || previous.session?.session_id === state.session?.session_id
    || state.session?.candidate_answers?.some(answer => answer.phase !== "identity")) return current;
  const saved = previous.previous || previous;
  return hasSavedWork(current) ? { ...current, previous: saved } : saved;
}

export function buildSessionSnapshot({
  session, turns, trainingMode, practiceType, report, screen, activeTurnId,
  marking, busy, pendingAnswer, draftText, retake, sheet, nextSpeech, prepEndsAt, part2Started, prepPending,
}) {
  // Once Send is clicked, keep the text until the server reply is saved.
  const sending = busy === "sending" && marking?.transcript;
  const pending = sending ? marking : pendingAnswer;
  const reviewing = screen === SCREENS.REVIEW || screen === SCREENS.RETAKE;
  return {
    session, turns, trainingMode, practiceType, report, nextSpeech, prepEndsAt, part2Started, prepPending, retake,
    atRecap: screen === SCREENS.RECAP,
    reviewTurnId: retake?.turnId || (reviewing ? activeTurnId : null),
    pendingAnswer: pending ? {
      answer: sending ? pending.transcript : pending.answer, source: pending.source, duration: pending.duration,
      ...(/^[a-f0-9]{64}$/.test(pending.submissionId) ? { submissionId: pending.submissionId } : {}),
    } : null,
    draftText,
    draftOpen: sheet === "type",
  };
}

function restoreScoredHistory(snapshot) {
  const session = snapshot?.session;
  if (!Array.isArray(session?.candidate_answers)) return snapshot;
  const requests = new Set();
  const messages = session.messages || [];
  for (let i = 1; i < messages.length; i++) {
    const user = messages[i - 1];
    const reply = messages[i];
    if (user.phase === "part3" && user.role === "user" && reply.role === "assistant"
      && /^No problem\. Let me ask it more simply:/m.test(reply.content)) requests.add(user.content);
  }
  for (const item of session.part3_history || []) requests.delete(item.answer);
  const excluded = (turn) => turn.phase === "part3" && requests.has(turn.answer);
  const answers = session.candidate_answers;
  if (!answers.some(excluded)) return snapshot;
  session.candidate_answers = answers.filter((turn) => !excluded(turn));
  session.answer_stats = (session.answer_stats || []).filter((_, i) => !answers[i] || !excluded(answers[i]));
  snapshot.turns = (snapshot.turns || []).filter((turn) => !excluded(turn));
  if (snapshot.report) {
    snapshot.report = "";
    snapshot.atRecap = true;
  }
  return snapshot;
}

function validSnapshot(snapshot) {
  const session = snapshot?.session;
  const records = list => list == null || (Array.isArray(list) && list.every(item => item && typeof item === "object"));
  return typeof session?.session_id === "string" && !!session.session_id
    && records(session.candidate_answers) && records(session.messages) && records(session.part3_history) && records(session.answer_stats)
    && records(snapshot.turns) && (snapshot.turns || []).every(turn => records(turn.retakes))
    && (snapshot.draftText == null || typeof snapshot.draftText === "string")
    && (snapshot.report == null || typeof snapshot.report === "string")
    && (snapshot.pendingAnswer == null || typeof snapshot.pendingAnswer.answer === "string");
}

function validateSnapshot(snapshot) {
  if (!validSnapshot(snapshot) || (snapshot.previous && !validSnapshot(snapshot.previous))) {
    throw new Error("Invalid session snapshot");
  }
}

// A failed read must never be turned into a delete. Preserve the source bytes
// so a tab can also check that it still owns the version it is replacing.
export function readSessionRecord(storage, key) {
  const raw = storage.getItem(key);
  if (raw === null) return null;
  const { version, savedAt, editing, ...snapshot } = JSON.parse(raw);
  if ((version != null && version !== 1 && version !== 2)
    || (version === 2 && !Number.isFinite(Date.parse(savedAt)))) {
    throw new Error("Invalid session snapshot");
  }
  validateSnapshot(snapshot);
  if (snapshot.previous) {
    delete snapshot.previous.previous;
    restoreScoredHistory(snapshot.previous);
  }
  return { key, raw, savedAt: Date.parse(savedAt) || 0, editing: editing === 1, snapshot: restoreScoredHistory(snapshot) };
}

export function writeSessionRecord(storage, key, snapshot, editing = false, savedAt = Date.now()) {
  validateSnapshot(snapshot);
  const raw = JSON.stringify({ ...snapshot, version: 2, savedAt: new Date(savedAt).toISOString(), editing: editing ? 1 : 0 });
  storage.setItem(key, raw);
  if (storage.getItem(key) !== raw) throw new Error("Session was not saved");
  return { key, raw, savedAt, editing, snapshot };
}
