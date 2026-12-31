import { TRAINING_MODES } from "../config/appConfig.js";
import { Logo } from "./CoachLayout.jsx";
import { Icon } from "./ui.jsx";

// Coach always opens its own workspace, outside the exam reducer.
export const coachEnabled = import.meta.env?.VITE_COACH_ENABLED !== "false";
// The local V5 launcher also checks the built bundle for the literal Coach ID.
const modes = coachEnabled
  ? [...TRAINING_MODES, { value: "coach", label: "Coach", icon: "discuss", testId: "mode-coach" }]
  : TRAINING_MODES;

export function SessionModeTabs({ mode, onExam, onCoach }) {
  return (
    <div className="mode-switch" role="group" aria-label="Mode"
      style={{ "--mode-count": modes.length, "--active-mode": modes.findIndex(item => item.value === mode) }}>
      {modes.map(({ value, label, icon, testId }) => (
        <button key={value} aria-pressed={mode === value} data-testid={testId}
          onClick={() => {
            if (value === mode) return;
            if (value === "coach") onCoach();
            else onExam(value);
          }}>
          <Icon name={icon} size={19} strokeWidth={1.85} />{label}
        </button>
      ))}
    </div>
  );
}

export function HomeHeader({ mode, onExam, onCoach, onHistory, onSettings }) {
  return (
    <header className="mast home-mast">
      <div className="shell">
        <div className="brand"><Logo /><span className="product">IELTS Speaking</span></div>
        <SessionModeTabs mode={mode} onExam={onExam} onCoach={onCoach} />
        <div className="utilities">
          {onHistory && (
            <button className="link" aria-label="History" onClick={onHistory}>
              <Icon name="history" size={20} /><span>History</span>
            </button>
          )}
          <button className="round" aria-label="Settings" data-testid="open-settings" onClick={onSettings}>
            <Icon name="settings" size={21} strokeWidth={1.8} />
          </button>
        </div>
      </div>
    </header>
  );
}
