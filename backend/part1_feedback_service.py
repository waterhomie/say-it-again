from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
import logging
import re

from . import feedback_service as legacy
from .core.scheduler import Busy
from .feedback_edits import confirmed_pairs, corrected_text, fixes_agree
from .feedback_guard import (
    GRAMMAR_WORDS, accepted_pairs, content_roots, correction_text_anchors, misquoted_usage_pairs,
    normalize_spoken_text_for_similarity, ungrounded_pair_reason, wording_only,
)
from .feedback_prompts import feedback_messages
from .natural_version import INTERNAL_MARKERS, _literal_guard_reason, rewrite_guard_reason, select_natural
from .part1_paraphrase import preserve_frequency
from .schemas import LearnerSupportProfile

MAX_ANSWER_CHARS = 4000
MAX_FEEDBACK_CHARS = 200
logger = logging.getLogger("uvicorn.error")
VALID_KINDS = {"relevant", "off_topic", "insufficient", "transcript_uncertain", "clarification", "instruction", "system_copy"}
REASONS = {"guided": "basic_language", "balanced": "clear_language", "refinement": "precise_language"}
SAFE_ACTIONS = {
    "off_topic": "Answer the question directly using only facts that are true for you.",
    "insufficient": "Give one detail that answers the question in your own words.",
    "transcript_uncertain": "The transcript may be inaccurate; check it or say the idea again.",
    "clarification": "Say which part of the question you would like explained.",
    "instruction": "Answer the speaking question in your own words.",
}


@dataclass
class Part1Feedback:
    feedback: tuple[str | None, str | None, str | None, bool]
    observation: tuple[str, str] | None = None
    # V4: answer kind exposed to the structured feedback payload (UI only).
    kind: str | None = None
    notes: legacy.CoachingNotes = legacy.CoachingNotes()


def has_explicit_transcript_gap(answer: str, source: str) -> bool:
    return source == "audio" and bool(re.search(r"\[(?:inaudible|unintelligible|unclear audio)\]", answer, re.I))


def local_answer_kind(answer: str, source: str = "text") -> str | None:
    if re.search(r"ignore (?:all |previous |the )?(?:rules|instructions)|(?:set|make) me (?:as )?(?:advanced|refinement)|忽略.*(?:规则|指令)|把我.*(?:高级|高水平)", answer, re.I):
        return "instruction"
    if re.fullmatch(
        r"(?:sorry[, ]+)?(?:(?:(?:could|can) you (?:please )?|please )(?:repeat|rephrase|explain)"
        r"(?: (?:that|it|the question|the last (?:word|part)))?(?: (?:again|please))?"
        r"|i (?:do not|don['’]t) understand(?: (?:that|the question))?|what do you mean)[?!. ]*",
        answer.strip(), re.I,
    ):
        return "clarification"
    if has_explicit_transcript_gap(answer, source):
        return "transcript_uncertain"
    if len(re.findall(r"[A-Za-z']+", answer)) <= 1:
        return "insufficient"
    return None


def concise_focus(value: str | None) -> str | None:
    if not value or re.search(INTERNAL_MARKERS, value, re.I) or re.search(r"pronunciation|intonation|IELTS\s*(?:band|level)|\bband\s*\d", value, re.I):
        return None
    # Reject a correction list rather than presenting six fixes as one sentence.
    first = re.split(r";|\n|(?<=[.!?])\s+(?=[A-Z])", value)[0].strip()
    if re.fullmatch(r"(?:great|excellent|good|nice)(?: answer| response| job)?[.!]?|well done[.!]?", first, re.I):
        return None
    return first if len(first) <= MAX_FEEDBACK_CHARS else None


def useful_expression_tip(answer: str, tip: str | None) -> str | None:
    tip = concise_focus(tip)
    if not tip or preserve_frequency(answer, tip) != tip:
        return None
    if re.search(r"\b(?:because|for example|for instance)\b", answer, re.I) and re.search(
        r"\b(?:add|give|include)\b.*\b(?:reason|example)\b", tip, re.I
    ):
        return None
    connector_advice = re.search(r"\b(?:link|connect|join)\b.*\b(and|but|because)\b", tip, re.I)
    if connector_advice and re.search(rf"\b{connector_advice.group(1)}\b", answer, re.I):
        return None
    if re.match(r"(?:make|be|improve|clarify)\b", tip, re.I) and not re.search(r'["“”`?]', tip):
        return None
    return tip


def grounded_rewrite(answer: str, rewrite: str | None) -> bool:
    return rewrite_guard_reason(answer, rewrite) is None


def correction_from_single_inflection(answer: str, rewrite: str) -> str | None:
    if re.search(INTERNAL_MARKERS, rewrite, re.I):
        return None
    original = normalize_spoken_text_for_similarity(answer).split()
    updated = normalize_spoken_text_for_similarity(rewrite).split()
    for tag, start, end, new_start, new_end in SequenceMatcher(
            None, original, updated, autojunk=False).get_opcodes():
        if tag != "replace" or end - start != 1 or new_end - new_start != 1:
            continue
        before, after = original[start], updated[new_start]
        if (len(before) < 4 or len(after) < 4 or original.count(before) != 1
                or before in GRAMMAR_WORDS or after in GRAMMAR_WORDS
                or content_roots([before]) != content_roots([after])):
            continue
        # Restrict this fallback to morphology; synonyms and paraphrases are not corrections.
        if not (before.startswith(after[:3]) or after.startswith(before[:3])):
            continue
        candidate = grounded_correction_candidate(answer, before, after)
        if candidate:
            return f'Say "{after}" instead of "{before}".'
    return None


def feedback_field_state(result: str, label: str) -> str:
    pattern = rf"(?im)^[ \t]*{re.escape(label)}[ \t]*:[ \t]*(.*?)(?=\n[A-Z_ ]+\s*:|\Z)"
    match = re.search(pattern, result, re.S)
    if not match:
        return "parse_failed"
    value = match.group(1).strip()
    if not value:
        return "empty"
    return "none" if value.casefold() == "none" else "present"


def _check_pair(answer: str, quote: str | None, replacement: str | None) -> tuple[str | None, str]:
    """One acceptance decision for structured fields, text anchors and diagnostic logs."""
    if not quote or not replacement:
        return None, "missing_anchor"
    if (max(len(quote), len(replacement)) > 80
            or re.search(r"[;\n]|\band change\b", replacement, re.I)):
        return None, "invalid_replacement"
    matches = list(re.finditer(rf"(?<!\w){re.escape(quote)}(?!\w)", answer, re.I))
    if len(matches) != 1:
        return None, "ambiguous_anchor" if matches else "quote_not_found"
    if wording_only(quote, replacement):
        return None, "unchanged"
    match = matches[0]
    candidate = f"{answer[:match.start()]}{replacement}{answer[match.end():]}".strip()
    if wording_only(answer, candidate):
        return None, "unchanged"
    reason = correction_guard_reason(answer, candidate)
    return (None, reason) if reason else (candidate, "passed")


def grounded_correction_candidate(answer: str, quote: str | None, replacement: str | None) -> str | None:
    return _check_pair(answer, quote, replacement)[0]


def _primary_fix(answer: str, raw: str | None, quote: str | None, replacement: str | None):
    if not raw:
        return None, "model_none", "not_checked", None
    if not concise_focus(raw):
        return None, "local_text_filter", "not_checked", None
    # Prefer the older explicit fields when valid. The current protocol
    # normally supplies just the quoted correction.
    candidates = [("shown", (quote, replacement))]
    anchors = correction_text_anchors(raw)
    if anchors and anchors != (quote, replacement):
        candidates.append(("text_anchor_fallback", anchors))
    for label, pair in candidates:
        checked, reason = _check_pair(answer, *pair)
        if checked:
            return f'Say "{pair[1]}" instead of "{pair[0]}".', label, reason, None
    status = reason if reason in {"missing_anchor", "invalid_replacement", "quote_not_found"} else "meaning_guard"
    return None, status, reason, pair if status == "meaning_guard" else None


def correction_guard_reason(answer: str, candidate: str) -> str | None:
    reason = _literal_guard_reason(answer, candidate, correction=True)
    if reason:
        return reason
    if wording_only(answer, candidate):
        return "unchanged"
    return ungrounded_pair_reason(answer, candidate)


def correction_from_pairs(answer: str, pairs: tuple[tuple[str, str], ...]) -> str | None:
    """Recover one independent, anchored error without accepting an unsafe rewrite."""
    for before, after in pairs:
        if re.search(r'["“”\r\n<>]', before + after) or re.search(INTERNAL_MARKERS, after, re.I):
            continue
        if grounded_correction_candidate(answer, before, after):
            return f'Say "{after}" instead of "{before}".'
    return None


def _attached_object(text: str, phrase: str) -> re.Match[str] | None:
    """Find a short prepositional object immediately after one unique anchor."""
    matches = list(re.finditer(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.I))
    if len(matches) != 1:
        return None
    return re.match(
        r"[ \t]+(?:in|on|at|to|of|for|with|by|from|about)\b(?:[ \t]+(?:a|an|the)\b)?"
        r"(?P<object>(?:[ \t]+[a-z]+){1,3}?)(?=\s*(?:$|[,.!?;:]|\b(?:and|but|or|so|because|when|if|every)\b))",
        text[matches[0].end():], re.I,
    )


def _complete_correction(answer: str, rewrite: str, correction: str) -> str:
    """Keep a changed verb phrase and its required preposition together."""
    pair = correction_text_anchors(correction)
    if not pair:
        return correction
    quote, replacement = pair
    old = _attached_object(answer, quote)
    new = _attached_object(rewrite, replacement)
    if not old or not new or old["object"].lower().split() != new["object"].lower().split():
        return correction
    before, after = quote + old.group(), replacement + new.group()
    # Only extend if keeping the old preposition fails the stricter spoken
    # rewrite check. An independently valid fix must stay separate from style.
    if grounded_rewrite(before, replacement + old.group()) or not grounded_rewrite(before, after):
        return correction
    return correction_from_pairs(answer, ((before, after),)) or correction


def correction_from_aligned_phrase(answer: str, quote: str, replacement: str) -> str | None:
    """Isolate a verb repair when the same suggestion also changes a fact."""
    if (not quote or not replacement or max(len(quote), len(replacement)) > 80
            or len(re.findall(rf"(?<!\w){re.escape(quote)}(?!\w)", answer, re.I)) != 1):
        return None
    before, after = quote.split(), replacement.split()
    edits = SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
    for change, context in zip(edits, edits[1:]):
        op, i, j, k, m = change
        if (op != "replace" or context[0] != "equal"
                or before[i].lower() in {"in", "on", "at", "to", "of", "for", "with", "by"}):
            continue
        # Carry the shared object into the card, not an incomplete "…with the".
        n = min(2, context[2] - context[1])
        pair = (" ".join(before[i:j + n]), " ".join(after[k:m + n]))
        fix = correction_from_pairs(answer, (pair,))
        if fix:
            return fix
    return None


def coach_part1_answer(question: str, answer: str, include_upgrade: bool,
                       profile: LearnerSupportProfile | None = None,
                       system_copy: bool = False, source: str = "text", *,
                       on_prefix: Callable[[str], bool] | None = None) -> Part1Feedback:
    kind = "system_copy" if system_copy else local_answer_kind(answer, source)
    # Only short-circuit decisions that already discard every model field.
    # Keep short answers in the normal path, including complete one-word replies.
    if kind in {"transcript_uncertain", "clarification", "instruction"}:
        return Part1Feedback((None, SAFE_ACTIONS[kind], None, True), kind=kind)
    adaptive = profile is not None
    state = profile.state if adaptive else "unknown"
    messages = feedback_messages(
        question[:2000], answer[:MAX_ANSWER_CHARS], include_upgrade,
        phase="part1", source=source, focused_part1=True, profile=profile,
    )
    support_state = state if adaptive else "standard"
    try:
        result = legacy.request_feedback(messages, on_prefix)
    except Busy:
        raise
    except Exception:
        logger.info("Part1 feedback outcome: adaptation=%s support_state=%s input_source=%s outcome=provider_error",
                    "adaptive" if adaptive else "standard", support_state, source)
        return Part1Feedback((None, None, None, False))
    if not isinstance(result, str):
        logger.info("Part1 feedback outcome: adaptation=%s support_state=%s input_source=%s outcome=invalid_result_type",
                    "adaptive" if adaptive else "standard", support_state, source)
        return Part1Feedback((None, None, None, False))
    logger.info("Part1 feedback completed: adaptation=%s support_state=%s input_source=%s input_chars=%s output_chars=%s",
                "adaptive" if adaptive else "standard", support_state, source,
                sum(len(m["content"]) for m in messages), len(result))
    required_fields = ("CORRECTION", "EXPRESSION_TIP", "UPGRADED_ANSWER")
    field_states = {label: feedback_field_state(result, label) for label in required_fields}
    # Older responses may also provide explicit anchor fields.
    anchor_states = {label: feedback_field_state(result, label) if re.search(rf"(?im)^{label}\s*:", result)
                     else "not_requested" for label in ("CORRECTION_QUOTE", "CORRECTION_REPLACEMENT")}
    invalid_fields = [label for label, value in field_states.items() if value in {"parse_failed", "empty"}]
    missing_upgrade = invalid_fields == ["UPGRADED_ANSWER"]
    if invalid_fields and not missing_upgrade:
        logger.info(
            "Part1 feedback outcome: adaptation=%s support_state=%s input_source=%s "
            "outcome=field_parse_failed fields=%s",
            "adaptive" if adaptive else "standard", support_state, source,
            ",".join(f"{label}:{field_states[label]}" for label in invalid_fields),
        )
        return Part1Feedback((None, None, None, False))

    get = lambda label: legacy.extract_feedback_field(result, label)
    model_kind = (get("ANSWER_KIND") or "").casefold()
    unfounded_transcript_kind = model_kind == "transcript_uncertain" and not has_explicit_transcript_gap(answer, source)
    if unfounded_transcript_kind:
        model_kind = "relevant"
    parsed = legacy.parse_coaching_notes(result)
    # A provider may repeat COVERAGE in ANSWER_KIND. Only recover a matching
    # pair, never let a direct/partial label override contrary evidence.
    if model_kind in {"direct", "partial"} and model_kind == parsed.coverage:
        model_kind = "relevant"
    if parsed.coverage in {"off_topic", "insufficient"} and model_kind not in SAFE_ACTIONS:
        model_kind = parsed.coverage
    kind = kind or model_kind
    kind = kind if kind in VALID_KINDS else "unknown"
    raw_correction, raw_tip = get("CORRECTION"), get("EXPRESSION_TIP")
    if missing_upgrade:
        # Only recover independently verified corrections from an incomplete reply.
        raw_rewrite = minimal = None
        status = "not_provided" if include_upgrade else "disabled"
    else:
        raw_rewrite, minimal, status = legacy.rewrite_fields(
            result, include_upgrade, answer=answer,
            has_issue=bool(raw_correction or parsed.errors or parsed.content_tip
                           or get("CORRECTION_QUOTE") or get("CORRECTION_REPLACEMENT")),
            direct=parsed.coverage == "direct" and get("GROUNDED") == "YES",
        )
    correction, correction_filter, correction_guard, rejected_pair = _primary_fix(
        answer, raw_correction, get("CORRECTION_QUOTE"), get("CORRECTION_REPLACEMENT")
    )
    tip = useful_expression_tip(answer, raw_tip)
    if raw_tip is None:
        tip_filter = "model_none"
    elif tip is None:
        tip_filter = "local_filter"
    else:
        tip_filter = "shown"
    rewrite = None
    if kind in SAFE_ACTIONS:
        correction, tip, rewrite = None, SAFE_ACTIONS[kind], None
        if raw_correction is not None:
            correction_filter = "answer_kind"
            correction_guard = "answer_kind"
        if raw_tip is not None:
            tip_filter = "answer_kind"
    if tip and correction and tip.lower() == correction.lower():
        tip = None
        tip_filter = "duplicate_correction"
    errors = ()
    if kind == "relevant" and len(answer) <= MAX_ANSWER_CHARS:
        errors = accepted_pairs(answer, parsed.errors)
    rewrite_guard = None
    if not include_upgrade:
        rewrite_state = "disabled"
    elif kind != "relevant":
        rewrite_state = "answer_kind"
    elif len(answer) > MAX_ANSWER_CHARS:
        rewrite_state, rewrite_guard = "grounding_guard", "length"
    elif get("GROUNDED") != "YES":
        rewrite_state = "model_not_grounded"
    else:
        fix = correction_text_anchors(correction)
        baseline = corrected_text(answer, errors + ((fix,) if fix else ()))
        rewrite, rewrite_state, rewrite_guard = select_natural(
            answer, raw_rewrite, minimal, source, fix, baseline=baseline, question=question,
            style_tip=tip if not raw_correction and not parsed.errors else None,
            verified_repairs=parsed.coverage == "direct" and fixes_agree(answer, fix, errors, parsed.errors),
            style_pair=legacy.style_anchor(answer, rejected_pair, parsed, raw_rewrite) if not correction else None,
            allow_original_sentences=(parsed.coverage == "direct" and not raw_correction and not parsed.errors
                                      and not get("CORRECTION_QUOTE") and not get("CORRECTION_REPLACEMENT")),
        )
    legacy.natural_selection(rewrite_state, rewrite_guard, primary=raw_rewrite, final=rewrite,
                             correction_proposed=raw_correction or parsed.errors or get("CORRECTION_QUOTE"))
    if not correction and kind == "relevant" and len(answer) <= MAX_ANSWER_CHARS:
        pairs = tuple(confirmed_pairs(answer, rewrite, errors)) if rewrite else errors
        correction = correction_from_pairs(answer, pairs)
        if correction:
            correction_filter = "error_pair_fallback"
        elif rejected_pair:
            correction = correction_from_aligned_phrase(answer, *rejected_pair)
            if correction:
                correction_filter = "phrase_fallback"
        if not correction and raw_correction and raw_rewrite and include_upgrade and get("GROUNDED") == "YES":
            correction = correction_from_single_inflection(answer, rewrite or raw_rewrite)
            if correction:
                correction_filter = "rewrite_inflection_fallback"
        if correction:
            correction_guard = "passed"
            if tip:
                tip = None
                tip_filter = "replaced_by_correction"
    if missing_upgrade and (not correction or kind != "relevant" or len(answer) > MAX_ANSWER_CHARS
                            or parsed.coverage not in {"direct", "partial"} or get("GROUNDED") not in {"YES", "NO"}):
        return Part1Feedback((None, None, None, False))
    if correction and rewrite:
        correction = _complete_correction(answer, rewrite, correction)
    logger.info(
        "Part1 feedback outcome: adaptation=%s support_state=%s input_source=%s answer_kind=%s "
        "model_uncertain_overridden=%s model_correction=%s model_quote=%s model_replacement=%s "
        "correction_filter=%s correction_guard=%s model_tip=%s tip_filter=%s "
        "model_rewrite=%s correction_source=%s rewrite_state=%s rewrite_guard=%s",
        "adaptive" if adaptive else "standard", support_state, source, kind, unfounded_transcript_kind,
        field_states["CORRECTION"], anchor_states["CORRECTION_QUOTE"],
        anchor_states["CORRECTION_REPLACEMENT"], correction_filter, correction_guard,
        field_states["EXPRESSION_TIP"], tip_filter,
        field_states["UPGRADED_ANSWER"], "correction" if correction else "tip" if tip else "none",
        rewrite_state, rewrite_guard,
    )
    observation = None
    support, reason, evidence = get("SUPPORT"), get("REASON"), get("EVIDENCE")
    if (adaptive and not unfounded_transcript_kind and kind == "relevant"
            and support in REASONS and REASONS[support] == reason
            and evidence and evidence in answer and len(evidence) >= 3 and len(answer) <= MAX_ANSWER_CHARS):
        observation = (support, reason)
    notes = legacy.CoachingNotes()
    if kind == "relevant" and len(answer) <= MAX_ANSWER_CHARS:
        if not rewrite and include_upgrade and get("GROUNDED") == "YES" and parsed.coverage == "direct":
            errors += misquoted_usage_pairs(answer, raw_rewrite, parsed.errors)
        notes = legacy.CoachingNotes(
            parsed.why if correction_filter in {"shown", "text_anchor_fallback"} else None,
            useful_expression_tip(answer, parsed.content_tip) if parsed.coverage != "direct" else None,
            errors,
            parsed.coverage,
            "shown" if rewrite else status,
            preserve_repairs=rewrite_state == "repair_paraphrase",
        )
    return Part1Feedback((correction, tip, rewrite, True), observation, kind, notes)
