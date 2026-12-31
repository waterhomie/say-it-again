from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import get_args
import json
import re

from .ai_provider import call_model
from .core.measurements import current, natural_selection
from .core.scheduler import Busy
from .feedback_edits import confirmed_pairs, corrected_text, fixes_agree
from .feedback_guard import (
    misquoted_usage_pairs, normalize_spoken_text_for_similarity, spoken_correction_anchors, validate_spoken_fixes,
    wording_only,
)
from .feedback_prompts import feedback_messages
from .meaning_check import quoted_simplification, supported_style_edit
from .natural_version import FILLER_WORDS, INTERNAL_MARKERS, select_natural
from .part1_paraphrase import preserve_frequency
from .schemas import AnswerCoverage, NaturalStatus
from .spoken_alignment import shorten_from_source
from .spoken_register import optional_simplification


FEEDBACK_UNAVAILABLE_MESSAGE = "Feedback is temporarily unavailable. Continue with the next question below."


@dataclass(frozen=True)
class CoachingNotes:
    why: str | None = None
    content_tip: str | None = None
    errors: tuple[tuple[str, str], ...] = ()
    coverage: AnswerCoverage | None = None
    natural_status: NaturalStatus | None = None
    preserve_repairs: bool = False


def parse_coaching_notes(result: str) -> CoachingNotes:
    """Optional additions to the existing response. A bad field cannot drop the answer."""
    def line(name: str) -> str | None:
        match = re.search(rf"^[ \t]*{name}:[ \t]*(.*)$", result, re.M | re.I)
        return clean_none(match[1]) if match else None

    def sentence(name: str) -> str | None:
        value = line(name)
        if not value or len(value) > 200 or re.search(
            rf"pronunciation|intonation|\bband\b|https?://|{INTERNAL_MARKERS}|[<>]", value, re.I
        ):
            return None
        if name == "WHY" and re.fullmatch(
            r"(?:(?:this|it|that)(?: is| sounds| feels|'s|’s)? )?(?:(?:much |more )?"
            r"(?:natural|idiomatic|correct|fluent|clear|accurate)|better|good job|well done)[.!]?", value, re.I
        ):
            return None
        return value

    encoded = (line("ERROR_PAIRS") or "[]")[:1500]
    try:
        pairs = json.loads(encoded)
    except (ValueError, RecursionError):
        # The model occasionally repeats the CORRECTION delimiter inside
        # one pair. Recover that exact typo only in an otherwise valid list.
        repaired = re.sub(r'(\[\s*"[^"\\\r\n]{1,80}")\s+to\s+("[^"\\\r\n]{1,80}"\s*\])',
                          r'\1,\2', encoded)
        try:
            pairs = json.loads(repaired) if repaired != encoded else []
        except (ValueError, RecursionError):
            pairs = []
    errors = tuple(
        tuple(pair) for pair in (pairs[:6] if isinstance(pairs, list) else [])
        if isinstance(pair, list) and len(pair) == 2
        and all(isinstance(item, str) and 0 < len(item.strip()) <= 80
                and not re.search(INTERNAL_MARKERS, item, re.I) for item in pair)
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
    pattern = rf"^[ \t]*{label_pattern}[ \t]*:[ \t]*(.*?)(?=\n[A-Z_ ]+\s*:|\Z)"
    match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL | re.MULTILINE)
    if not match:
        return None
    return clean_none(match.group(1))


def rewrite_fields(result: str, enabled: bool, *, answer: str, has_issue: bool, direct: bool
                   ) -> tuple[str | None, str | None, NaturalStatus]:
    """Consume status markers here, before either candidate can reach the transcript."""
    if not enabled:
        return None, None, "disabled"
    primary = extract_feedback_field(result, "UPGRADED[_ ]ANSWER")
    minimal = extract_feedback_field(result, "MINIMAL_REWRITE")
    marker = "ALREADY_NATURAL"
    values = current.get()
    if values is not None:
        if primary and marker in primary.upper():
            values.proposal = "already_natural"
        elif primary and wording_only(answer, primary):
            values.proposal = "unchanged"
        else:
            values.proposal = "provided" if primary else "minimal_only" if minimal else "missing"
    if minimal and marker in minimal.upper():
        has_issue = True
        minimal = None
    if primary and marker in primary.upper():
        direct = direct and primary.upper() == marker
        # Malformed pairs or a standalone explanation can contradict
        # the verdict even if those fields failed their own parse checks.
        pairs = extract_feedback_field(result, "ERROR_PAIRS")
        conflicting = (pairs and not re.fullmatch(r"\[\s*\]", pairs)) or extract_feedback_field(result, "WHY")
        if direct and not has_issue and not minimal and not conflicting:
            # No grammatical errors. An optional shorter way to say it
            # must still pass the same checks as the model's own rewrite.
            shorter = optional_simplification(answer)
            tip = extract_feedback_field(result, "EXPRESSION_TIP")
            if not tip:
                return shorter, None, "already_natural"
            # A clean verdict sometimes comes with a quoted alternative.
            # Never display the tip itself as an answer or claim the verdict
            # is conclusive. Require independent wording from the original.
            if (not re.search(INTERNAL_MARKERS, tip, re.I)
                    and not any(extract_feedback_field(result, name) for name in
                                ("CONTENT_TIP", "CORRECTION_QUOTE", "CORRECTION_REPLACEMENT"))):
                concise = quoted_simplification(answer, tip, shorter)
                if concise:
                    return concise, None, "withheld"
        primary = None
    proposed = any(text and not wording_only(answer, text) for text in (primary, minimal))
    return primary, minimal, "withheld" if proposed else "not_provided"


def request_feedback(messages: list[dict[str, str]], on_prefix: Callable[[str], bool] | None) -> str:
    if on_prefix is None:
        return call_model(messages, operation="feedback")
    return call_model(messages, operation="feedback", on_prefix=on_prefix)


def _narrative_sentences(answer: str, repaired: str, proposal: str) -> str | None:
    """Keep only complete sentences that independently corroborate every repair."""
    if repaired == answer or re.search(INTERNAL_MARKERS, proposal, re.I):
        return None
    original, fixed, suggested = (re.split(r"(?<=[.!?])\s+", text) for text in (answer, repaired, proposal))
    if len(original) < 2 or not len(original) == len(fixed) == len(suggested):
        return None
    for old, new, spoken in zip(original, fixed, suggested):
        if old != new and normalize_spoken_text_for_similarity(new) != normalize_spoken_text_for_similarity(spoken):
            return None
    # Never copy other changes, including substitutions elsewhere in the story.
    return repaired


def coach_spoken_answer(
    question: str,
    answer: str,
    include_upgrade: bool,
) -> tuple[str | None, str | None, str | None, bool]:
    return coach_spoken_answer_detailed(question, answer, include_upgrade)[0]


def style_anchor(answer: str, pair: tuple[str, str] | None, notes: CoachingNotes,
                 proposal: str | None) -> tuple[str, str] | None:
    """A redundant frame can be mislabelled as both CORRECTION and ERROR_PAIRS.

    Only retry a duplicated pair as optional wording if we can independently
    verify the edit in its sentence. The full proposal must still pass.
    """
    if not pair or not proposal or notes.coverage not in {"direct", "partial"}:
        return None
    if notes.coverage == "partial":
        # An incomplete answer can still be rephrased. Allow only the
        # verified edit, never a generated answer to the missing part.
        if (notes.errors != (pair,) or
                answer.replace(*pair).replace(", ", " ") != proposal.replace(", ", " ")):
            return None
    if not notes.errors:
        return pair
    if len(notes.errors) == 1 and notes.errors[0] != pair and len(answer) <= 900:
        # The quoted spans may include different amounts of context. Require
        # the exact same change from both AND an independent reconstruction.
        if (all(answer.count(old) == 1 and answer.replace(old, new) == proposal
                for old, new in (pair, notes.errors[0]))
                and shorten_from_source(answer, proposal) == proposal):
            return pair
    if notes.errors == (pair,) and answer.count(pair[0]) == 1:
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", answer):
            if pair[0] in sentence and supported_style_edit(sentence, *pair):
                return pair
            # A quoted word choice can be incidental to a useful edit
            # elsewhere in the same sentence. Require an exact rebuild
            # of the entire proposal, including the quoted change.
            if (sentence == answer and pair[0] not in proposal and pair[1] in proposal
                    and shorten_from_source(sentence, proposal) == proposal):
                return pair
    return None


def coach_spoken_answer_detailed(
    question: str, answer: str, include_upgrade: bool, phase: str = "", source: str = "text",
    *, on_prefix: Callable[[str], bool] | None = None,
) -> tuple[tuple[str | None, str | None, str | None, bool], CoachingNotes]:
    if not re.search(r"[A-Za-z']", answer):
        return (None, None, None, True), CoachingNotes()

    messages = feedback_messages(question, answer, include_upgrade, phase=phase, source=source)
    try:
        result = request_feedback(messages, on_prefix)
    except Busy:
        raise
    except Exception:
        return (None, None, None, False), CoachingNotes()

    if not isinstance(result, str) or not re.search(
        r"^\s*(?:CORRECTION|EXPRESSION_TIP|UPGRADED[_ ]ANSWER|CONTENT_TIP)\s*:[ \t]*\S", result, re.I | re.M
    ):
        return (None, None, None, False), CoachingNotes()
    notes = parse_coaching_notes(result)
    if notes.coverage in {"off_topic", "insufficient"}:
        action = ("Answer the question directly in your own words." if notes.coverage == "off_topic"
                  else "Give one detail that answers the question.")
        return (None, action, None, True), CoachingNotes(coverage=notes.coverage)
    correction = extract_feedback_field(result, "CORRECTION")
    proposed_fix = bool(correction or notes.errors)
    style_only = notes.coverage == "direct" and not correction and not notes.errors
    expression_tip = extract_feedback_field(result, "EXPRESSION_TIP")
    upgraded_answer, minimal, status = rewrite_fields(
        result, include_upgrade, answer=answer, has_issue=bool(correction or notes.errors or notes.content_tip),
        direct=notes.coverage == "direct",
    )
    if correction and re.search(INTERNAL_MARKERS, correction, re.I):
        correction = None
    if expression_tip and (re.search(INTERNAL_MARKERS, expression_tip, re.I)
                           or preserve_frequency(answer, expression_tip) != expression_tip):
        expression_tip = None
    if expression_tip and correction and expression_tip.lower() == correction.lower():
        expression_tip = None
    proposed_pair = spoken_correction_anchors(correction, answer, phase)
    correction, errors = validate_spoken_fixes(answer, correction, notes.errors, phase)
    why = notes.why if correction else None
    natural = None
    rewrite_state = None
    if include_upgrade:
        fix = spoken_correction_anchors(correction, answer, phase)
        pairs = errors + ((fix,) if fix else ())
        baseline = corrected_text(answer, pairs)
        allow_local = (phase == "part2_long" and bool(upgraded_answer)
                       and any(new.casefold() in upgraded_answer.casefold() for _, new in pairs))
        natural, rewrite_state, guard = select_natural(
            answer, upgraded_answer, minimal, source, fix,
            baseline=baseline, question=question, allow_local_paraphrase=allow_local,
            verified_repairs=notes.coverage == "direct" and fixes_agree(answer, fix, errors, notes.errors),
            style_pair=style_anchor(answer, proposed_pair, notes, upgraded_answer) if not correction else None,
            style_tip=expression_tip if not correction and not notes.errors else None,
            allow_original_sentences=style_only,
        )
        if (not natural and phase == "part2_long" and upgraded_answer and fix and errors
                and notes.errors == errors and corrected_text(answer, errors) == baseline):
            sentence_edit = _narrative_sentences(answer, baseline, upgraded_answer)
            natural, _, _ = select_natural(answer, sentence_edit, None, source, fix, baseline=baseline)
            if natural:
                rewrite_state = "sentence_fallback"
        natural_selection(rewrite_state, guard, primary=upgraded_answer, final=natural, correction_proposed=proposed_fix)
    # A missing rewrite must not hide an independently verified correction.
    # Never promote a change contradicted by the model's own full sentence.
    if not correction and errors and notes.coverage in {"direct", "partial"}:
        corroboration = natural or upgraded_answer or minimal
        pair = next(confirmed_pairs(answer, corroboration, errors), None) if corroboration else errors[0]
        if pair:
            correction = f'Say "{pair[1]}" instead of "{pair[0]}".'
            expression_tip = None
    if not natural and include_upgrade and notes.coverage == "direct":
        errors += misquoted_usage_pairs(answer, upgraded_answer, notes.errors)
    content_tip = None if notes.coverage == "direct" else notes.content_tip
    notes = CoachingNotes(why, content_tip, errors, notes.coverage, "shown" if natural else status,
                          preserve_repairs=rewrite_state == "repair_paraphrase")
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

