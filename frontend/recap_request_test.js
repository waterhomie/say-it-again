import assert from "node:assert/strict";
import { createRecapRequest } from "./src/utils/recapRequest.js";
import { buildSessionSnapshot } from "./src/utils/sessionStorage.js";
import { appReducer } from "./src/state/appReducer.js";
import { restored, reportRequested, reportSucceeded } from "./src/state/actions.js";
import { initialState, SCREENS } from "./src/state/initialState.js";

const calls = [];
const requests = createRecapRequest(session => new Promise((resolve, reject) => {
  calls.push({ session, resolve, reject });
}));
const session = { session_id: "recap", candidate_answers: [{ phase: "part1", answer: "Example." }] };
let state = appReducer({ ...initialState, session }, reportRequested());
const receive = report => { state = appReducer(state, reportSucceeded(report)); };
const ignored = () => assert.fail("A detached report reached the wrong screen.");
requests.show(session, ignored);
const started = requests.startedAt(session);
assert.ok(Number.isFinite(started));
const saved = buildSessionSnapshot(state);
assert.equal(saved.atRecap, true);
requests.leave(ignored);
state = appReducer(initialState, restored(saved));
requests.show(state.session, receive);
assert.equal(requests.startedAt(state.session), started);
assert.equal(calls.length, 1);
calls[0].resolve({ report: "Result" });
await Promise.resolve();
assert.equal(state.screen, SCREENS.RECAP);
assert.equal(state.report, "Result");
assert.equal(requests.startedAt(session), undefined);

let background;
requests.show(session, ignored);
requests.leave(report => { background = report; });
calls[1].resolve({ report: "Saved" });
await Promise.resolve();
assert.equal(background, "Saved");
assert.equal(state.report, "Result");

// A new snapshot can have the same session ID but different answers.
requests.show(session, ignored);
requests.leave(ignored);
const newer = { ...session, candidate_answers: [] };
let failure;
requests.show(newer, (_, error) => { failure = error; });
calls[2].resolve({ report: "Stale" });
await Promise.resolve();
assert.ok(Number.isFinite(requests.startedAt(newer)));
calls[3].reject(new Error("timeout"));
await Promise.resolve();
assert.equal(failure.message, "timeout");
assert.equal(requests.startedAt(newer), undefined);
requests.show(newer, receive);
assert.equal(calls.length, 5, "Only an explicit retry starts another request.");
calls[4].resolve({ report: "Retried" });
await Promise.resolve();
assert.equal(state.report, "Retried");
