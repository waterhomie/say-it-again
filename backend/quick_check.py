"""Conservative, local practice hints. Nothing here advances or scores a turn."""

import re

from .feedback_guard import VERB_ROOTS, has_past_context
from .feedback_morphology import regular_plural
from .learner_support_service import is_system_rewrite
from .part1_feedback_service import MAX_ANSWER_CHARS, grounded_correction_candidate, local_answer_kind
from .schemas import AnswerCorrection, AnswerFeedback, AnswerRequest

# Closed vocabulary avoids turning arbitrary plural nouns into verbs. In
# particular, "I can saw wood" and "we might found a club" are valid.
_BASES = (
    "arrive ask borrow bring buy come cook cost cycle do drive eat exercise enjoy feel finish get give go "
    "have help keep learn leave like listen live love make meet need open pack pay pick play prefer protect "
    "read record rent return ride run save sleep spend start study take talk teach travel try use visit wait "
    "wake walk want wash watch wear work write"
).split()


def _singular(verb: str) -> str:
    if verb == "have":
        return "has"
    if verb.endswith("y") and verb[-2] not in "aeiou":
        return verb[:-1] + "ies"
    return verb + ("es" if verb.endswith(("s", "ch", "sh", "o")) else "s")


_THIRD = {_singular(verb): verb for verb in _BASES}
_MODAL = re.compile(
    r"\b(?P<aux>(?:would|could|should|might|must)(?:n['’]t)?|will|can|may|cannot|(?:ca|wo)n['’]t)"
    r"(?: (?:not|also|only|still|rather|never))? (?P<verb>[a-z]+)\b", re.I,
)
# Restrict third-person subjects to declarative openings. Subjunctives
# ("I suggest she go") and inversions ("does she go") need more context.
_SUBJECT = re.compile(
    r"(?:^|[.!?]\s+|,\s+|\b(?:so|then|and|but) )"
    r"(?P<phrase>(?P<subject>i|we|you|they|she|he|it|my (?:sister|brother|mother|father|mum|dad|"
    r"grandmother|grandfather|(?:son|daughter|friend|partner|aunt|uncle|cousin|dog|cat)"
    r"(?= (?:often|usually|always|sometimes|never) ))) (?:often |usually |always |sometimes |never |only )?"
    r"(?P<verb>[a-z]+))\b", re.I,
)
# Require a direct object and an explicit noun boundary. In particular,
# "two book clubs" and "three photo albums" are correct as written.
_COUNTED = re.compile(
    r"(?:^|[.!?]\s+)(?:i|we|they|she|he) (?:bought|ordered|sent|packed|borrowed|took|sold) "
    r"(?P<phrase>(?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|[1-9]\d+) "
    r"(?P<noun>book|postcard|card|ticket|letter|photo|picture|pencil|pen|notebook|bag|shirt|box|sandwich))"
    r"(?=$|[.,!;]| (?:for|at|in|on|from|to|last|yesterday)\b)", re.I,
)
# Only the verb at a declarative opening. "I'm very like my dad" and
# "I very much like it" are both valid, as is the adjective "like-minded".
_VERY_LIKE = re.compile(r"(?:^|[.!?]\s+)(?i:i|we|they|you) (?P<phrase>very like)(?= [a-zA-Z])")


def _suggestions(answer: str, typed: bool):
    for match in _MODAL.finditer(answer):
        word = match["verb"].lower()
        base = _THIRD.get(word) or VERB_ROOTS.get(word)
        if not base or base not in _BASES or word in {"saw", "found"}:
            continue
        if match["aux"].lower() in {"can", "will", "may"} and not re.search(
            r"\b(?:i|we|you|they|he|she|it) $", answer[:match.start()], re.I
        ):
            continue
        if not typed and word in _THIRD:
            continue
        yield match[0], match[0][:-len(word)] + base, f"Use the base verb after “{match['aux']}”."
    # A transcript can lose a final s. Never infer number from it.
    if not typed:
        return
    for match in _VERY_LIKE.finditer(answer):
        yield match["phrase"], "really like", "Use “really” before the verb “like” to make it stronger."
    for match in _COUNTED.finditer(answer):
        noun, quote = match["noun"], match["phrase"]
        if noun.islower():
            yield quote, quote[:-len(noun)] + regular_plural(noun), "Use a plural noun after a number greater than one."
    # An uninflected verb in a past story may need a past form instead.
    if has_past_context(answer):
        return
    for match in _SUBJECT.finditer(answer):
        subject, word = match["subject"], match["verb"].lower()
        if subject.lower() in {"i", "we", "you", "they"}:
            fix = _THIRD.get(word)
        else:
            if subject == "IT" or (match.start() and not re.match(r"[.!?]", match[0])
                                   and not re.fullmatch(r"(?:yes|no|well|um)", answer[:match.start()], re.I)):
                continue
            # The past forms of read and cost are identical to the base form.
            fix = _singular(word) if word in _BASES and word not in {"read", "cost"} else None
        if fix:
            yield match["phrase"], match["phrase"][:-len(word)] + fix, (
                f"In the present simple, use “{fix}” with “{subject}”."
            )


def quick_check(body: AnswerRequest, answer: str) -> AnswerFeedback | None:
    """Return at most one unambiguous, verbatim correction. Leave coverage to the full review."""
    session = body.session
    if (not session.practice_mode or session.phase not in {"part1", "part2_long", "part2_followup", "part3"}
            or len(answer) > MAX_ANSWER_CHARS or local_answer_kind(answer, body.source)
            or is_system_rewrite(session, answer) or re.search(r'["“”‘\x60<>]|\?', answer)):
        return None
    for quote, replacement, reason in _suggestions(answer, body.source == "text"):
        if grounded_correction_candidate(answer, quote, replacement):
            return AnswerFeedback(coaching=True, available=True, correction=AnswerCorrection(
                sentence=f'Say "{replacement}" instead of "{quote}".',
                quote=quote, replacement=replacement, quote_in_answer=True, reason=reason,
            ))
    return None
