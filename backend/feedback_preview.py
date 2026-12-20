"""Gate partial feedback before sharing a single provisional correction with the UI."""

from collections.abc import Callable
import re

from .feedback_guard import correction_text_anchors, supported_pair
from .feedback_service import parse_coaching_notes
from .learner_support_service import is_focused_part1, is_system_rewrite
from .natural_version import rewrite_guard_reason
from .part1_feedback_service import (
    MAX_ANSWER_CHARS, concise_focus, grounded_correction_candidate, local_answer_kind,
)
from .schemas import AnswerCorrection, AnswerFeedback, AnswerRequest


def _verified_fix(prefix: str, answer: str, source: str, focused: bool) -> AnswerCorrection | None:
    fields = {}
    for line in prefix.splitlines():
        key, sep, value = line.partition(":")
        key = key.strip().upper()
        if not line.strip():
            continue
        if not sep or key in fields or not value.strip():
            return None
        fields[key] = value.strip()

    if focused and fields.get("ANSWER_KIND", "").casefold() != "relevant":
        return None
    if fields.get("COVERAGE", "").casefold() not in {"direct", "partial"}:
        return None
    if "CORRECTION_QUOTE" in fields or "CORRECTION_REPLACEMENT" in fields:
        return None  # Legacy anchor fields can override the headline.
    correction = fields.get("CORRECTION")
    pair = correction_text_anchors(correction)
    if not pair or not concise_focus(correction) or pair not in parse_coaching_notes(prefix).errors:
        return None
    before, after = pair
    if before not in answer or re.search(r'[<>]', before + after):
        return None
    # Prepositions in isolation and number agreement need wider context.
    if before.lower() in {"in", "for", "to", "on", "at", "with", "by", "of", "from"}:
        return None
    if re.search(r"\b(?:[2-9]|\d{2,}|two|three|four|five|six|seven|eight|nine|ten) \w+s\b", before, re.I):
        return None
    candidate = grounded_correction_candidate(answer, before, after)
    if (not candidate or not supported_pair(answer, before, after)
            or rewrite_guard_reason(answer, candidate, source=source)):
        return None
    return AnswerCorrection(sentence=correction, quote=before, replacement=after, quote_in_answer=True)


def preview_observer(body: AnswerRequest, answer: str, publish: Callable[[AnswerFeedback], None]):
    # Capture these before the worker starts. A Part 3 follow-up can change
    # the session while the model is still writing its feedback.
    focused = is_focused_part1(body.session)
    source = body.source
    eligible = (len(answer) <= MAX_ANSWER_CHARS and not local_answer_kind(answer, source)
                and not is_system_rewrite(body.session, answer))
    last_required = "ANSWER_KIND:" if focused else "ERROR_PAIRS:"

    def observe(prefix: str) -> bool:
        if not eligible:
            return True
        if last_required not in prefix:
            return False
        fix = _verified_fix(prefix, answer, source, focused)
        if fix:
            publish(AnswerFeedback(coaching=True, available=True, correction=fix))
        return True

    return observe
