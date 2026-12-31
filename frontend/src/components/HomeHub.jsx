import { useRef, useState } from "react";
import { CoachWorkspace } from "../coach/CoachWorkspace.jsx";
import { HomeHeader } from "./SessionModeTabs.jsx";
import { HomeScreen } from "./screens/HomeScreen.jsx";

// Keep the actual mode buttons mounted, including focus and any in-flight
// indicator movement. Only the visible workspace owns a session or audio.
export function HomeHub({ coach, onOpenSettings, notice, ...exam }) {
  const [sheet, setSheet] = useState("");
  const [workspace, setWorkspace] = useState(null);
  const artwork = useRef(null);
  const mode = coach.open ? "coach" : exam.state.trainingMode;
  const history = coach.open || exam.resume || exam.memo?.text;
  const showMenu = coach.open ? workspace?.setSheet : setSheet;
  return (
    <>
      {(!coach.open || !workspace || workspace.screen === "home") && (
        <div className="coach home-nav">
          <HomeHeader mode={mode} onCoach={coach.chooseCoach}
            onExam={value => coach.open ? coach.chooseExam(value) : exam.onChange({ trainingMode: value })}
            onHistory={history ? () => showMenu?.("history") : null}
            onSettings={coach.open ? () => showMenu?.("settings") : onOpenSettings} />
          {!coach.open && notice}
        </div>
      )}
      {coach.open
        ? <CoachWorkspace register={setWorkspace} artwork={artwork} />
        : <HomeScreen {...exam} sheet={sheet} setSheet={setSheet} artwork={artwork} />}
    </>
  );
}
