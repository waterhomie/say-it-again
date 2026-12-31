import { useCallback, useLayoutEffect, useRef } from "react";

export function reviewSwipeStep(dx, dy, duration, desktop = false) {
  if (duration > 800 || Math.abs(dx) < 56 || Math.abs(dx) < Math.abs(dy) * 1.6) return 0;
  return (desktop ? dx < 0 : dx > 0) ? 1 : -1;
}

// A little resistance before release, only toward an available answer.
// The gesture never moves the input, scroll position or actual session.
export function reviewDragOffset(dx, dy, desktop, offset, total) {
  if (Math.abs(dx) < 8 || Math.abs(dx) < Math.abs(dy) * 1.6) return 0;
  const older = desktop ? dx < 0 : dx > 0;
  if (older ? offset >= total : offset <= 0) return 0;
  return Math.round(26 * Math.tanh(dx / 112));
}

function release(start, settle = false) {
  const gesture = start.current;
  start.current = null;
  if (gesture?.shift) {
    const { surface, shift } = gesture;
    surface.style.removeProperty("translate");
    if (settle && surface.isConnected && window.matchMedia?.("(prefers-reduced-motion: no-preference)").matches) {
      surface.animate?.([{ translate: shift + "px 0" }, { translate: "0 0" }],
        { duration: 160, easing: "cubic-bezier(.2,.75,.25,1)" });
    }
  }
  return gesture;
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
export function useReviewSwipe(enabled, onStep, desktop, offset, total) {
  const start = useRef(null);
  const wheel = useRef({});
  useLayoutEffect(() => () => { release(start); }, [enabled, desktop, offset, total]);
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
    release(start);
    if (event.target.closest("button, textarea, input, select, a")) return;
    if (x < 24 || x > window.innerWidth - 24) return;
    const surface = window.matchMedia?.("(prefers-reduced-motion: no-preference)").matches
      ? event.currentTarget.querySelector(".history-review-scroll, .exam-body, .type-question") : null;
    start.current = { x, y, time: event.timeStamp, surface };
  };
  const move = (event, { clientX, clientY }) => {
    const origin = start.current;
    if (!origin) return;
    const dx = clientX - origin.x;
    const dy = clientY - origin.y;
    if (event.timeStamp - origin.time > 800 || (Math.abs(dy) > 12 && Math.abs(dy) > Math.abs(dx))) {
      release(start, true);
      return;
    }
    // Vertical scrolling cancels a swipe even with motion disabled.
    if (!origin.surface) return;
    const shift = reviewDragOffset(dx, dy, desktop, offset, total);
    if (shift === (origin.shift || 0)) return;
    origin.surface.style.translate = shift ? shift + "px 0" : "";
    origin.shift = shift;
  };
  const end = (event, { clientX, clientY }) => {
    const origin = release(start, true);
    const editorSelection = document.activeElement?.tagName === "TEXTAREA";
    if (!origin || (!editorSelection && window.getSelection()?.type === "Range")) return;
    const step = reviewSwipeStep(clientX - origin.x, clientY - origin.y, event.timeStamp - origin.time, desktop);
    if (step) onStep(step);
  };
  const mouse = desktop ? {
    ref: bindWheel,
    onMouseDown(event) {
      if (event.button === 0) begin(event, event);
      else release(start);
    },
    onMouseMove(event) { if (start.current && event.buttons === 1) move(event, event); },
    onMouseLeave() { release(start, true); },
    onMouseUp(event) { end(event, event); },
  } : {};
  return {
    ...mouse,
    onTouchStart(event) {
      if (event.touches.length === 1) begin(event, event.touches[0]);
      else release(start, true);
    },
    onTouchMove(event) {
      if (event.touches.length === 1) move(event, event.touches[0]);
      else release(start, true);
    },
    onTouchCancel() { release(start, true); },
    onTouchEnd(event) {
      if (!event.touches.length) end(event, event.changedTouches[0]);
      else release(start, true);
    },
  };
}
