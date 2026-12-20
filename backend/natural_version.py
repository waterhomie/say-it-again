"""Shared selection of a faithful spoken rewrite, separate from error detection."""

from __future__ import annotations

import re

from .feedback_guard import (
    changes_facts, changes_predicate, content_roots, contextual_repairs, normalize_spoken_text_for_similarity,
    REPEATED_ACTION, wording_only,
)
from .part1_paraphrase import (
    equivalent_phrasing, frequency_suggestion, ordered_roots, preserve_frequency, spoken_predicates,
)


FILLER_WORDS = {"um", "umm", "uh", "uhh", "er", "erm", "hmm", "ah", "eh"}
INTERNAL_MARKERS = r"\b(?:ERROR_PAIRS|WHY|COVERAGE|CONTENT_TIP|UPGRADED_ANSWER|CORRECTION|EXPRESSION_TIP|SUPPORT|REASON|EVIDENCE|ANSWER_KIND|GROUNDED|MINIMAL_REWRITE|CORRECTION_QUOTE|CORRECTION_REPLACEMENT)\s*[:=]"

_CONTACT_OBJECT = r"(?=(?:the )?(?:(?:real|outside) world|reality)\b)"
# A recogniser may render "make you losting" as "make you lost". Only
# compare these forms in the same abstract context, never for a location.
_MALFORMED_CONTACT = re.compile(
    r"\b(?:(makes? (?:me|us|you|them|him|her) )lost in|losting (?:in|from|with)) " + _CONTACT_OBJECT,
    re.I,
)
_CONTACT_REPAIR = re.compile(r"\b(?:get|feel) lost in " + _CONTACT_OBJECT, re.I)


def _comparison_roots(original: list[str], words: list[str], *, correction: bool) -> tuple[str, ...]:
    text = " ".join(words)
    context = " ".join(original)
    # In a shopping comparison, seeing the goods yourself contrasts with buying online.
    # Elsewhere "on your own" may mean alone, so keep its literal meaning.
    if re.search(r"\bbuy(?:ing)?\b.+\bonline\b", context):
        text = re.sub(r"\b(see|look at) (?:it|them) (?:on (?:my|your) own|for (?:myself|yourself)|in person)\b",
                      r"\1 the goods in person", text)
        text = re.sub(r"\bbetter (?:to (?:buy (?:it|them)|shop) )?online\b",
                      "better online", text)
        text = re.sub(r"\b(?:there are|it has) more options\b", "more options", text)
    return content_roots(text.split()) if correction else ordered_roots(text.split())


def _literal_guard_reason(answer: str, rewrite: str | None, *, source: str = "text",
                          correction: bool = False) -> str | None:
    if not rewrite:
        return "missing"
    return _aligned_reason(*contextual_repairs(answer, rewrite), source=source, correction=correction)


def _aligned_reason(answer: str, rewrite: str, *, source: str, correction: bool) -> str | None:
    if re.search(INTERNAL_MARKERS, rewrite, re.I):
        return "internal_marker"
    if _MALFORMED_CONTACT.search(answer) and not _MALFORMED_CONTACT.search(rewrite):
        # Compare before tense checks, so the adjective in "feel lost"
        # is not counted as a past verb. Never rewrite the actual transcript.
        answer = _MALFORMED_CONTACT.sub(r"\1lose touch with ", answer)
        rewrite = _CONTACT_REPAIR.sub("lose touch with ", rewrite)
    original = normalize_spoken_text_for_similarity(answer).split()
    words = normalize_spoken_text_for_similarity(rewrite).split()
    if not original or len(words) > len(original) * 1.35 + 3:
        return "length"
    if changes_predicate(answer, rewrite):
        return "predicate"
    if re.findall(r"\d+", rewrite) != re.findall(r"\d+", answer):
        return "numbers"
    if changes_facts(answer, rewrite):
        return "qualifiers"
    if source == "audio":
        # The transcript retains its hesitation marks. A fluent model answer
        # may omit those sounds without omitting a fact.
        fillers = set(original) & FILLER_WORDS
        original = [word for word in original if word not in fillers]
        words = [word for word in words if word not in fillers]
        if not words or not original:
            return "empty"
    if not correction:
        # "am" is normally a grammar word, but dropping it from "7 am" can lose a fact.
        clock = r"\b\d+\s*[ap]\.?m\b"
        if re.findall(clock, answer.lower()) != re.findall(clock, rewrite.lower()):
            return "qualifiers"
    before = _comparison_roots(original, original, correction=correction)
    after = _comparison_roots(original, words, correction=correction)
    if before != after:
        return "content_order" if sorted(before) == sorted(after) else "content_roots"
    return None


def rewrite_guard_reason(answer: str, rewrite: str | None, *, source: str = "text") -> str | None:
    # Style equivalences are not evidence for a Top Fix.
    if not rewrite:
        return "missing"
    answer, rewrite = contextual_repairs(*map(spoken_predicates, (answer, rewrite)))
    reason = _aligned_reason(answer, rewrite, source=source, correction=False)
    if reason not in {"content_roots", "content_order", "qualifiers", "numbers"}:
        return reason
    if equivalent_phrasing(answer, rewrite, FILLER_WORDS if source == "audio" else set()):
        return None
    return reason


def _prefer_fallback(natural: str | None, minimal: str, quote: str | None,
                     replacement: str | None) -> bool:
    def contains(text: str, phrase: str | None) -> bool:
        target = (phrase or "").strip(" .,!?")
        return bool(target and re.search(rf"(?<!\w){re.escape(target)}(?!\w)", text, re.I))

    if quote and not contains(minimal, replacement) and contains(minimal, quote):
        return False
    if not natural or wording_only(natural, minimal):
        return True
    # An idiom may express the fix differently. Only override it if it
    # actually leaves the quoted mistake in place.
    return bool(quote and contains(natural, quote) and not contains(natural, replacement))


def _precise_routine(answer: str, text: str) -> str:
    """Keep the answer about a particular action, not the speaker's whole routine."""
    if REPEATED_ACTION.search(answer):
        return REPEATED_ACTION.sub(r"\1 at the same time ", text)
    return text


def _explicit_subject(question: str, answer: str, candidate: str) -> str:
    # Resolve only a direct echo of the unique noun phrase in a yes/no
    # question. Never import a person, a second option or a new reason.
    # Match the predicate too, e.g. "Should cities make transport free?"
    # can supply "transport" only in "it should be free".
    match = re.fullmatch(r"Should (?:[a-z]+(?: [a-z]+)? make )?([a-z]+(?: [a-z]+){0,2}?) (?:be )?([a-z]+)\?",
                         question.strip(), re.I)
    if (not match or re.search(r"\b(and|or|they|he|she|it|make)\b", match[1], re.I)
            or not re.search(rf"\bit should be {re.escape(match[2])}\b", answer, re.I)):
        return candidate
    opening = r"^((?:i (?:do not |don't )?think )?)"
    if re.match(opening + r"it should\b", answer, re.I):
        return re.sub(opening + re.escape(match[1]) + r" should\b", r"\1it should", candidate, flags=re.I)
    return candidate


def select_natural(answer: str, primary: str | None, minimal: str | None, source: str,
                   fix: tuple[str, str] | None = None, *,
                   baseline: str | None = None, question: str = "",
                   style_tip: str | None = None) -> tuple[str | None, str, str | None]:
    """Both proposals must pass independently. A Top Fix is neither required nor sufficient."""
    def checked(proposal):
        if not proposal:
            return None, "missing"
        if wording_only(answer, proposal):
            return None, "unchanged"
        text = _precise_routine(answer, re.sub(r"\s+", " ", proposal).strip())
        text = preserve_frequency(answer, text)
        comparison = _explicit_subject(question, answer, text)
        reason = rewrite_guard_reason(baseline or answer, comparison, source=source)
        if reason:
            return None, reason
        if wording_only(answer, comparison):
            return None, "unchanged"
        return text, None

    natural, reason = checked(primary)
    quote, replacement = fix or (None, None)
    if minimal and _prefer_fallback(natural, minimal, quote, replacement):
        fallback, _ = checked(minimal)
        if fallback:
            return fallback, "minimal_fallback", reason
    if not natural and not fix and primary and style_tip:
        fallback, _ = checked(frequency_suggestion(answer, primary, style_tip))
        if fallback:
            return fallback, "frequency_fallback", reason
    state = {None: "shown", "missing": "not_provided", "unchanged": "unchanged"}
    return natural, state.get(reason, "grounding_guard"), reason
