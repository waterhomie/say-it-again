import { useLayoutEffect, useRef } from "react";
import { transcriptSegments } from "../utils/feedbackView.js";
import { Icon } from "./ui.jsx";

export function MarkedText({ answer, feedback, segments = transcriptSegments(answer, feedback) }) {
  return segments.map((segment, index) => {
    if (segment.type === "del" || segment.type === "ins") {
      const removed = segment.type === "del";
      const optional = segment.category === "suggestion";
      const cue = removed ? (optional ? "Original wording" : "Remove") : (optional ? "Optional wording" : "Correction");
      const Mark = segment.type;
      return <Mark key={index} className={"mark-" + segment.type} data-kind={segment.category}>
        <span className="sr-only">{cue + " “"}</span>{segment.text}<span className="sr-only">” </span>
      </Mark>;
    }
    if (segment.type === "filler") return <em key={index} className="mark-filler">
      <span className="sr-only">Hesitation </span>{segment.text}
    </em>;
    return <span key={index}>{segment.text}</span>;
  });
}

export function TranscriptSheet({ source, pending, onRead, children }) {
  const panel = useRef(null);
  const previous = useRef(null);
  // Keep the original paragraph in place while the learner reads. The
  // final review may change the advice above it or remove the tabs.
  useLayoutEffect(() => {
    const node = panel.current;
    const start = previous.current;
    previous.current = null;
    if (!pending && !start) return;
    const paragraph = node.querySelector(".answer-copy");
    const sameWidth = start && start.width === node.offsetWidth;
    if (sameWidth && start.readingY != null) {
      // Account for any anchoring already performed by the browser.
      const dy = paragraph.getBoundingClientRect().top - start.readingY;
      if (Math.abs(dy) > 1) window.scrollBy({ top: dy, behavior: "instant" });
    }
    if (pending) {
      const entry = { top: node.offsetTop, height: node.offsetHeight, width: node.offsetWidth };
      previous.current = entry;
      function rememberReading() {
        const selection = window.getSelection();
        const selected = selection && !selection.isCollapsed && selection.containsNode(paragraph, true);
        entry.readingY = window.scrollY > 12 ? paragraph.getBoundingClientRect().top : null;
        onRead(selected || entry.readingY != null ? "Original" : null);
      }
      window.addEventListener("scroll", rememberReading, { passive: true });
      document.addEventListener("selectionchange", rememberReading);
      if (start) rememberReading();
      return () => {
        window.removeEventListener("scroll", rememberReading);
        document.removeEventListener("selectionchange", rememberReading);
      };
    }
    if (sameWidth && start.readingY == null && window.getSelection()?.isCollapsed &&
        node.animate && window.matchMedia?.("(prefers-reduced-motion: no-preference)").matches) {
      const shift = Math.max(-90, Math.min(90, start.top - node.offsetTop));
      const inset = Math.max(0, node.offsetHeight - start.height);
      if (!shift && !inset) return;
      const animation = node.animate([
        { transform: `translateY(${shift}px)`, clipPath: `inset(0 0 ${inset}px round 18px)` },
        { transform: "translateY(0)", clipPath: "inset(0 round 18px)" },
      ], { duration: 220, easing: "cubic-bezier(.2,.75,.25,1)" });
      return () => animation.cancel();
    }
  }, [pending, onRead]);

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
