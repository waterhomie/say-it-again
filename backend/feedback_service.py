from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import get_args
import json
import re

from .ai_provider import call_model
from .feedback_edits import confirmed_pairs
from .feedback_guard import (
    correction_text_anchors, local_paraphrase, narrative_repairs, part2_sentence_anchors, validate_spoken_fixes,
)
from .feedback_prompts import feedback_messages
from .natural_version import FILLER_WORDS, select_natural
from .part1_paraphrase import preserve_frequency
from .schemas import AnswerCoverage


FEEDBACK_UNAVAILABLE_MESSAGE = "Feedback is temporarily unavailable. Continue with the next question below."


@dataclass(frozen=True)
class CoachingNotes:
    why: str | None = None
    content_tip: str | None = None
    errors: tuple[tuple[str, str], ...] = ()
    coverage: AnswerCoverage | None = None


def parse_coaching_notes(result: str) -> CoachingNotes:
    """Optional additions to the existing response. A bad field cannot drop the answer."""
    def line(name: str) -> str | None:
        match = re.search(rf"^[ \t]*{name}:[ \t]*(.*)$", result, re.M | re.I)
        return clean_none(match[1]) if match else None

    def sentence(name: str) -> str | None:
        value = line(name)
        if not value or len(value) > 200 or re.search(
            r"pronunciation|intonation|\bband\b|https?://|\b[A-Z_]{3,}\s*[:=]|[<>]", value, re.I
        ):
            return None
        return value

    try:
        pairs = json.loads((line("ERROR_PAIRS") or "[]")[:1500])
    except (ValueError, RecursionError):
        pairs = []
    errors = tuple(
        tuple(pair) for pair in (pairs[:6] if isinstance(pairs, list) else [])
        if isinstance(pair, list) and len(pair) == 2
        and all(isinstance(item, str) and 0 < len(item.strip()) <= 80 for item in pair)
    )
    coverage = (line("COVERAGE") or "").lower()
    # Some responses append an explanation. Accept only a single leading
    # label and an explicit separator, never infer a label from prose.
    label, *explanation = re.split(r"\s+[—–-]\s+", coverage, maxsplit=1)
    if explanation and not re.search(r"\b(?:direct|partial|off_topic|insufficient)\b", explanation[0]):
        coverage = label
    return CoachingNotes(sentence("WHY"), sentence("CONTENT_TIP"), errors,
                         coverage if coverage in get_args(AnswerCoverage) else None)


def clean_none(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned or cleaned.upper() == "NONE":
        return None
    return cleaned


def extract_feedback_field(text: str, label_pattern: str) -> str | None:
    pattern = rf"{label_pattern}\s*:\s*(.*?)(?=\n[A-Z_ ]+\s*:|\Z)"
    match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    return clean_none(match.group(1))


def request_feedback(messages: list[dict[str, str]], on_prefix: Callable[[str], bool] | None) -> str:
    if on_prefix is None:
        return call_model(messages, operation="feedback")
    return call_model(messages, operation="feedback", on_prefix=on_prefix)


def _narrative_sentence(answer: str, proposal: str, fix: tuple[str, str]) -> str | None:
    """Recover one complete, independently confirmed sentence from a risky long rewrite."""
    before, after = fix
    if not re.fullmatch(r"[\w'’ -]+", before) or not re.fullmatch(r"[\w'’ -]+", after):
        return None
    sentences = re.split(r"(?<=[.!?])\s+", answer)
    if len(sentences) < 2:
        return None
    suggested = re.split(r"(?<=[.!?])\s+", proposal)
    for sentence in sentences:
        corrected, count = re.subn(rf"(?<!\w){re.escape(before)}(?!\w)", lambda _: after, sentence)
        if count == 1 and corrected in suggested and corrected not in sentences:
            return answer.replace(sentence, corrected, 1)
    return None


def coach_spoken_answer(
    question: str,
    answer: str,
    include_upgrade: bool,
) -> tuple[str | None, str | None, str | None, bool]:
    return coach_spoken_answer_detailed(question, answer, include_upgrade)[0]


def coach_spoken_answer_detailed(
    question: str, answer: str, include_upgrade: bool, phase: str = "", source: str = "text",
    *, on_prefix: Callable[[str], bool] | None = None,
) -> tuple[tuple[str | None, str | None, str | None, bool], CoachingNotes]:
    if not re.search(r"[A-Za-z']", answer):
        return (None, None, None, True), CoachingNotes()

    messages = feedback_messages(question, answer, include_upgrade, phase=phase, source=source)
    try:
        result = request_feedback(messages, on_prefix)
    except Exception:
        return (None, None, None, False), CoachingNotes()

    if not re.search(r"^\s*(?:CORRECTION|EXPRESSION_TIP|UPGRADED[_ ]ANSWER|CONTENT_TIP)\s*:\s*\S", result, re.I | re.M):
        return (None, None, None, False), CoachingNotes()
    notes = parse_coaching_notes(result)
    if notes.coverage in {"off_topic", "insufficient"}:
        action = ("Answer the question directly in your own words." if notes.coverage == "off_topic"
                  else "Give one detail that answers the question.")
        return (None, action, None, True), CoachingNotes(coverage=notes.coverage)
    correction = extract_feedback_field(result, "CORRECTION")
    expression_tip = extract_feedback_field(result, "EXPRESSION_TIP")
    upgraded_answer = extract_feedback_field(result, "UPGRADED[_ ]ANSWER")
    if expression_tip and preserve_frequency(answer, expression_tip) != expression_tip:
        expression_tip = None
    if expression_tip and correction and expression_tip.lower() == correction.lower():
        expression_tip = None
    correction, errors = validate_spoken_fixes(answer, correction, notes.errors, phase)
    why = notes.why if correction else None
    natural = None
    if include_upgrade:
        fix = correction_text_anchors(correction)
        if not fix and correction and phase == "part2_long":
            fix = part2_sentence_anchors(correction, answer)
        pairs = errors + ((fix,) if fix else ())
        baseline = narrative_repairs(answer, pairs) if phase == "part2_long" else answer
        natural, _, reason = select_natural(
            answer, upgraded_answer, extract_feedback_field(result, "MINIMAL_REWRITE"), source, fix,
            baseline=baseline, question=question,
            style_tip=expression_tip if not correction and not notes.errors else None,
        )
        if (not natural and phase == "part2_long" and reason == "content_roots" and upgraded_answer
                and any(new.casefold() in upgraded_answer.casefold() for _, new in pairs)
                and local_paraphrase(baseline, upgraded_answer)):
            natural = upgraded_answer
        if (not natural and phase == "part2_long" and upgraded_answer and fix
                and notes.errors == errors == (fix,)):
            sentence_edit = _narrative_sentence(answer, upgraded_answer, fix)
            natural, _, _ = select_natural(answer, sentence_edit, None, source, fix, baseline=baseline)
    # A model can omit the headline yet identify a genuine error in its
    # structured pairs. Only promote a pair confirmed in the accepted rewrite.
    if not correction and natural and notes.coverage in {"direct", "partial"}:
        pair = next(confirmed_pairs(answer, natural, errors), None)
        if pair:
            correction = f'Say "{pair[1]}" instead of "{pair[0]}".'
            expression_tip = None
    content_tip = None if notes.coverage == "direct" else notes.content_tip
    notes = CoachingNotes(why, content_tip, errors, notes.coverage)
    return (correction, expression_tip, natural, True), notes


def build_reply(
    correction: str | None,
    expression_tip: str | None,
    upgraded_answer: str | None,
    next_content: str,
    feedback_available: bool = True,
    merge_natural_version: bool = True,
) -> str:
    sections = []
    if not feedback_available:
        sections.append(FEEDBACK_UNAVAILABLE_MESSAGE)
    if merge_natural_version:
        # Focused Part 1 has exactly two visible feedback labels. A concrete
        # fallback action must not disappear when no full rewrite is safe.
        if correction or expression_tip:
            sections.append(f"**Quick correction:** {correction or expression_tip}")
        if upgraded_answer:
            sections.append(f"**Natural version:** {upgraded_answer}")
    else:
        if correction:
            sections.append(f"**Quick correction:** {correction}")
        if expression_tip:
            sections.append(f"**Better expression:** {expression_tip}")
        if upgraded_answer:
            sections.append(f"**A natural version of your answer:**\n\n> {upgraded_answer}")
    sections.append(next_content)
    return "\n\n".join(sections)

