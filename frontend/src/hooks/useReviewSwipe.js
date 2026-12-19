import { useCallback, useRef } from "react";

export function reviewSwipeStep(dx, dy, duration, desktop = false) {
  if (duration > 800 || Math.abs(dx) < 56 || Math.abs(dx) < Math.abs(dy) * 1.6) return 0;
  return (desktop ? dx < 0 : dx > 0) ? 1 : -1;
}

// Trackpads emit a series of scroll deltas, opposite to the finger motion.
// Count momentum as part of the same gesture, even as the review opens.
export function reviewWheelStep(gesture, { timeStamp, deltaX, deltaY, deltaMode, ctrlKey, metaKey }) {
  if (ctrlKey || metaKey || !deltaX || Math.abs(deltaX) < Math.abs(deltaY) * 1.6) return null;
  if (gesture.time == null || timeStamp - gesture.time > 180 || deltaX * gesture.distance < 0) {
    gesture.distance = 0;
    gesture.moved = false;
  }
  gesture.time = timeStamp;
  if (gesture.moved) return 0;
  gesture.distance += deltaX * (deltaMode === 1 ? 16 : deltaMode === 2 ? 100 : 1);
  if (Math.abs(gesture.distance) < 56) return 0;
  gesture.moved = true;
  return Math.sign(gesture.distance);
}

// Keep vertical scrolling, text editing, pinch zoom and system edge swipes native.
export function useReviewSwipe(enabled, onStep, desktop = false) {
  const start = useRef(null);
  const wheel = useRef({});
  const bindWheel = useCallback(node => {
    if (!node) return;
    const handle = event => {
      const step = reviewWheelStep(wheel.current, event);
      if (step === null) return;
      event.preventDefault();
      if (step) onStep(step);
    };
    node.addEventListener("wheel", handle, { passive: false });
    return () => node.removeEventListener("wheel", handle);
  }, [onStep]);
  if (!enabled) return {};
  const begin = (event, { clientX: x, clientY: y }) => {
    start.current = null;
    if (event.target.closest("button, textarea, input, select, a")) return;
    if (x < 24 || x > window.innerWidth - 24) return;
    start.current = { x, y, time: event.timeStamp };
  };
  const end = (event, { clientX, clientY }) => {
    const origin = start.current;
    start.current = null;
    const editorSelection = desktop && document.activeElement?.tagName === "TEXTAREA";
    if (!origin || (!editorSelection && window.getSelection()?.type === "Range")) return;
    const step = reviewSwipeStep(clientX - origin.x, clientY - origin.y, event.timeStamp - origin.time, desktop);
    if (step) onStep(step);
  };
  const mouse = desktop ? {
    ref: bindWheel,
    onMouseDown(event) {
      if (event.button === 0) begin(event, event);
      else start.current = null;
    },
    onMouseUp(event) { end(event, event); },
  } : {};
  return {
    ...mouse,
    onTouchStart(event) {
      if (event.touches.length === 1) begin(event, event.touches[0]);
      else start.current = null;
    },
    onTouchCancel() { start.current = null; },
    onTouchEnd(event) {
      if (!event.touches.length) end(event, event.changedTouches[0]);
      else start.current = null;
    },
  };
}
