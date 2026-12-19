import { reviewForWorkspace } from "../utils/feedbackView.js";
import { questionsFor } from "../utils/sessionView.js";
import { CoachLayout } from "./CoachLayout.jsx";
import { RetakeScreen } from "./screens/RetakeScreen.jsx";
import { ReviewScreen } from "./screens/ReviewScreen.jsx";

export function SessionWorkspace({
  state, desktop, voiceNotice, exam, editor, swipe, complete, controller, reviewDisabled, onEnd,
}) {
  const review = reviewForWorkspace(state);
  if (review) {
    const { turn, checking = false, preparing = false, comparing = false } = review;
    const visible = checking || preparing ? [...state.turns, turn] : state.turns;
    const question = questionsFor(visible).find(item => item.turns.includes(turn));
    const actions = {
      complete, preparing, disabled: Boolean(state.busy) || (!comparing && reviewDisabled),
      onRetake: () => controller.startRetake(turn.id), onNext: controller.goNext,
    };
    return (
      <CoachLayout session={state.session} question={question} turn={turn} busy={state.busy}
        checking={checking} comparing={comparing} onEnd={onEnd}>
        {voiceNotice}
        {comparing ? (
          <RetakeScreen turn={turn} retake={state.retake} controller={controller} actions={actions} />
        ) : (
          <ReviewScreen turn={turn} controller={controller} actions={actions} checking={checking} interrupted={Boolean(state.pendingAnswer)}
            continuation={question?.turns.indexOf(turn) > 0} />
        )}
      </CoachLayout>
    );
  }
  if (!desktop) return <>{exam}{editor}</>;
  return (
    <div className={editor ? "desk" : "desk desk-focus"} {...swipe}>
      {exam}
      {editor && <aside className="desk-feedback" aria-label="Answer editor">{editor}</aside>}
    </div>
  );
}
