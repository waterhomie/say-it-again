"""Shared selection of a faithful spoken rewrite, separate from error detection."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from .feedback_guard import (
    align_arrival, changes_facts, changes_predicate, content_roots, contextual_repairs, normalize_spoken_text_for_similarity,
    REPEATED_ACTION, comparable_words, local_paraphrase, repeats_connector, retain_usage_degree, wording_only,
)
from .part1_paraphrase import (
    equivalent_phrasing, frequency_suggestion, ordered_roots, preserve_frequency, register_suggestion, spoken_predicates,
)
from .meaning_check import active_use_suggestion, recover_style
from .spoken_alignment import direct_reasons


FILLER_WORDS = {"um", "umm", "uh", "uhh", "er", "erm", "hmm", "ah", "eh"}
INTERNAL_MARKERS = r"\bALREADY_NATURAL\b|\b(?:ERROR_PAIRS|WHY|COVERAGE|CONTENT_TIP|UPGRADED_ANSWER|CORRECTION|EXPRESSION_TIP|SUPPORT|REASON|EVIDENCE|ANSWER_KIND|GROUNDED|MINIMAL_REWRITE|CORRECTION_QUOTE|CORRECTION_REPLACEMENT)\s*[:=]"
_DETACHED_STANCE = re.compile(
    r"(?:(?:\bnot|n['’]t)\s+(?:sure|certain|convinced|think|believe|expect|suppose)|\bdoubt)\s*[.;!?]+\s+(?=\w)", re.I
)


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
    # Check scope before punctuation is stripped. "I'm not sure I want it"
    # and "I'm not sure. I want it" have the same ordered words.
    if len(_DETACHED_STANCE.findall(answer)) != len(_DETACHED_STANCE.findall(rewrite)):
        return "stance_boundary"
    if repeats_connector(answer, rewrite):
        return "repeated_connector"
    # English tokenization discards non-Latin names. Replacing or dropping
    # a place in a bilingual transcript must not look like an exact match.
    if re.findall(r"[^\W\d_a-zA-Z]+", answer) != re.findall(r"[^\W\d_a-zA-Z]+", rewrite):
        return "unverified_name"
    # Removing a causal frame is only evidence for an ordered comparison.
    # Keep the original clauses intact in the independent entailment check.
    answer, rewrite = contextual_repairs(*(direct_reasons(spoken_predicates(t)) for t in (answer, rewrite)))
    reason = _aligned_reason(answer, rewrite, source=source, correction=False)
    if reason not in {"content_roots", "content_order", "qualifiers", "numbers"}:
        return reason
    if equivalent_phrasing(answer, rewrite, FILLER_WORDS if source == "audio" else set()):
        return None
    return reason


def _retains_error(answer: str, repaired: str, candidate: str) -> bool:
    """Check the original error in context, without requiring a verbatim replacement.

    'They go' elsewhere shouldn't invalidate 'she goes'. An omitted word
    such as the article in 'bought bike' has two unchanged neighbours.
    """
    if answer == repaired or repaired == candidate:
        return False
    # Equivalent verbs such as "like" and "enjoy" still provide the left
    # context for a missing article in "enjoy cup of tea".
    original, fixed, proposed = map(comparable_words, (answer, repaired, candidate))
    if proposed == fixed:
        return False
    alignment = SequenceMatcher(None, original, proposed, autojunk=False)
    unchanged = alignment.get_matching_blocks()
    proposals = {(a, b): (proposed[x:y], y) for tag, a, b, x, y in alignment.get_opcodes() if tag != "equal"}
    prepositions = {"to", "of", "with", "for", "about", "on", "in", "from", "at", "by"}
    for op, i, j, k, m in SequenceMatcher(None, original, fixed, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        # A third form in the exact same slot can also contradict the
        # correction ("go" -> "goes" vs "going", "listen to" vs "listen for").
        # Don't constrain a paraphrase that rewrites the surrounding phrase.
        other, end = proposals.get((i, j), ([], 0))
        if other and len(other) == m - k == 1 and other[0] != fixed[k]:
            # "On the same schedule" can be expressed as "at the same
            # time". Only compare prepositions with the same complement.
            if (({other[0], fixed[k]} <= prepositions and proposed[end:end + 3] == fixed[m:m + 3])
                    or (op == "replace" and content_roots(other)
                        and content_roots(other) == content_roots(fixed[k:m]))):
                return True
        for start, where, n in unchanged:
            if not n:
                continue
            # Adjacent fixes (e.g. "go in" -> "goes on") share a diff
            # block. Keeping either old word can leave a second error.
            if op == "replace" and j - i == m - k and max(i, start) < min(j, start + n):
                return True
            if start <= i <= j <= start + n:
                left = start < i or i == where == 0
                right = start + n > j or (j == len(original) and where + n == len(proposed))
                if (left and right) or (op != "insert" and (left or right)):
                    return True
    return False


def _blend_sentences(primary: str, minimal: str, source: str, answer: str, repaired: str,
                     *, keep_references: bool = False) -> str | None:
    """Use only whole, aligned, independently supported spoken sentences.

    Prefer a validated full alternative. For a purely stylistic suggestion
    the learner's own sentences can also stay in place. In that case only
    transfer a sentence if its references remain explicit and in order.
    """
    if re.search(INTERNAL_MARKERS, primary, re.I):
        return None
    split = r"(?<=[.!?])\s+(?=[A-Z])"
    spoken = re.split(split, primary.strip())
    safe = re.split(split, minimal)
    if keep_references and len(spoken) == len(safe) == 1:
        # A one-sentence answer may still have two independent parts.
        # Keep the original connector and require an explicit subject on
        # both sides. Never splice a correction or an implicit subject.
        clause = r" (because|but|if|although) (?=(?:i|we|he|she|they|it|you|my|our|the)\b)"
        left = re.split(clause, minimal, flags=re.I)
        right = re.split(clause, primary, flags=re.I)
        if (len(left) != 3 or len(right) != 3 or left[1] != right[1]
                or not _references(left[0]) or re.search(r"\b(?:even|only|as)\s*$", left[0], re.I)):
            return None
        for i in (0, 2):
            if (_references(left[i]) == _references(right[i]) and not wording_only(left[i], right[i])
                    and not rewrite_guard_reason(left[i], right[i], source=source)):
                left[i] = right[i]
        result = " ".join(left)

        # A rejected paraphrase can leave just an arbitrary "the" to "a"
        # swap in the other clause. This branch never handles verified fixes.
        def without_articles(text):
            return [word for word in comparable_words(text) if word not in {"the", "a", "an"}]

        return result if without_articles(result) != without_articles(minimal) else None
    if len(spoken) != len(safe) or not 2 <= len(safe) <= 24:
        return None
    originals, fixed = re.split(split, answer), re.split(split, repaired)
    for index, (before, after) in enumerate(zip(safe, spoken)):
        if keep_references and _references(before) != _references(after):
            continue
        if len(originals) == len(fixed) == len(safe) and _retains_error(originals[index], fixed[index], after):
            continue
        if not wording_only(before, after) and not rewrite_guard_reason(before, after, source=source):
            safe[index] = after
    result = " ".join(safe)
    return result if result != minimal else None


def _references(text: str) -> list[str]:
    pronouns = {"i", "you", "he", "she", "we", "they", "it", "us", "me", "him", "her", "them", "there",
                "these", "those", "this", "my", "your", "his", "our", "their", "its"}
    return [word for word in comparable_words(text) if word in pronouns]


def _precise_routine(answer: str, text: str) -> str:
    """Keep the answer about a particular action, not the speaker's whole routine."""
    if REPEATED_ACTION.search(answer):
        return REPEATED_ACTION.sub(r"\1 at the same time ", text)
    return text


def _align_purpose(answer: str, repaired: str, proposal: str) -> str:
    """Keep the verified form when the model gave two valid purpose clauses.

    A proposed 'to read' still contains 'read' from 'for read'. Align it
    with the separately checked 'for reading' only if the rest also agrees.
    """
    if repaired == answer or not re.search(r"\bfor [a-z]+ing\b", repaired, re.I):
        return proposal
    for match in re.finditer(r"\bto ([a-z]+)\b", proposal, re.I):
        base = match[1].casefold()
        if not re.search(rf"\bfor {re.escape(base)}\b", answer, re.I):
            continue
        for stem in {base, base.removesuffix("e"), base + base[-1]}:
            aligned = proposal[:match.start()] + f"for {stem}ing" + proposal[match.end():]
            if normalize_spoken_text_for_similarity(aligned) == normalize_spoken_text_for_similarity(repaired):
                return aligned
    return proposal


def _explicit_subject(question: str, answer: str, candidate: str) -> str:
    # Resolve only a direct echo of the unique noun phrase in a yes/no
    # question. Never import a person, a second option or a new reason.
    # Match the predicate too, e.g. "Should cities make transport free?"
    # can supply "transport" only in "it should be free".
    opening = r"^((?:i (?:do not |don't )?think )?)"
    # "I think it should" can echo the exact predicate of the question.
    # Do not license an added opinion or a second alternative.
    predicate = re.fullmatch(r"Should (?:[a-z]+ ){1,3}be ([a-z]+)(?: to (?:read|use|access))?\?",
                             question.strip(), re.I)
    if (predicate and not re.search(r"\b(and|or|not)\b", question, re.I)
            and re.match(opening + r"it should(?=[,.!?]|$)", answer, re.I)):
        return re.sub(opening + rf"it should be {predicate[1]}(?=[,.!?]|$)", r"\1it should", candidate, flags=re.I)
    match = re.fullmatch(r"Should (?:[a-z]+(?: [a-z]+)? make )?([a-z]+(?: [a-z]+){0,2}?) (?:be )?([a-z]+)\?",
                         question.strip(), re.I)
    if (not match or re.search(r"\b(and|or|they|he|she|it|make)\b", match[1], re.I)
            or not re.search(rf"\bit should be {re.escape(match[2])}\b", answer, re.I)):
        return candidate
    if re.match(opening + r"it should\b", answer, re.I):
        return re.sub(opening + re.escape(match[1]) + r" should\b", r"\1it should", candidate, flags=re.I)
    return candidate


def _retain_subject(question: str, answer: str, candidate: str) -> str:
    """Keep the learner's own subject when simplifying a repeated stance."""
    opinion = re.fullmatch(r"In my opinion, I think they ((?:could|might|may|would|should) ([a-z]+) .+)", answer)
    if opinion:
        subject = re.fullmatch(rf"(?:Would|Should|Could) ([a-z]+(?: [a-z]+){{0,3}}s) {opinion[2]}(?: [^?]+)?\?", question)
        if subject and not re.search(r"\b(?:and|or|not)\b", subject[1]):
            for stance in ("In my opinion, ", "I think "):
                if candidate == f"{stance}{subject[1]} {opinion[1]}":
                    return f"{stance}they {opinion[1]}"
    return candidate


@dataclass(frozen=True)
class _AnswerEvidence:
    """One scope for both supplied drafts and every locally rebuilt alternative.

    The display text retains its own wording. Comparisons may expand an
    ellipsis. Only a separately checked baseline can authorise another
    comparison after an initial veto.
    """
    answer: str
    repaired: str
    source: str
    question: str
    checked_baseline: bool
    allow_local_paraphrase: bool

    def restore(self, proposal: str) -> str:
        """Only reintroduce details supported by the original or an anchored repair."""
        answer, repaired = self.answer, self.repaired
        text = _precise_routine(answer, re.sub(r"\s+", " ", proposal).strip())
        # Generic "by car" differs from "in a small car". Only repair a
        # literal shortening of the learner's own description of a vehicle.
        if answer.count(" by means of ") == 1 and text == answer.replace(" by means of ", " by "):
            head, vehicle = answer.split(" by means of ")
            if (re.search(r"\b(?:got there|went|came|travelled|traveled|arrived)$", head, re.I)
                    and re.match(r"(?:an?|the|my|our) (?:(?:small|little|old|new|large) )?"
                                 r"(?:car|boat|taxi|van)\b", vehicle, re.I)):
                text = head + " in " + vehicle
        text = preserve_frequency(answer, text)
        text = retain_usage_degree(answer, text)
        text = align_arrival(answer, text)
        text = _align_purpose(answer, repaired, text)
        # A short ellipsis after a motion verb can drop the destination.
        # Restore it only when this yields exactly the verified corrections.
        if repaired != answer and re.search(r"\b(?:go|goes|went|arrive|return) there\b", repaired, re.I):
            explicit = re.sub(r"\b(go|goes|went|arrive|return)\b", r"\1 there", text, count=1, flags=re.I)
            if normalize_spoken_text_for_similarity(explicit) == normalize_spoken_text_for_similarity(repaired):
                text = explicit
        return text

    def comparison(self, text: str) -> str:
        repaired = self.repaired
        comparison = _explicit_subject(self.question, self.answer, text)
        # A duration can be the subject of "was enough [time] to ...".
        # Compare the ellipsis locally and keep checking the full answer.
        if re.search(r"\b(?:seconds?|minutes?|hours?|days?|weeks?)\b", repaired, re.I):
            short = re.sub(
                r"\b((?:seconds?|minutes?|hours?|days?|weeks?)(?: (?:last|this|next) \w+)?(?:,? which)? "
                r"(?:is|was|are|were)(?:n't| not)? enough) time to\b",
                r"\1 to", comparison, flags=re.I,
            )
            if normalize_spoken_text_for_similarity(short) == normalize_spoken_text_for_similarity(repaired):
                comparison = short
        return comparison

    def check(self, proposal: str | None) -> tuple[str | None, str | None]:
        answer, repaired = self.answer, self.repaired
        if not proposal:
            return None, "missing"
        if wording_only(answer, proposal):
            return None, "unchanged"
        text = self.restore(proposal)
        comparison = self.comparison(text)
        # A short correction can leave its old preposition attached.
        # Check the original first, then use verified repairs as context.
        reason = rewrite_guard_reason(answer, comparison, source=self.source)
        if reason and self.checked_baseline:
            reason = rewrite_guard_reason(repaired, comparison, source=self.source)
        if reason == "content_roots" and self.allow_local_paraphrase and local_paraphrase(repaired, comparison):
            reason = None
        if reason:
            return None, reason
        if _retains_error(answer, repaired, text):
            return None, "residual_error"
        if wording_only(answer, comparison):
            return None, "unchanged"
        return text, None


def _preserves_repaired_sentences(answer: str, repaired: str, rebuilt: str) -> bool:
    split = r"(?<=[.!?])\s+(?=[A-Z])"
    original, fixed, actual = (re.split(split, value.strip()) for value in (answer, repaired, rebuilt))
    return (1 < len(original) == len(fixed) == len(actual)
            and all(old == new or new == shown for old, new, shown in zip(original, fixed, actual)))


def select_natural(answer: str, primary: str | None, minimal: str | None, source: str,
                   fix: tuple[str, str] | None = None, *,
                   baseline: str | None = None, question: str = "",
                   style_tip: str | None = None,
                   allow_local_paraphrase: bool = False,
                   verified_repairs: bool = False,
                   style_pair: tuple[str, str] | None = None,
                   allow_original_sentences: bool = False) -> tuple[str | None, str, str | None]:
    """Both proposals must pass independently. A Top Fix is neither required nor sufficient."""
    repaired = baseline or answer
    if fix and repaired == answer:
        quote, replacement = fix
        matches = list(re.finditer(rf"(?<!\w){re.escape(quote)}(?!\w)", answer, re.I))
        if len(matches) == 1:
            match = matches[0]
            repaired = answer[:match.start()] + replacement + answer[match.end():]

    style_only = not fix and repaired == answer
    evidence = _AnswerEvidence(answer, repaired, source, question,
                               checked_baseline=bool(baseline and baseline != answer),
                               allow_local_paraphrase=allow_local_paraphrase)
    checked = evidence.check

    natural, reason = checked(primary)

    def finish(selected, state):
        # Use the corrected answer as the reference for the style pass only
        # when all repairs were verified independently of the paraphrase.
        if primary and reason in {"content_roots", "content_order", "predicate", "qualifiers"}:
            text = evidence.restore(primary)
            if style_only and (allow_original_sentences or style_pair):
                recovered = recover_style(answer, _retain_subject(question, answer, text), selected, source=source)
                # Some fluent alternatives are labelled CORRECTION despite
                # no actual error being reported. Never apply a rejected
                # pair itself. Check that the independently supported text
                # actually contains the suggested change before using it.
                if recovered and not allow_original_sentences and style_pair:
                    old, new = style_pair
                    if (not old or not new or answer.casefold().count(old.casefold()) != 1
                            or old.casefold() in recovered.casefold() or new.casefold() not in recovered.casefold()):
                        return selected, state, reason
                if recovered and recovered != selected and not wording_only(answer, recovered):
                    return recovered, "style_recovery", reason
            elif (verified_repairs and repaired != answer and (not selected or wording_only(repaired, selected))
                  and not _retains_error(answer, repaired, text) and not wording_only(answer, text)):
                recovered = recover_style(repaired, text, source=source)
                if recovered == text:
                    return text, "repair_paraphrase", reason
                # A rejected clause mustn't erase a good edit in a different
                # sentence. Only use a reconstruction when all sentences
                # with corrections remain intact, including the fixes.
                if (recovered and not wording_only(repaired, recovered)
                        and _preserves_repaired_sentences(answer, repaired, recovered)):
                    return recovered, "repair_paraphrase", reason
        return selected, state, reason

    if minimal and (not natural or wording_only(natural, minimal)):
        fallback, fallback_reason = checked(minimal)
        if fallback:
            if not natural and primary and reason != "internal_marker":
                if style_only:
                    # A minimal alternative might shorten just the first
                    # phrase. Keep supported changes elsewhere in the story.
                    extra, _ = checked(register_suggestion(fallback, primary))
                    fallback = extra or fallback
                blend, _ = checked(_blend_sentences(primary, fallback, source, answer, repaired))
                if blend:
                    return finish(blend, "sentence_fallback")
            return finish(fallback, "minimal_fallback")
        if not natural and reason in {"missing", "unchanged"}:
            reason = fallback_reason
    if not natural and not fix and primary and style_tip:
        fallback, _ = checked(frequency_suggestion(answer, primary, style_tip))
        if fallback:
            return finish(fallback, "frequency_fallback")
    if not natural and style_only and primary and reason not in {"internal_marker", "unchanged"}:
        fallback, _ = checked(register_suggestion(answer, primary))
        if fallback or allow_original_sentences:
            blend, _ = checked(_blend_sentences(primary, fallback or answer, source, answer, repaired,
                                                 keep_references=not fallback))
            if blend:
                return finish(blend, "sentence_fallback")
        if fallback:
            return finish(fallback, "phrase_fallback")
        # A model may label a register change as a correction. Keep only
        # the learner-derived wording, without asserting a grammar error.
        if reason in {"content_roots", "predicate", "qualifiers"}:
            active = active_use_suggestion(answer, primary)
            if active:
                return active, "phrase_fallback", reason
    state = {None: "shown", "missing": "not_provided", "unchanged": "unchanged"}
    return finish(natural, state.get(reason, "grounding_guard"))
