import { useCallback, useEffect, useRef, useState } from "react";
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
import { ERROR_KINDS, answerRetryKind, friendlyError, connectionErrorKind } from "../utils/errors.js";
import { safeDateStamp } from "../utils/format.js";
import { saveMemo } from "../utils/memo.js";
import { parseReport } from "../utils/reportView.js";
import { createRecapRequest } from "../utils/recapRequest.js";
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
    // The recording can be replayed while Clara is checking, without uploading it again.
    clips.current = current.trainingMode === "practice" && source === "audio"
      ? { id: marking.id, first: getRecording() } : {};
    dispatch(answerSending(marking));
    try {
      const data = await sendAnswer({ session, answer: cleaned, source, duration }, (feedback, partial) => {
        const turn = { id: marking.id, question, phase: session.phase, answer: cleaned, source, duration, feedback };
        dispatch(patch({ marking: { ...marking, turn, partial } }));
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
      const retryKind = answerRetryKind(err);
      sendTelemetryEvent("answer-error", { source, phase: session.phase, status: err?.status, kind: retryKind || ERROR_KINDS.GENERIC });
      dispatch(answerFailed(
        {
          kind: retryKind || ERROR_KINDS.GENERIC,
          message: friendlyError(err, "Clara couldn't reply."),
        },
        retryKind ? { answer: cleaned, source, duration } : null,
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
    if (submitting.current || current.marking) return;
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
    if ([SCREENS.MARKING, SCREENS.REVIEW, SCREENS.RETAKE, SCREENS.RECAP].includes(state.screen) && lastListen.current) listen(lastListen.current);
    else replayQuestion();
  };

  const startRetake = useCallback((turnId) => {
    if (submitting.current || stateRef.current.marking) return;
    stopCurrentAudio();
    lastListen.current = "";
    dispatch(patch({ voiceIssue: "" }));
    dispatch(retakeStarted(turnId));
  }, [dispatch, stopCurrentAudio]);

  // A learner can move on before the comparison is ready. Cancel only when
  // its turn leaves the session, or the component unmounts.
  const comparisons = useRef(new Map());
  useEffect(() => {
    for (const [id, request] of comparisons.current) {
      if (!state.turns.some(turn => turn.retakes?.some(item => item.comparisonId === id))) {
        request.abort();
        comparisons.current.delete(id);
      }
    }
  }, [state.turns]);
  useEffect(() => {
    const requests = comparisons.current;
    return () => {
      requests.forEach(request => request.abort());
      requests.clear();
    };
  }, []);

  const runComparison = useCallback(async (id, payload) => {
    if (comparisons.current.has(id)) return;
    const request = new AbortController();
    comparisons.current.set(id, request);
    try {
      const result = await compareAnswers(payload, request.signal);
      if (!request.signal.aborted) dispatch(retakeComparison(id, "ready", result));
    } catch {
      if (!request.signal.aborted) dispatch(retakeComparison(id, "failed"));
    } finally {
      comparisons.current.delete(id);
    }
  }, [dispatch]);

  const finishRetake = useCallback((text, duration, source) => {
    const { retake, turns, trainingMode } = stateRef.current;
    if (!retake || retake.text) return;
    const turn = turns.find(item => item.id === retake.turnId);
    const payload = retakePayload(trainingMode, turn, text);
    const id = payload ? newTurnId() : null;
    clips.current = { ...clips.current, id: retake.turnId, second: source === "audio" ? getRecording() : null };
    dispatch(retakeDone(retake.turnId, text, duration, source, id));
    if (!id) return;
    // The comparison only uses text and this question's first answer and fix.
    const previous = turn.retakes?.find(item => item.text === text && item.comparisonStatus === "ready" && item.comparison);
    if (previous) dispatch(retakeComparison(id, "ready", previous.comparison));
    else void runComparison(id, payload);
  }, [dispatch, getRecording, runComparison]);

  const retryComparison = useCallback(() => {
    const { retake, turns, trainingMode } = stateRef.current;
    if (!retake?.comparisonId || comparisons.current.has(retake.comparisonId)) return;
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

  const [reports] = useState(() => createRecapRequest(buildReport));
  function requestReportFor(session, returnScreen = null) {
    if (!session) return;
    stopCurrentAudio();
    dispatch(patch({ voiceIssue: "" }));
    dispatch(reportRequested());
    reports.show(session, (report, error) => {
      if (!report) {
        dispatch(reportFailed({
          kind: ERROR_KINDS.REPORT,
          message: friendlyError(error, "We couldn't make your recap."),
        }, returnScreen));
        return;
      }
      clips.current = {};
      dispatch(reportSucceeded(report));
      const parsed = parseReport(report);
      if (parsed.reminder) saveMemo(MEMO_KEY, parsed.reminder);
    });
  }

  const stopSessionMedia = useCallback(() => {
    lastListen.current = "";
    stopCurrentAudio();
    clearPendingSpeech();
    recordingReset?.();
  }, [clearPendingSpeech, recordingReset, stopCurrentAudio]);

  const resetSession = useCallback((onSavedReport) => {
    if (onSavedReport) reports.leave(onSavedReport);
    stopSessionMedia();
    clips.current = {};
    dispatch(goHome());
  }, [dispatch, reports, stopSessionMedia]);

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
    const { session, report, turns } = stateRef.current;
    if (session) {
      downloadTextFile(`examiner-victoria-practice-record-${safeDateStamp()}.txt`, buildPracticeRecordText(session, report, turns));
    }
  }, []);

  return {
    cancelRetake,
    retrySpeech,
    recordings: clips.current.id === (state.marking?.id || state.activeTurnId) ? clips.current : {},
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
    reportStartedAt: reports.startedAt,
    resetSession,
    retryPending,
    startCall,
    startRetake,
    submitAnswer,
  };
}
