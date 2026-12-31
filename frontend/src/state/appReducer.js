import { PART2_PREP_SECONDS, SAVED_TURNS_LIMIT } from "../config/appConfig.js";
import { ERROR_KINDS } from "../utils/errors.js";
import { shouldReview } from "../utils/feedbackView.js";
import { isSessionComplete } from "../utils/sessionView.js";
import { ACTIONS } from "./actions.js";
import { initialState, SCREENS } from "./initialState.js";

const SESSION_RESET = {
  session: null,
  turns: [],
  activeTurnId: null,
  marking: null,
  retake: null,
  pendingAnswer: null,
  draftText: "",
  nextSpeech: "",
  report: "",
  reportStatus: "idle",
  prepEndsAt: null,
  prepPending: false,
  part2Started: false,
  clockTick: 0,
  busy: "",
  error: null,
  voiceIssue: "",
  sheet: "",
};

// Old snapshots stored the comparison only on the open retake. Attach it to
// that exact attempt, and never restart a paid request after a refresh.
function restoreTurns(snapshot) {
  const active = snapshot.retake;
  return (Array.isArray(snapshot.turns) ? snapshot.turns : []).map(turn => {
    if (!turn.retakes?.length) return turn;
    const retakes = turn.retakes.map((item, i) => {
      const legacy = !item.comparisonId && active?.turnId === turn.id
        && i === turn.retakes.length - 1 && active.text === item.text;
      const attempt = legacy ? { ...item, ...active } : item;
      return attempt.comparisonStatus === "pending" ? { ...attempt, comparisonStatus: "interrupted" } : attempt;
    });
    return { ...turn, retakes };
  });
}

export function appReducer(state = initialState, action) {
  switch (action.type) {
    case ACTIONS.PATCH:
      return { ...state, ...action.values };

    case ACTIONS.RESTORED: {
      const snapshot = action.snapshot || {};
      if (!snapshot.session) return state;
      const turns = restoreTurns(snapshot);
      const review = turns.find((turn) => turn.id === snapshot.reviewTurnId && shouldReview(snapshot.trainingMode || state.trainingMode, turn));
      const saved = review && snapshot.retake?.turnId === review.id ? snapshot.retake : null;
      // Never resubmit a paid comparison on page load.
      const retake = saved?.comparisonStatus === "pending" ? { ...saved, comparisonStatus: "interrupted" } : saved;
      const pendingAnswer = snapshot.pendingAnswer?.answer ? snapshot.pendingAnswer : null;
      const draftText = (!snapshot.retake || retake) && typeof snapshot.draftText === "string" ? snapshot.draftText : "";
      const atRecap = Boolean(snapshot.report || snapshot.atRecap || (!review && isSessionComplete(snapshot.session)));
      let screen = review ? SCREENS.REVIEW : SCREENS.EXAM;
      if (retake) screen = retake.text ? SCREENS.RETAKE : SCREENS.EXAM;
      if (atRecap) screen = SCREENS.RECAP;
      const preparing = snapshot.session.phase === "part2_long" && !snapshot.part2Started
        && Number.isFinite(snapshot.prepEndsAt) && snapshot.prepEndsAt > action.now;
      const season = snapshot.session.question_bank_season || "may-aug";
      const sameBank = season === (state.questionBankSeason || state.practiceOptions.default_season);
      return {
        ...state,
        ...SESSION_RESET,
        trainingMode: snapshot.trainingMode || state.trainingMode,
        practiceType: snapshot.practiceType || state.practiceType,
        questionBankSeason: season,
        part1Topic: sameBank ? state.part1Topic : "",
        cueCardTitle: sameBank ? state.cueCardTitle : "",
        session: snapshot.session,
        turns,
        activeTurnId: review?.id || null,
        retake: atRecap ? null : retake,
        nextSpeech: snapshot.nextSpeech || "",
        draftText,
        pendingAnswer,
        error: pendingAnswer ? { kind: ERROR_KINDS.SUBMISSION_INTERRUPTED } : null,
        sheet: !pendingAnswer && screen === SCREENS.EXAM && (!snapshot.retake || retake) && snapshot.draftOpen ? "type" : "",
        report: snapshot.report || "",
        reportStatus: snapshot.report ? "ready" : atRecap ? "failed" : "idle",
        prepEndsAt: preparing ? snapshot.prepEndsAt : null,
        prepPending: snapshot.session.phase === "part2_long" && snapshot.prepPending === true && !snapshot.part2Started,
        part2Started: Boolean(snapshot.part2Started),
        clockTick: action.now,
        screen,
      };
    }

    case ACTIONS.HOME:
      return { ...state, ...SESSION_RESET, screen: SCREENS.HOME };

    case ACTIONS.SESSION_STARTING:
      return { ...state, ...SESSION_RESET, busy: "starting" };

    case ACTIONS.SESSION_STARTED:
      return {
        ...state,
        busy: "",
        session: action.session,
        screen: SCREENS.EXAM,
        prepPending: action.session.phase === "part2_long",
        prepEndsAt: null,
        part2Started: false,
      };

    case ACTIONS.CUE_CARD_SHOWN:
      if (!state.prepPending || state.session?.phase !== "part2_long" || state.retake) return state;
      return { ...state, prepPending: false, prepEndsAt: action.now + PART2_PREP_SECONDS * 1000, clockTick: action.now };

    case ACTIONS.SESSION_FAILED:
      return { ...state, busy: "", error: action.error };

    case ACTIONS.ANSWER_SENDING:
      return {
        ...state,
        busy: "sending",
        error: null,
        pendingAnswer: null,
        marking: action.marking,
        screen: state.trainingMode === "practice" ? SCREENS.MARKING : state.screen,
      };

    case ACTIONS.ANSWER_SUCCEEDED: {
      const { data, turn } = action;
      const clarification = turn.phase === "part3" && turn.feedback?.kind === "clarification";
      const turns = clarification ? state.turns : [...state.turns, turn].slice(-SAVED_TURNS_LIMIT);
      const coaching = shouldReview(state.trainingMode, turn);
      const startPrep = Boolean(data.start_prep_timer) || (data.session?.phase === "part2_long" && state.session?.phase !== "part2_long");
      const complete = isSessionComplete(data.session);
      let screen = state.screen;
      if (coaching) screen = SCREENS.REVIEW;
      else if (complete) screen = SCREENS.RECAP;
      else screen = SCREENS.EXAM;
      return {
        ...state,
        busy: "",
        session: data.session,
        turns,
        draftText: "",
        activeTurnId: clarification ? state.activeTurnId : turn.id,
        nextSpeech: data.spoken_text || "",
        marking: null,
        prepPending: startPrep || (data.session?.phase === "part2_long" && state.prepPending),
        prepEndsAt: !startPrep && data.session?.phase === "part2_long" ? state.prepEndsAt : null,
        part2Started: startPrep ? false : state.part2Started,
        screen,
      };
    }

    case ACTIONS.ANSWER_FAILED:
      return {
        ...state,
        busy: "",
        error: action.error,
        pendingAnswer: action.pendingAnswer,
        marking: action.pendingAnswer ? state.marking : null,
        screen: action.pendingAnswer && state.screen === SCREENS.MARKING ? SCREENS.MARKING : SCREENS.EXAM,
      };

    case ACTIONS.NEXT_QUESTION:
      return {
        ...state,
        retake: null,
        marking: null,
        error: null,
        screen: isSessionComplete(state.session) ? SCREENS.RECAP : SCREENS.EXAM,
      };

    case ACTIONS.RETAKE_STARTED:
      return { ...state, draftText: "", retake: { turnId: action.turnId, text: "", duration: null }, screen: SCREENS.EXAM, error: null };

    case ACTIONS.RETAKE_DONE: {
      if (state.retake?.turnId !== action.turnId || state.retake.text) return state;
      const attempt = {
        text: action.text, duration: action.duration, source: action.source,
        comparisonId: action.comparisonId, comparisonStatus: action.comparisonId ? "pending" : "local",
      };
      const turns = state.turns.map((turn) => (turn.id === action.turnId
        ? { ...turn, attemptCount: (turn.attemptCount ?? turn.retakes?.length ?? 0) + 1, retakes: [...(turn.retakes || []), attempt].slice(-3) }
        : turn));
      return {
        ...state,
        turns,
        draftText: "",
        retake: { turnId: action.turnId, ...attempt },
        screen: SCREENS.RETAKE,
      };
    }

    case ACTIONS.RETAKE_COMPARISON: {
      // Next, another retake or a recap can be open when the request finishes.
      // The result belongs to one attempt only, never to the live exam session.
      const id = action.comparisonId;
      if (!id) return state;
      const turn = state.turns.find(item => item.retakes?.some(attempt => attempt.comparisonId === id));
      const attempt = turn?.retakes.find(item => item.comparisonId === id);
      if (!attempt) return state;
      const retry = action.status === "pending";
      if (retry ? !["interrupted", "failed"].includes(attempt.comparisonStatus) : attempt.comparisonStatus !== "pending") return state;
      const updated = { ...attempt, comparisonStatus: action.status, comparison: action.result };
      const retakes = turn.retakes.map(item => item === attempt ? updated : item);
      return {
        ...state,
        turns: state.turns.map(item => item === turn ? { ...turn, retakes } : item),
        retake: state.retake?.comparisonId === id ? { turnId: turn.id, ...updated } : state.retake,
      };
    }

    case ACTIONS.REPORT_REQUESTED:
      return { ...state, busy: "report", error: null, reportStatus: "loading", screen: SCREENS.RECAP };

    case ACTIONS.REPORT_SUCCEEDED:
      return { ...state, busy: "", report: action.report, reportStatus: "ready" };

    case ACTIONS.REPORT_FAILED:
      return { ...state, busy: "", reportStatus: "failed", error: action.error, screen: action.returnScreen || state.screen };

    case ACTIONS.ERROR:
      return { ...state, error: action.error };

    default:
      return state;
  }
}
