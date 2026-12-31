import { useRef } from "react";
import { ERROR_KINDS } from "../utils/errors.js";
import { Icon, Modal } from "./ui.jsx";

export function ErrorCard({ error, isWeChat, playbackUrl, canRetryAudio, hasPending, previewText,
  onConfirmTranscript, onRetryReport, onRetryAudio, onRecordAgain, onType, onRetryPending, onDiscard, onDismiss }) {
  const audioRef = useRef(null);
  if (!error) return null;

  const playBack = () => {
    if (!playbackUrl) return;
    if (!audioRef.current) audioRef.current = new Audio();
    audioRef.current.src = playbackUrl;
    void audioRef.current.play().catch(() => {});
  };

  let tone = "rose";
  let title = "Something went wrong";
  let body = error.message;
  let actions = [];

  const incomplete = error.kind === ERROR_KINDS.INCOMPLETE_TRANSCRIPT;
  if (incomplete) {
    tone = "amber";
    title = "Did we miss something?";
    body = "The transcript seems short. Your recording is still here and hasn’t been marked.";
    actions = [
      { label: "Retry transcription", main: true, onClick: onRetryAudio },
      ...(previewText ? [{ label: "Use this transcript", onClick: onConfirmTranscript }] : []),
      { label: "Record again", onClick: onRecordAgain },
      { label: "Type instead", onClick: onType },
    ];
  } else if (error.kind === ERROR_KINDS.REPORT) {
    title = "Couldn't make your recap";
    body = "Your answers are still here. Try again or return to your session.";
    actions = [
      { label: "Retry recap", main: true, onClick: onRetryReport },
      { label: "Back to session", onClick: onDismiss },
    ];
  } else if (error.kind === ERROR_KINDS.MIC) {
    title = "Microphone access needed";
    body = isWeChat
      ? null
      : "Allow the microphone for this site in your browser settings, then try again.";
    actions = [
      { label: "Retry", main: true, onClick: onRecordAgain },
      { label: "Type instead", onClick: onType },
    ];
  } else if (error.kind === ERROR_KINDS.SILENT) {
    tone = "amber";
    title = "We couldn't hear anything";
    body = "Check that your microphone isn't muted, and speak a little closer.";
    actions = [
      { label: "Record again", main: true, onClick: onRecordAgain },
      playbackUrl ? { label: "Play it back", onClick: playBack } : { label: "Type instead", onClick: onType },
    ];
  } else if (error.kind === ERROR_KINDS.RATE_LIMIT && (hasPending || canRetryAudio)) {
    tone = "neutral";
    title = "Please wait a moment";
    body = hasPending ? "Your answer is still here. Try sending it again shortly."
      : "Your recording is still on this page. Try sending it again shortly.";
    actions = [
      { label: "Try again", main: true, onClick: hasPending ? onRetryPending : onRetryAudio },
      hasPending ? { label: "Discard", onClick: onDiscard } : { label: "Record again", onClick: onRecordAgain },
    ];
  } else if (error.kind === ERROR_KINDS.SUBMISSION_INTERRUPTED) {
    title = "Your answer is still here";
    body = error.message
      ? "Clara couldn't finish checking your answer. You can send it again."
      : "The page refreshed before the review was ready. You can send your answer again.";
    actions = [
      { label: "Send again", main: true, onClick: onRetryPending },
      { label: "Discard", onClick: onDiscard },
    ];
  } else if ([ERROR_KINDS.OFFLINE, ERROR_KINDS.TIMEOUT, ERROR_KINDS.CONNECTION].includes(error.kind)) {
    tone = "neutral";
    const offline = error.kind === ERROR_KINDS.OFFLINE;
    title = offline ? "You're offline" : error.kind === ERROR_KINDS.TIMEOUT ? "The request timed out" : "Can't reach Clara";
    if (hasPending) {
      body = offline ? "Your answer is still here. We'll retry when you're back online."
        : "Your answer is still here. You can send it again.";
    } else if (canRetryAudio) {
      body = "Your recording is still here. Try sending it again.";
    }
    actions = hasPending
      ? [{ label: "Retry now", main: true, onClick: onRetryPending }, { label: "Discard", onClick: onDiscard }]
      : canRetryAudio
        ? [{ label: "Retry now", main: true, onClick: onRetryAudio }, { label: "Record again", onClick: onRecordAgain }]
        : [{ label: "OK", main: true, onClick: onDismiss }];
  } else {
    actions = canRetryAudio
      ? [{ label: "Retry", main: true, onClick: onRetryAudio }, { label: "Record again", onClick: onRecordAgain }]
      : [{ label: "OK", main: true, onClick: onDismiss }, { label: "Type instead", onClick: onType }];
  }

  return (
    <Modal role="alertdialog" labelledBy="error-title">
      <section className={`error-card tone-${tone}`} data-testid={`error-${error.kind || "generic"}`}>
        <span className="error-icon" aria-hidden="true">
          <Icon name={error.kind === ERROR_KINDS.OFFLINE ? "offline" : error.kind === ERROR_KINDS.MIC || incomplete ? "mic" : "close"} size={20} />
        </span>
        <h2 id="error-title">{title}</h2>
        {body ? <p>{body}</p> : null}
        {previewText && <p className="transcript-preview" data-testid="transcript-preview">{previewText}</p>}
        {incomplete && playbackUrl && <audio ref={audioRef} aria-label="Your recording" controls preload="metadata" src={playbackUrl} />}
        {error.kind === ERROR_KINDS.MIC && isWeChat ? (
          <ol className="wechat-steps">
            <li>Tap <b>···</b> at the top right</li>
            <li>Open <b>设置</b> (Settings)</li>
            <li>Turn on <b>麦克风</b> (Microphone)</li>
          </ol>
        ) : null}
        <div className={incomplete ? "error-actions check-transcript" : "error-actions"}>
          {actions.map((action) => (
            <button key={action.label} type="button" className={`btn ${action.main ? "main" : "ghost"}`} onClick={() => {
              if (action.onClick !== playBack) audioRef.current?.pause();
              action.onClick();
            }}>
              {action.label}
            </button>
          ))}
        </div>
      </section>
    </Modal>
  );
}

// Non-blocking: Clara's voice failed but the question is on screen.
export function VoiceBanner({ message, onRetry, onDismiss }) {
  if (!message) return null;
  return (
    <div className="voice-banner" role="status" data-testid="voice-banner">
      <Icon name="speaker" size={16} />
      <span>
        <b>Clara can't speak right now</b>
        <small>You can keep practising without audio.</small>
      </span>
      <button type="button" onClick={onRetry}>Try again</button>
      <button type="button" onClick={onDismiss} aria-label="Dismiss"><Icon name="close" size={14} /></button>
    </div>
  );
}
