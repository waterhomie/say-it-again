import { useCallback, useLayoutEffect, useRef } from "react";
import { sendTelemetryEvent } from "../api.js";
import { answerVersions, reviewForWorkspace } from "../utils/feedbackView.js";
import { usePagehideCleanup } from "./useBrowserEffects.js";

// Time the review actually committed by React, including streamed previews.
// The receipt key and all text stay out of the measurements.
export function useAnswerMetrics(state) {
  const active = useRef(null);
  usePagehideCleanup(() => active.current?.fail("cancelled"));
  useLayoutEffect(() => {
    const run = active.current;
    if (!run) return;
    const review = reviewForWorkspace(state);
    if (review?.turn.id === run.id && !review.checking && review.turn.feedback?.available) {
      run.details.first_feedback_ms ??= run.elapsed();
      if (review.preparing !== "feedback") {
        run.details.complete_feedback_ms ??= run.elapsed();
        run.details.natural_display = answerVersions(review.turn.feedback).Natural ? "available" : "absent";
      }
    }
    if (run.done) {
      sendTelemetryEvent("answer", { ...run.details, outcome: "success" });
      active.current = null;
    }
  });

  return useCallback(function begin({ id, source, duration, phase }, retry) {
    const started = performance.now();
    const elapsed = () => Math.round(performance.now() - started);
    const details = { source, phase, answerDuration: duration || 0, retry };
    const run = {
      id, elapsed, details,
      finish(data) {
        const { queue_ms, llm_duration_ms, model_calls, replayed, natural_proposal, natural_selection, natural_guard } = data;
        Object.assign(details, {
          total_duration_ms: elapsed(), server_total_ms: data.total_duration_ms,
          queue_ms, llm_duration_ms, model_calls, replayed,
          natural_proposal, natural_selection, natural_guard, natural_status: data.feedback?.natural_status,
        });
        run.done = true;
      },
      fail(kind, status) {
        if (active.current !== run) return;
        active.current = null;
        const outcome = kind === "cancelled" ? "cancelled" : "failed";
        sendTelemetryEvent("answer-error", { ...details, kind, status, outcome, total_duration_ms: elapsed() });
      },
    };
    active.current = run;
    return run;
  }, []);
}
