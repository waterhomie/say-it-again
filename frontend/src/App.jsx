import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { DESKTOP_QUERY, MEMO_KEY, PART2_MAX_SECONDS } from "./config/appConfig.js";
import { useAnswerRecording } from "./hooks/useAnswerRecording.js";
import {
  useFrontendErrorTelemetry,
  useHoldToTalk,
  useMediaQuery,
  useOnlineStatus,
  usePrepCountdown,
  useVisibleViewport,
} from "./hooks/useBrowserEffects.js";
import { useExamController } from "./hooks/useExamController.js";
import { useReviewHistory } from "./hooks/useReviewHistory.js";
import { useSessionSnapshot } from "./hooks/useSessionSnapshot.js";
import { useSpeechPlayback } from "./hooks/useSpeechPlayback.js";
import { cueCardShown, patch, restored, setError } from "./state/actions.js";
import { appReducer } from "./state/appReducer.js";
import { initialState, SCREENS } from "./state/initialState.js";
import { ErrorCard, VoiceBanner } from "./components/ErrorCard.jsx";
import { SaveNotice } from "./components/SaveNotice.jsx";
import { EndSheet, SettingsSheet, TypeSheet } from "./components/Sheets.jsx";
import { CallScreen } from "./components/screens/CallScreen.jsx";
import { ExamScreen } from "./components/screens/ExamScreen.jsx";
import { HomeHub } from "./components/HomeHub.jsx";
import { useCoachMode } from "./coach/useCoachMode.js";
import { SessionWorkspace } from "./components/SessionWorkspace.jsx";
import { RecapScreen } from "./components/screens/RecapScreen.jsx";
import { ReadOnlyReviewSheet } from "./components/screens/ReviewScreen.jsx";
import { loadMemo } from "./utils/memo.js";
import { parseReport } from "./utils/reportView.js";
import { getPageEnvironment } from "./utils/runtimeDiagnostics.js";
import { ERROR_KINDS } from "./utils/errors.js";
import { buildSessionSnapshot, hasSavedWork } from "./utils/sessionStorage.js";
import { displayQuestion, isSessionComplete } from "./utils/sessionView.js";
import { endSessionPlan } from "./utils/endSession.js";

const SESSION_SCREENS = new Set([SCREENS.EXAM, SCREENS.MARKING, SCREENS.REVIEW, SCREENS.RETAKE]);

export default function App() {
  const [state, dispatch] = useReducer(appReducer, initialState);
  const [memo, setMemo] = useState(() => loadMemo(MEMO_KEY));
  const [resume, setResume, storage] = useSessionSnapshot(state);
  const desktop = useMediaQuery(DESKTOP_QUERY);
  const online = useOnlineStatus();
  const environment = useMemo(() => getPageEnvironment(), []);
  const mock = state.trainingMode === "mock";
  const captionsOn = !mock && (state.captions ?? true);
  const controllerRef = useRef(null);

  useFrontendErrorTelemetry();
  useVisibleViewport();

  const speech = useSpeechPlayback({
    audioEnabled: state.audioEnabled,
    onErrorChange: useCallback((message) => dispatch(patch({ voiceIssue: message || "" })), []),
  });

  const coach = useCoachMode(speech.stopCurrentAudio, trainingMode => dispatch(patch({ trainingMode })));

  const onTranscribed = useCallback(async (text, duration) => {
    if (state.retake && !state.retake.text) {
      controllerRef.current?.finishRetake(text, duration, "audio");
      return;
    }
    await controllerRef.current?.submitAnswer(text, "audio", duration);
  }, [state.retake]);

  const onRecordingError = useCallback((recovery) => {
    dispatch(setError({ kind: recovery.kind, message: recovery.message, canRetry: recovery.canRetry }));
  }, []);

  const retakeTurn = state.turns.find((turn) => turn.id === state.retake?.turnId);
  const recordingPhase = retakeTurn?.phase ?? state.session?.phase;
  const recorder = useAnswerRecording({
    session: state.session,
    retakeTurnId: state.retake?.turnId,
    onTranscribed,
    onError: onRecordingError,
    maxSeconds: recordingPhase === "part2_long" ? PART2_MAX_SECONDS : 0,
  });

  const controller = useExamController({ state, dispatch, speech, recordingReset: recorder.resetRecording, getRecording: recorder.getRecording });
  controllerRef.current = controller;

  usePrepCountdown(
    state.prepEndsAt,
    useCallback((value) => dispatch(patch({ prepEndsAt: value })), []),
    useCallback((value) => dispatch(patch({ clockTick: value })), []),
  );

  // Refresh the "From last time" memo whenever we land on Home.
  useEffect(() => {
    if (state.screen === SCREENS.HOME) setMemo(loadMemo(MEMO_KEY));
  }, [state.screen]);

  const examsLoaded = useRef(false);
  useEffect(() => {
    if (coach.open || examsLoaded.current) return;
    examsLoaded.current = true;
    void controller.loadBackendStatus();
  }, [coach.open, controller.loadBackendStatus]);

  // Offline: auto-retry the saved answer when the connection comes back.
  useEffect(() => {
    if (!online) return;
    if (state.pendingAnswer && state.busy !== "sending" && state.error?.kind === ERROR_KINDS.OFFLINE) controller.retryPending();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [online]);

  const clearError = useCallback(() => dispatch(setError(null)), []);
  const openSheet = useCallback((sheet) => dispatch(patch({ sheet })), []);
  const closeSheet = useCallback(() => dispatch(patch({ sheet: "" })), []);

  const startMic = useCallback(async () => {
    speech.stopCurrentAudio();
    dispatch(patch({ voiceIssue: "" }));
    clearError();
    await recorder.start();
  }, [clearError, recorder, speech]);

  const toggleMic = useCallback(() => {
    if (recorder.starting || recorder.recording) void recorder.stop();
    else void startMic();
  }, [recorder, startMic]);

  const onCueCardShown = useCallback(() => dispatch(cueCardShown()), []);
  const startPart2 = useCallback(() => {
    dispatch(patch({ part2Started: true, prepEndsAt: null }));
    void startMic();
  }, [startMic]);

  const sendTyped = useCallback((text) => {
    closeSheet();
    if (state.retake && !state.retake.text) controller.finishRetake(text, null, "text");
    else void controller.submitAnswer(text, "text", null);
  }, [closeSheet, controller, state.retake]);

  const inExam = SESSION_SCREENS.has(state.screen) && Boolean(state.session);
  const { swipe, progress, review } = useReviewHistory(state, recorder, desktop);
  useHoldToTalk({
    enabled: desktop && state.screen === SCREENS.EXAM && inExam && (!isSessionComplete(state.session) || Boolean(state.retake))
      && !review && !state.sheet && !state.error && state.busy !== "sending",
    onPress: () => {
      if (!recorder.starting && !recorder.recording && !recorder.transcribing) {
        if (!state.retake && state.session?.phase === "part2_long") dispatch(patch({ part2Started: true, prepEndsAt: null }));
        void startMic();
        return true;
      }
      return false;
    },
    onRelease: recorder.stop,
  });

  const complete = isSessionComplete(state.session);
  const endPlan = endSessionPlan(state.trainingMode, state.session);

  const goHome = useCallback(() => {
    if (state.session && (!state.report || parseReport(state.report).statisticsOnly)) {
      setResume(buildSessionSnapshot(state));
    } else {
      storage.discard();
    }
    controller.resetSession(state.reportStatus === "loading" ? (report) => {
      setResume(saved => saved?.session === state.session ? { ...saved, report: report || saved.report } : saved);
    } : null);
  }, [controller, state, setResume, storage]);

  const confirmEnd = useCallback((options) => {
    if (controller.endSession(options) === "home") {
      const keep = !endPlan.answerCount && hasSavedWork(resume) ? resume.previous || resume : null;
      storage.discard(keep);
    }
  }, [controller, endPlan.answerCount, resume, storage]);

  const notice = storage.issue && <SaveNotice storage={storage} snapshot={state.session ? state : resume} />;
  const typeEditor = state.sheet === "type" ? (
    <TypeSheet
      notice={notice}
      question={retakeTurn && !state.retake?.text ? retakeTurn.question : displayQuestion(state.session)}
      text={state.draftText}
      onTextChange={(draftText) => dispatch(patch({ draftText }))}
      onSend={sendTyped}
      onClose={closeSheet}
      inline={desktop}
      reviewing={Boolean(review)}
      swipe={swipe}
    />
  ) : null;
  const voiceNotice = (
    <>
      {!typeEditor && notice}
      <VoiceBanner message={state.voiceIssue} onRetry={controller.retrySpeech} onDismiss={controller.dismissVoiceIssue} />
    </>
  );
  const exam = (
    <ExamScreen
      state={{ ...state, retake: state.retake && !state.retake.text ? state.retake : null }}
      recorder={recorder}
      speechState={speech.speechState}
      voiceNotice={voiceNotice}
      captionsOn={captionsOn}
      desktop={desktop}
      typing={desktop && Boolean(typeEditor)}
      onToggleMic={toggleMic}
      onReplay={controller.replayQuestion}
      onType={() => openSheet("type")}
      onOpenSettings={() => openSheet("settings")}
      onStartPart2={startPart2}
      onCueCardShown={onCueCardShown}
      onCancelRetake={controller.cancelRetake}
      swipe={desktop ? undefined : swipe}
      {...progress}
    />
  );

  // Only the local setup screens share a card. Never defer the call, mic or
  // network dispatches, even when the browser supports view transitions.
  function showSetup(screen) {
    const update = () => dispatch(patch({ screen, error: null }));
    if (!document.startViewTransition || !window.matchMedia?.("(prefers-reduced-motion: no-preference)").matches) {
      update();
      return;
    }
    document.startViewTransition(() => flushSync(update));
  }

  let content;
  if (state.screen === SCREENS.HOME || (!state.session && state.screen !== SCREENS.CALL)) {
    content = (
      <HomeHub
        coach={coach}
        notice={notice}
        state={state}
        memo={memo}
        resume={resume}
        waiting={controller.reportStartedAt(resume?.session) != null}
        onRetryBank={controller.loadQuestionBank}
        onChange={(values) => dispatch(patch(values))}
        onStart={() => showSetup(SCREENS.CALL)}
        onResume={() => {
          dispatch(restored(resume));
          if (resume.atRecap && (!resume.report || controller.reportStartedAt(resume.session) != null)) {
            controller.requestReportFor(resume.session);
          }
          setResume(resume.previous || null);
        }}
        onOpenSettings={() => openSheet("settings")}
      />
    );
    if (coach.open) return <div className="coach-space">{content}</div>;
  } else if (state.screen === SCREENS.CALL) {
    content = (
      <CallScreen
        desktop={desktop}
        state={state}
        onCall={controller.startCall}
        onBack={() => showSetup(SCREENS.HOME)}
        onVoiceChange={(audioEnabled) => dispatch(patch({ audioEnabled }))}
      />
    );
  } else if (state.screen === SCREENS.RECAP) {
    content = (
      <RecapScreen
        startedAt={controller.reportStartedAt(state.session)}
        desktop={desktop}
        state={state}
        onRetry={() => controller.requestReportFor(state.session)}
        onHome={goHome}
        onDownload={controller.downloadRecord}
        voiceNotice={voiceNotice}
        onListen={controller.listen}
      />
    );
  } else {
    content = (
      <SessionWorkspace
        voiceNotice={voiceNotice}
        state={state} desktop={desktop} exam={exam} editor={typeEditor} swipe={swipe} complete={complete}
        controller={controller} reviewDisabled={progress.reviewDisabled}
        onEnd={() => openSheet("end")}
      />
    );
  }

  const showErrorCard = Boolean(state.error) && state.screen !== SCREENS.CALL && state.screen !== SCREENS.RECAP;
  const incomplete = state.error?.kind === ERROR_KINDS.INCOMPLETE_TRANSCRIPT;
  const previewText = mock ? "" : incomplete ? recorder.candidateText : state.pendingAnswer?.answer;

  return (
    <div className={`app${desktop ? " is-desktop" : ""}`}>
      {content}

      {review && <ReadOnlyReviewSheet {...review} />}

      {showErrorCard ? (
        <ErrorCard
          error={state.error}
          onRetryReport={() => controller.requestReportFor(state.session, state.screen)}
          isWeChat={environment.isWeChat}
          playbackUrl={recorder.lastRecordingUrl}
          canRetryAudio={recorder.canRetry}
          previewText={previewText}
          onConfirmTranscript={() => {
            clearError();
            void recorder.confirmTranscript();
          }}
          hasPending={Boolean(state.pendingAnswer)}
          onRecordAgain={() => void startMic()}
          onType={() => {
            clearError();
            if (incomplete && !state.draftText && previewText) {
              dispatch(patch({ draftText: previewText }));
            }
            openSheet("type");
          }}
          onRetryAudio={() => {
            clearError();
            void recorder.retryLast();
          }}
          onRetryPending={controller.retryPending}
          onDiscard={() => {
            controller.discardPending();
            recorder.resetRecording();
          }}
          onDismiss={clearError}
        />
      ) : null}

      {state.sheet === "settings" ? (
        <SettingsSheet
          state={state}
          captionsOn={captionsOn}
          inSession={Boolean(state.session)}
          onChange={(values) => dispatch(patch(values))}
          onClose={closeSheet}
          onEnd={() => openSheet("end")}
          onDownload={controller.downloadTranscript}
        />
      ) : null}
      {state.sheet === "end" ? (
        <EndSheet
          trainingMode={state.trainingMode}
          answerCount={endPlan.answerCount}
          totalQuestions={endPlan.totalQuestions}
          onConfirm={confirmEnd}
          onClose={closeSheet}
        />
      ) : null}
    </div>
  );
}
