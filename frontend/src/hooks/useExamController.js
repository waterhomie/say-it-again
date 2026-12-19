import { useCallback, useEffect, useRef } from "react";
import {
  buildReport,
  compareAnswers,
  fetchPracticeOptions,
  healthCheck,
  sendAnswer,
  sendTelemetryEvent,
  startSession,
} from "../api.js";
import { DEFAULT_SETTINGS, MEMO_KEY } from "../config/appConfig.js";
import {
  answerFailed,
  answerSending,
  answerSucceeded,
  goHome,
  nextQuestion,
  patch,
  reportFailed,
  reportRequested,
  reportSucceeded,
  retakeDone,
  retakeComparison,
  retakeStarted,
  sessionFailed,
  sessionStarted,
  sessionStarting,
} from "../state/actions.js";
import { SCREENS } from "../state/initialState.js";
import { buildPracticeRecordText, buildTranscriptText, downloadTextFile } from "../utils/downloads.js";
import { endSessionPlan } from "../utils/endSession.js";
import { ERROR_KINDS, friendlyError, connectionErrorKind } from "../utils/errors.js";
import { safeDateStamp } from "../utils/format.js";
import { saveMemo } from "../utils/memo.js";
import { parseReport } from "../utils/reportView.js";
import { retakePayload, shouldReview } from "../utils/feedbackView.js";
import { displayQuestion, isSessionComplete, speakableText } from "../utils/sessionView.js";

function lastAssistantText(session) {
  const messages = session?.messages || [];
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (messages[index].role === "assistant") return messages[index].content;
  }
  return session?.current_question || "";
}

function coachingClip(turn, getRecording) {
  return turn.feedback?.coaching && turn.source === "audio"
    ? { id: turn.id, first: getRecording() } : {};
}

function newTurnId() {
  return `t-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
}

export function useExamController({ state, dispatch, speech, recordingReset, getRecording }) {
  const stateRef = useRef(state);
  // Keep only this question’s two clips, outside the persisted session.
  const clips = useRef({});
  const lastListen = useRef("");
  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  const { playSpeech, prefetchSpeech, stopCurrentAudio, clearPendingSpeech, unlockAudio } = speech;

  // Pass the session id explicitly right after a dispatch: stateRef is only
  // updated on the next render, and the backend TTS limiter is per session.
  const speak = useCallback((text, options = {}) => {
    const { sessionId, ...playOptions } = options;
    dispatch(patch({ voiceIssue: "" }));
    const clean = speakableText(text);
    if (!clean) return;
    void playSpeech(clean, sessionId || stateRef.current.session?.session_id, playOptions);
  }, [dispatch, playSpeech]);

  const bankLoading = useRef(false);
  const loadQuestionBank = useCallback(async () => {
    if (bankLoading.current) return;
    bankLoading.current = true;
    dispatch(patch({ bankStatus: "loading" }));
    try {
      const practiceOptions = await fetchPracticeOptions();
      dispatch(patch({ practiceOptions, bankStatus: "ready" }));
    } catch {
      dispatch(patch({ bankStatus: "failed" }));
    } finally {
      bankLoading.current = false;
    }
  }, [dispatch]);

  const loadBackendStatus = useCallback(() => {
    void healthCheck().then(
      (health) => dispatch(patch({ health })),
      () => dispatch(patch({ health: { status: "unreachable" } })),
    );
    void loadQuestionBank();
  }, [dispatch, loadQuestionBank]);

  // Called from the "Call Clara" tap, so the iOS audio unlock runs inside
  // the user gesture before any await.
  const startCall = useCallback(async () => {
    const current = stateRef.current;
    unlockAudio(true);
    stopCurrentAudio();
    clearPendingSpeech();
    recordingReset?.();
    dispatch(sessionStarting());
    const practice = current.trainingMode === "practice";
    try {
      const data = await startSession({
        question_bank_season: current.questionBankSeason || current.practiceOptions.default_season || undefined,
        ...DEFAULT_SETTINGS,
        voice_playback_enabled: current.audioEnabled,
        practice_mode: practice,
        answer_expansion_mode: practice,
        practice_type: current.practiceType,
        part1_topic: current.practiceType === "part1" ? current.part1Topic || null : null,
        cue_card_title: ["part2", "part3"].includes(current.practiceType) ? current.cueCardTitle || null : null,
        feedback_adaptation: practice && current.practiceType === "part1" ? current.feedbackAdaptation : "standard",
      });
      const spoken = lastAssistantText(data.session);
      dispatch(sessionStarted(data.session));
      dispatch(patch({ nextSpeech: spoken }));
      speak(spoken, { sessionId: data.session.session_id });
    } catch (err) {
      dispatch(sessionFailed({
        kind: connectionErrorKind(err) || ERROR_KINDS.GENERIC,
        message: friendlyError(err, "We couldn't start the call."),
      }));
    }
  }, [clearPendingSpeech, dispatch, recordingReset, speak, stopCurrentAudio, unlockAudio]);

  const submitting = useRef(false);
  const submitAnswer = useCallback(async (answer, source = "text", duration = null) => {
    const current = stateRef.current;
    const session = current.session;
    const cleaned = String(answer || "").trim();
    if (!cleaned || !session || submitting.current || current.busy === "sending") return;
    submitting.current = true;
    const question = displayQuestion(session);
    const startedAt = Date.now();
    stopCurrentAudio();
    clearPendingSpeech();
    dispatch(patch({ voiceIssue: "" }));
    const marking = { id: newTurnId(), question, phase: session.phase, transcript: cleaned, source, duration };
    dispatch(answerSending(marking));
    try {
      const data = await sendAnswer({ session, answer: cleaned, source, duration }, feedback => {
        const turn = { id: marking.id, question, phase: session.phase, answer: cleaned, source, duration, feedback };
        dispatch(patch({ marking: { ...marking, turn } }));
      });
      sendTelemetryEvent("answer", {
        source,
        phase: session.phase,
        answerDuration: duration || 0,
        llm_duration_ms: data.llm_duration_ms || null,
        total_duration_ms: Date.now() - startedAt,
      });
      const turn = {
        id: marking.id,
        question: data.answered_question ? displayQuestion({ ...session, current_question: data.answered_question }) : question,
        phase: data.answered_phase || session.phase,
        answer: cleaned,
        source,
        duration,
        feedback: data.feedback || null,
        retakes: [],
      };
      clips.current = coachingClip(turn, getRecording);
      dispatch(answerSucceeded(data, turn));
      const complete = isSessionComplete(data.session);
      if (shouldReview(current.trainingMode, turn)) {
        if (!complete && stateRef.current.audioEnabled) {
          void prefetchSpeech(speakableText(data.spoken_text), data.session?.session_id);
        }
      } else if (complete) {
        void requestReportFor(data.session);
      } else {
        speak(data.spoken_text, { sessionId: data.session?.session_id });
      }
    } catch (err) {
      sendTelemetryEvent("answer-error", { source, phase: session.phase, message: String(err?.message || err) });
      const connectionIssue = connectionErrorKind(err) || (err?.status >= 500 ? ERROR_KINDS.CONNECTION : null);
      dispatch(answerFailed(
        {
          kind: connectionIssue || ERROR_KINDS.GENERIC,
          message: friendlyError(err, "Clara couldn't reply."),
        },
        connectionIssue ? { answer: cleaned, source, duration } : null,
      ));
    } finally {
      submitting.current = false;
    }
    // requestReportFor is defined below and stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clearPendingSpeech, dispatch, getRecording, prefetchSpeech, speak, stopCurrentAudio]);

  const retryPending = useCallback(() => {
    const pending = stateRef.current.pendingAnswer;
    if (pending) void submitAnswer(pending.answer, pending.source, pending.duration);
  }, [submitAnswer]);

  const discardPending = useCallback(() => {
    dispatch(patch({ pendingAnswer: null, draftText: "", error: null, marking: null, screen: SCREENS.EXAM }));
  }, [dispatch]);

  const goNext = useCallback(() => {
    const current = stateRef.current;
    stopCurrentAudio();
    unlockAudio(true);
    clips.current = {};
    lastListen.current = "";
    dispatch(nextQuestion());
    if (isSessionComplete(current.session)) {
      if (!current.report && current.reportStatus !== "loading") void requestReportFor(current.session);
      return;
    }
    speak(current.nextSpeech);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dispatch, speak, stopCurrentAudio, unlockAudio]);

  const replayQuestion = useCallback(() => {
    const current = stateRef.current;
    speak(current.nextSpeech || lastAssistantText(current.session), { manual: true });
  }, [speak]);

  const listen = useCallback((text) => {
    lastListen.current = text;
    speak(text, { manual: true });
  }, [speak]);

  const retrySpeech = () => {
    if (speech.speechState.status === "pending") return void speech.playPendingSpeech();
    if ([SCREENS.REVIEW, SCREENS.RETAKE, SCREENS.RECAP].includes(state.screen) && lastListen.current) listen(lastListen.current);
    else replayQuestion();
  };

  const startRetake = useCallback((turnId) => {
    stopCurrentAudio();
    lastListen.current = "";
    dispatch(patch({ voiceIssue: "" }));
    dispatch(retakeStarted(turnId));
  }, [dispatch, stopCurrentAudio]);

  const comparing = useRef(null);
  useEffect(() => {
    if (!state.retake?.comparisonId) {
      comparing.current?.abort();
      comparing.current = null;
    }
  }, [state.retake?.comparisonId]);
  useEffect(() => () => comparing.current?.abort(), []);

  const runComparison = useCallback(async (id, payload) => {
    const request = new AbortController();
    comparing.current = request;
    try {
      const result = await compareAnswers(payload, request.signal);
      dispatch(retakeComparison(id, "ready", result));
    } catch {
      if (!request.signal.aborted) dispatch(retakeComparison(id, "failed"));
    } finally {
      if (comparing.current === request) comparing.current = null;
    }
  }, [dispatch]);

  const finishRetake = useCallback((text, duration, source) => {
    const { retake, turns, trainingMode } = stateRef.current;
    if (!retake || retake.text || comparing.current) return;
    const turn = turns.find(item => item.id === retake.turnId);
    const payload = retakePayload(trainingMode, turn, text);
    const id = payload ? newTurnId() : null;
    clips.current = { ...clips.current, id: retake.turnId, second: source === "audio" ? getRecording() : null };
    dispatch(retakeDone(retake.turnId, text, duration, source, id));
    if (id) void runComparison(id, payload);
  }, [dispatch, getRecording, runComparison]);

  const retryComparison = useCallback(() => {
    const { retake, turns, trainingMode } = stateRef.current;
    if (!retake?.comparisonId || comparing.current) return;
    const turn = turns.find(item => item.id === retake.turnId);
    const payload = retakePayload(trainingMode, turn, retake.text);
    if (!payload) return;
    dispatch(retakeComparison(retake.comparisonId, "pending"));
    void runComparison(retake.comparisonId, payload);
  }, [dispatch, runComparison]);

  const cancelRetake = useCallback(() => {
    recordingReset?.();
    stopCurrentAudio();
    dispatch(patch({ voiceIssue: "", retake: null, draftText: "", screen: SCREENS.REVIEW }));
  }, [dispatch, recordingReset, stopCurrentAudio]);

  const reporting = useRef(false);
  async function requestReportFor(session, returnScreen = null) {
    if (!session || reporting.current) return;
    reporting.current = true;
    stopCurrentAudio();
    dispatch(patch({ voiceIssue: "" }));
    dispatch(reportRequested());
    try {
      const data = await buildReport(session);
      clips.current = {};
      dispatch(reportSucceeded(data.report));
      const parsed = parseReport(data.report);
      if (parsed.oneThing) saveMemo(MEMO_KEY, parsed.oneThing);
    } catch (err) {
      dispatch(reportFailed({
        kind: ERROR_KINDS.REPORT,
        message: friendlyError(err, "We couldn't make your recap."),
      }, returnScreen));
    } finally {
      reporting.current = false;
    }
  }

  const stopSessionMedia = useCallback(() => {
    lastListen.current = "";
    stopCurrentAudio();
    clearPendingSpeech();
    recordingReset?.();
  }, [clearPendingSpeech, recordingReset, stopCurrentAudio]);

  const resetSession = useCallback(() => {
    stopSessionMedia();
    clips.current = {};
    dispatch(goHome());
  }, [dispatch, stopSessionMedia]);

  const endSession = useCallback((options) => {
    const current = stateRef.current;
    if (current.busy === "sending" || current.busy === "marking" || current.busy === "report" || current.marking) return null;
    const plan = endSessionPlan(current.trainingMode, current.session, options);
    stopSessionMedia();
    dispatch(patch({ sheet: "", error: null, voiceIssue: "" }));
    if (plan.action === "recap") void requestReportFor(current.session, current.screen);
    else {
      clips.current = {};
      dispatch(goHome());
    }
    return plan.action;
    // requestReportFor is defined above and stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dispatch, stopSessionMedia]);

  const downloadTranscript = useCallback(() => {
    const session = stateRef.current.session;
    if (session) downloadTextFile(`examiner-victoria-transcript-${safeDateStamp()}.txt`, buildTranscriptText(session));
  }, []);

  const downloadRecord = useCallback(() => {
    const { session, report } = stateRef.current;
    if (session) {
      downloadTextFile(`examiner-victoria-practice-record-${safeDateStamp()}.txt`, buildPracticeRecordText(session, report));
    }
  }, []);

  return {
    cancelRetake,
    retrySpeech,
    recordings: clips.current.id === state.activeTurnId ? clips.current : {},
    listening: speech.speechState,
    stopSpeech: stopCurrentAudio,
    dismissVoiceIssue: () => dispatch(patch({ voiceIssue: "" })),
    discardPending,
    downloadRecord,
    downloadTranscript,
    endSession,
    finishRetake,
    retryComparison,
    goNext,
    listen,
    loadBackendStatus,
    loadQuestionBank,
    replayQuestion,
    requestReportFor,
    resetSession,
    retryPending,
    startCall,
    startRetake,
    submitAnswer,
  };
}
