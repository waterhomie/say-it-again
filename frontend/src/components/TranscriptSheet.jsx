import { useLayoutEffect, useRef } from "react";
import { transcriptSegments } from "../utils/feedbackView.js";
import { Icon } from "./ui.jsx";

export function MarkedText({ answer, feedback, segments = transcriptSegments(answer, feedback) }) {
  return segments.map((segment, index) => {
    if (segment.type === "del") return <del key={index} className="mark-del" data-kind={segment.category}>{segment.text}</del>;
    if (segment.type === "ins") return <ins key={index} className="mark-ins" data-kind={segment.category}>{segment.text}</ins>;
    if (segment.type === "filler") return <em key={index} className="mark-filler">{segment.text}</em>;
    return <span key={index}>{segment.text}</span>;
  });
}

export function TranscriptSheet({ source, pending, children }) {
  const panel = useRef(null);
  const previous = useRef(null);
  // Only measure at the hand-off: advice appears above the answer on a
  // phone, while the same card grows to match the advice column on desktop.
  useLayoutEffect(() => {
    const node = panel.current;
    const start = previous.current;
    previous.current = null;
    if (!node.animate || !window.matchMedia?.("(prefers-reduced-motion: no-preference)").matches) return;
    if (pending) {
      previous.current = { top: node.offsetTop, height: node.offsetHeight, width: node.offsetWidth };
    } else if (start && start.width === node.offsetWidth) {
      const shift = Math.max(-90, Math.min(90, start.top - node.offsetTop));
      const inset = Math.max(0, node.offsetHeight - start.height);
      const animation = node.animate([
        { transform: `translateY(${shift}px)`, clipPath: `inset(0 0 ${inset}px round 18px)` },
        { transform: "translateY(0)", clipPath: "inset(0 round 18px)" },
      ], { duration: 220, easing: "cubic-bezier(.2,.75,.25,1)" });
      return () => animation.cancel();
    }
  }, [pending]);

  return (
    <section ref={panel} className="panel transcript" aria-label="Your answer" data-testid="transcript-sheet">
      <div className="flex">
        <h2>Your answer</h2>
        <span className="tag"><Icon name={source === "audio" ? "mic" : "keyboard"} size={15} />
          {source === "audio" ? "Spoken" : "Typed"}
        </span>
      </div>
      {children}
    </section>
  );
}
