"""V4 structured answer feedback.

This module does NOT call the model and does NOT change any prompt, scoring or
flow rule. It only re-shapes the feedback that the existing coaching services
already produced (correction / tip / natural version) into a structured payload
that the V4 review screen can render (diff marks, top fix, verdict chips).

Everything here is deterministic and local:
- correction anchors reuse ``correction_text_anchors`` shared with the Part 1 service;
- edits are a word-level difflib diff between the transcript and the natural
  version (only when a natural version was already produced);
- hesitations are counted from a fixed filler list + immediate word repeats;
- pace is a label derived from words per minute (audio answers only).
"""

from __future__ import annotations

import re

from .feedback_edits import build_edits
from .feedback_service import CoachingNotes, FILLER_WORDS
from .feedback_guard import correction_text_anchors, part2_sentence_anchors
from .schemas import AnswerCorrection, AnswerFeedback, AnswerHesitation


PACE_SLOW_WPM = 90
PACE_FAST_WPM = 180


def find_hesitations(answer: str) -> list[AnswerHesitation]:
    words = re.findall(r"[A-Za-z']+", answer or "")
    found: list[AnswerHesitation] = []
    previous = None
    for index, word in enumerate(words):
        lowered = word.lower()
        if lowered in FILLER_WORDS:
            found.append(AnswerHesitation(kind="filler", text=word, word_index=index))
        elif previous is not None and lowered == previous and lowered not in {"very", "really", "so"}:
            found.append(AnswerHesitation(kind="repeat", text=word, word_index=index))
        previous = lowered
    return found


def pace_label(words_per_minute: float | None) -> str | None:
    if words_per_minute is None:
        return None
    if words_per_minute < PACE_SLOW_WPM:
        return "slow"
    if words_per_minute > PACE_FAST_WPM:
        return "fast"
    return "good"


def build_correction(correction: str | None, answer: str, phase: str) -> AnswerCorrection | None:
    if not correction:
        return None
    anchors = correction_text_anchors(correction)
    if not anchors and phase in {"part2_long", "part2_followup", "part3"}:
        # Preserve the model's reason in sentence, and only anchor a verbatim quote.
        change, separator, _ = correction.partition(" because ")
        if separator:
            pair = correction_text_anchors(change)
            if pair and re.search(rf"(?<!\w){re.escape(pair[0])}(?!\w)", answer, re.I):
                anchors = pair
    if not anchors and phase == "part2_long":
        anchors = part2_sentence_anchors(correction, answer)
    if not anchors:
        return AnswerCorrection(sentence=correction)
    quote, replacement = anchors
    found = re.search(rf"(?<!\w){re.escape(quote)}(?!\w)", answer or "", re.I) is not None
    return AnswerCorrection(
        sentence=correction,
        quote=quote,
        replacement=replacement,
        quote_in_answer=found,
    )


def build_answer_feedback(
    *,
    answer: str,
    phase: str,
    source: str,
    duration: float | None,
    words_per_minute: float | None,
    word_count: int,
    practice_mode: bool,
    correction: str | None,
    tip: str | None,
    natural_version: str | None,
    feedback_available: bool,
    kind: str | None = None,
    notes: CoachingNotes = CoachingNotes(),
) -> AnswerFeedback:
    """Shape existing feedback into the V4 payload.

    Mock mode and the identity phase never include coaching content, matching
    the existing Practice/Mock rules; only neutral delivery stats are returned.
    """
    coaching = practice_mode and phase != "identity"
    coverage = None
    if coaching and feedback_available:
        if kind in {"off_topic", "insufficient"}:
            coverage = kind
        elif kind in {None, "relevant"}:
            coverage = notes.coverage
    fix = build_correction(correction, answer, phase) if coaching else None
    errors = notes.errors if coaching and feedback_available else ()
    if fix and fix.quote_in_answer and fix.quote and fix.replacement:
        fix.reason = notes.why if feedback_available else None
        errors += ((fix.quote, fix.replacement),)
    hesitations = find_hesitations(answer) if source == "audio" else []
    return AnswerFeedback(
        mode="practice" if practice_mode else "mock",
        coaching=coaching,
        available=feedback_available if coaching else False,
        kind=kind if coaching else None,
        coverage=coverage,
        correction=fix,
        tip=tip if coaching else None,
        content_tip=notes.content_tip if coaching and feedback_available else None,
        natural_version=natural_version if coaching else None,
        edits=build_edits(answer, natural_version, errors) if coaching else [],
        hesitations=hesitations,
        hesitation_count=len(hesitations),
        word_count=word_count,
        duration=duration,
        words_per_minute=words_per_minute,
        pace=pace_label(words_per_minute) if source == "audio" else None,
    )
