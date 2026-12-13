import { SCREENS } from "../state/initialState.js";
import { questionsFor } from "../utils/sessionView.js";
import { CoachLayout } from "./CoachLayout.jsx";
import { MarkingScreen } from "./screens/MarkingScreen.jsx";
import { RetakeScreen } from "./screens/RetakeScreen.jsx";
import { ReviewScreen } from "./screens/ReviewScreen.jsx";

export function SessionWorkspace({
  state, desktop, voiceNotice, exam, editor, history, complete, retakeTurn, controller, reviewDisabled, onEnd,
}) {
  const comparing = state.screen === SCREENS.RETAKE;
  // A completed review can be read while the next Part 3 prompt is still being prepared.
  // Keep it outside turn history until the server commits the whole answer.
  const marking = state.screen === SCREENS.MARKING && state.marking;
  const preview = marking && state.busy === "sending" && marking.turn;
  const reviewing = state.screen === SCREENS.REVIEW || Boolean(preview);
  const turn = preview || (comparing ? retakeTurn : state.turns.find(item => item.id === state.activeTurnId));
  if ((reviewing || comparing) && state.trainingMode === "practice" && turn?.feedback?.coaching) {
    const question = questionsFor(preview ? [...state.turns, turn] : state.turns).find(item => item.turns.includes(turn));
    const actions = {
      complete, preparing: Boolean(preview), disabled: Boolean(state.busy) || (reviewing && reviewDisabled),
      onRetake: () => controller.startRetake(turn.id), onNext: controller.goNext,
    };
    return (
      <CoachLayout session={state.session} question={question} turn={turn} busy={state.busy} comparing={comparing} onEnd={onEnd}>
        {voiceNotice}
        {comparing ? (
          <RetakeScreen turn={turn} retake={state.retake} controller={controller} actions={actions} />
        ) : (
          <ReviewScreen turn={turn} controller={controller} actions={actions}
            continuation={question?.turns.indexOf(turn) > 0} />
        )}
      </CoachLayout>
    );
  }
  const panel = marking ? <MarkingScreen marking={marking} /> : editor || history;
  if (!desktop) return marking ? panel : <>{exam}{editor}</>;
  return (
    <div className={panel ? "desk" : "desk desk-focus"}>
      {exam}
      {panel && <aside className="desk-feedback" aria-label={marking ? "Checking answer" : editor ? "Answer editor" : "Previous answer"}>{panel}</aside>}
    </div>
  );
}
