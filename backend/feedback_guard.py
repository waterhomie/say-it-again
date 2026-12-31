"""Shared, local checks for model-suggested edits to a spoken answer."""

from __future__ import annotations

from collections import Counter
from datetime import date
from difflib import SequenceMatcher
import re

from .feedback_morphology import (
    DIFFICULTY, IRREGULAR_PLURAL as _IRREGULAR_PLURAL, IRREGULAR_ROOTS, SIMPLE_PAST, morphology_candidates, past_form,
    regular_plural as _plural,
)


GRAMMAR_WORDS = set("a an the to of in on at for with and or but is are am was were be been being do does did have has had it that which who as than so very really well".split())
FACT_QUALIFIERS = set((
    "not never no without sometimes usually often always rarely hardly seldom every daily morning "
    "night weekly because although if might may could would perhaps maybe once twice yesterday "
    "today tomorrow last next one two three four five six seven eight nine ten eleven twelve"
).split())


def normalize_spoken_text_for_similarity(text: str) -> str:
    text = text.lower().replace("’", "'")
    replacements = {
        "i'm": "i am",
        "don't": "do not",
        "can't": "cannot",
        "it's": "it is",
        "that's": "that is",
        "you're": "you are",
        "i've": "i have",
        "i'd": "i would",
        "i'll": "i will",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    text = re.sub(r"n['’]t\b", " not", text.replace("won't", "will not"))
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


_DIRECTION = re.compile(
    r"\b(?:towards?|in the direction of|away from|"
    r"(?:walk(?:s|ed|ing)?|go|went|going|run|ran|running|drive|drove|driving|ride|rode|riding|"
    r"travel(?:s|led|ed|ling|ing)?|head(?:s|ed|ing)?|proceed(?:s|ed|ing)?) (along|across))\b"
)
_EMPHASIS = re.compile(r"\b([a-z]{2,}ing) and \1\b")
_AFFIRMATIVE_DO = re.compile(r"\b(?:i|we|you|they|he|she|it) (?:do|does|did) ([a-z]+)\b")
_DELIBERATION = re.compile(r"\b(?:consider(?:s|ed|ing)?|think(?:s|ing)? (?:about|of)|thought (?:about|of)) "
                           r"(?=(?:not )?[a-z]{2,}ing\b)")


def _verb_emphasis(text: str) -> tuple[int, int]:
    # "I did tell her" stresses the action. Exclude negatives and
    # noun phrases such as "I did homework".
    emphatic = sum(verb in SIMPLE_PAST or verb == "mention" for verb in _AFFIRMATIVE_DO.findall(text))
    # "I might consider going" is a weaker commitment than "I might go".
    return emphatic, len(_DELIBERATION.findall(text))


def changes_motion_or_emphasis(before: str, after: str) -> bool:
    """Keep direction, emphasis and the distinction between considering and acting."""
    def cues(text):
        text = text.casefold()
        # "Across the whole country" can express coverage, not travel.
        routes = [m[1] or ("away" if m[0] == "away from" else "toward")
                  for m in _DIRECTION.finditer(text)]
        return routes, _EMPHASIS.findall(text), _verb_emphasis(text)
    return cues(before) != cues(after)


def changes_facts(before: str, after: str) -> bool:
    """Compare ordered facts, including repeated amounts and negative contractions."""
    def details(text: str):
        words = normalize_spoken_text_for_similarity(text).replace("cannot", "can not").split()
        return (re.findall(r"\d+(?:[.:]\d+)*", text),
                ["really" if word == "very" else word for word in words
                 if word in FACT_QUALIFIERS or word in {"very", "really"}])
    return details(before) != details(after) or changes_motion_or_emphasis(before, after)


def comparable_words(text: str) -> list[str]:
    text = normalize_spoken_text_for_similarity(text)
    # "I like it quiet" already has a valid object complement. Adding
    # "to be" here is optional, unlike "I want to be quiet".
    text = re.sub(r"\b(like[sd]?|prefer(?:s|red)?) it to be "
                  r"(?=(?:quiet|warm|hot|cold|cool|dark|bright|simple|clean|spicy|sweet)\b)", r"\1 it ", text)
    text = re.sub(r"\bon my own\b", "by myself", text)
    text = re.sub(r"\bat weekends\b", "on weekends", text)
    text = re.sub(r"\bsuccessful at (?=[a-z]+ing\b)", "successful in ", text)
    text = re.sub(r"\b(depends?) (?:on|upon) (?=(?:what|where|which|when|how|whether|who)\b)", r"\1 ", text)
    # With a relative clause the preposition can be omitted for concision.
    text = re.sub(r"\bon (?=every (?:single )?(?:day|morning|evening|night) (?:that|when)\b)", "", text)
    variants = {"enjoy": "like", "enjoys": "likes", "enjoyed": "liked", "enjoying": "liking"}
    return [variants.get(word, word) for word in text.split()]


def wording_only(before: str, after: str) -> bool:
    """A stylistic alternative alone isn't evidence of an error in speech."""
    return comparable_words(before) == comparable_words(after)


VERB_ROOTS = {**IRREGULAR_ROOTS, "goes": "go", "got": "get", "gotten": "get", "rang": "ring"}


# Check finite verbs before reducing them to roots. "I lived" and "I live"
# have the same root, but only one claims the speaker still lives there.
_PAST_CUE = re.compile(
    r"\b(?:yesterday|ago|(?<!the )last time|(?<!since )last (?:night|week|month|year|weekend|summer|winter|autumn|fall|"
    r"spring|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|when (?:i|he|she|we|they) (?:was|were))\b"
)
_LAST_MONTH = re.compile(
    r"(?<!since )\blast (?:january|february|march|april|may|june|july|august|"
    r"september|october|november|december)\b"
)
_DATED_END = re.compile(
    r"\b(?:in|during) (?:(?:the )?(?:spring|summer|autumn|fall|winter) (?:of )?)?((?:19|20)\d{2})$"
)
_PAST_FORMS = {"was", "were", "had", "did"} | (set(VERB_ROOTS) - {"goes"})
_PREDICATE = re.compile(
    r"\b(i|you|we|he|she|they) (am|are|is|was|were|have|has|had) (?:not )?(?:a|an|the|my|our|their)\b"
)
_TRAVEL = re.compile(
    r"\b(?:go|went|walk|walked|cycle|cycled|bike|biked|ride|rode|riding|drive|drove|travel|commute|"
    r"(?:take|takes|took) (?:it|me|us|you|him|her|them)) "
    r"(to|from|at|in|around|through|towards|for)\b"
)
_PARTICIPANT = re.compile(
    r"\b(?i:to|with|for|from|of) (?:[A-Z][a-z]+|(?i:(?:my|our|your|their|his|her) [a-z]+|"
    r"me|us|him|her|them|you|(?:the )?(?:people|kids|children|students|friends|parents)))\b"
)
_LOCATION = re.compile(r"\b(in|on) ((?:my|our|your|their|his|her|this|that|the) [a-z]+)\b")


def _past_markers(words: list[str]) -> list[str]:
    return [word for word in words if word in _PAST_FORMS
            or (len(word) > 3 and word.endswith("ed") and not word.endswith("eed"))]


def _perfect_forms(text: str) -> list[str]:
    # "I've lived here" describes a different time span from "I lived here".
    # The normalized contraction in "she's never been" is "she s".
    verbs = re.findall(r"\b(?:have|has|had|(?:he|she) s) (?:(?:not|never|already|always|just) )?(\w+)", text)
    return [verb for verb in verbs if verb == "been" or _past_markers([verb])]


def _protected_details(raw: str, text: str) -> tuple:
    """Preserve distinctions that disappear when function words and suffixes are removed."""
    return (
        # Keep the word order in a quoted question. An indirect question
        # can use statement order but the direct quote cannot.
        re.findall(r"""(?:^|[“"‘':]\s*)(where|when|how|why|what) (is|was|are|were) (it|they|you|we|he|she)\b""",
                   raw.lower()),
        # Confirmed embedded questions are already aligned. In a direct
        # question even "have you put" (unchanged participle) must keep its order.
        re.findall(r"\b(?:where|when|how|why|what) (?:had|has|have) (?:it|they|i|you|we|he|she)\b", text),
        re.findall(r"\b(?:has|had|have) (?:any|some|no|every)(?:one|body|thing)\b", text),
        # Run before equivalent phrasing can discard a stressed auxiliary.
        _verb_emphasis(text),
        # A participle correction cannot change the passive to the active.
        re.findall(r"\b(?:should|must|could|would|might|may|can|will)(?: not)? be\b", text),
        # Sharing a root cannot turn "have trouble focusing" into "have trouble focuses".
        re.findall(rf"\b{DIFFICULTY} ([a-z]+)\b", text),
        # A counted compound may already have a plural head. Don't
        # add a plural to its modifier ("two bicycles wheels").
        re.findall(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|\d+) ([a-z]+s) "
                   r"[a-z]+s (?=are|were|have|can|could|will)\b", text),
        # A couple of ticket machines and plenty of time are already
        # correct. Only align changes with independent head noun evidence.
        re.findall(r"\ba couple of ([a-z]+)\b", text),
        re.findall(r"\bthere (is|are|was|were) plenty of\b", text),
        re.findall(r"[$£€¥%]", raw),
        # Fixing a/an doesn't change the count, including "a second-hand guitar".
        re.findall(r"\ban? (second|minute|hour|day|week|month|year)\b", text),
        re.findall(r"\b(for|in|per) an? (second|minute|hour|day|week|month|year)\b", text),
        # Dropping "for" or "to" changes who receives the money.
        re.findall(r"\b(?:pay|paid|pays|paying) (for|to) (?=(?:my|your|our|their|his|her|him|them|me|you)\b)", text),
        # In "a tin can costs ...", can is a noun, not a modal verb.
        re.findall(r"\b(?:(?:tin|soda|drink|metal|aluminium|aluminum) can|(?:my|your|the) will) ([a-z]+s)\b", text),
        re.findall(r"\b(?:a )?(?:few|little)\b", text),
        len(re.findall(r"\b(?:have|has|had) to\b", text)),
        # In "devoted the time I had to helping", "to" belongs to
        # "devoted". Turning the gerund into an obligation changes the claim.
        re.findall(r"\b(?:time|money|energy|attention)(?: that)? (?:i|we|they|he|she|you) "
                   r"(?:have|has|had) to (\w+ing)\b", text),
        len(re.findall(r"\b(?:am|is|are|was|were|be|being|get|gets|got) used to\b", text)),
        # "On Sundays" and "on Sunday mornings" both specify a recurring event.
        re.findall(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day(?: (?:morning|afternoon|evening|night))?s\b", text),
        # Preserve "my friends" vs "my friend" but allow "two friend" -> "two friends".
        re.findall(r"\b(?:my|our|your|their|his|her) "
                   r"(?:(?:younger|older|elder|little|young|close|best|new|old) )?([a-z]{2,}s)\b", text),
        # A definite count of units is separate from the following mass noun.
        re.findall(r"\bthe (?:piece|item|cup|glass|bottle|bag|slice)(s?) of\b", text),
        # A WH noun phrase can itself be the subject. It cannot suddenly
        # become the complement in "which song the best is".
        re.findall(r"\b(?:which|what) \w+ (is|are|was|were) (?:the|my|your|our|their|his|her)\b", text),
    )


_DEFINITE_HEAD = re.compile(
    r"\b(?<!of )(?<!both )the ([a-z]+)(?=$|[.,!?;]| (?:in|on|at|by|under|with|without|"
    r"to|from|for|before|after|because|and|or|but)\b)"
)


def changes_definite_number(before: str, after: str) -> bool:
    """Stemming can hide a change to the number of specific objects."""
    # Compare only an identifiable head, never a noun modifier ("the
    # ticket office"). Counted groups and subject agreement need their
    # own evidence. An unmodified "the ticket" provides none.
    a, b = (Counter(_DEFINITE_HEAD.findall(t.casefold())) for t in (before, after))
    if a == b:
        return False
    lost, added = a - b, b - a
    return any(_IRREGULAR_PLURAL.get(n, _plural(n)) in other
               for nouns, other in ((lost, added), (added, lost)) for n in nouns)


_SPECIFIC_SUBJECT = re.compile(
    r"\b(?:the|this|that) "
    r"((?:(?!(?:the|this|that|and|or|but|because|is|was|are|were)\b)[a-z]+ ){0,4}?)"
    r"([a-z]+) (is|was)\b"
)


def _generalises_subject(before: str, after: str) -> bool:
    """A particular place or item cannot stand for its entire category."""
    # A surface paraphrase elsewhere must not turn one child, place or
    # possession into several. Leave numbered plurals to agreement checks.
    for match in re.finditer(r"\b(there is|there was|have|has|had|with) an? ([a-z]+)\b", before):
        if after.count(match[0]) >= before.count(match[0]):
            continue
        verb = {"there is": "there are", "there was": "there were"}.get(match[1], match[1])
        # The first word can be a modifier, e.g. a younger sister or
        # a local bus stop. Require the same words leading up to the noun.
        tail = before[match.start(2):].split()[:4]
        for i, noun in enumerate(tail):
            if noun in {"and", "but", "or", "for", "in", "of", "with", "is", "was", "that", "who"}:
                break
            phrase = " ".join([verb, *tail[:i], _plural(noun)])
            generic = re.compile(rf"\b{re.escape(phrase)}\b")
            if len(generic.findall(after)) > len(generic.findall(before)):
                return True
    for match in _SPECIFIC_SUBJECT.finditer(before):
        if after.count(match[0]) >= before.count(match[0]):
            continue
        modifiers, noun, verb = match.groups()
        # A numbered group may need both a plural noun and verb for agreement.
        if re.search(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|both|many|few|several)\b", modifiers):
            continue
        plural = _plural(noun)
        copula = "are" if verb == "is" else "were"
        generic = re.compile(rf"(?<!the )(?<!these )(?<!those )\b{modifiers}{plural} {copula}\b")
        # Both claims may already coexist ("the path is narrow, but paths are useful").
        if len(generic.findall(after)) > len(generic.findall(before)):
            return True
    return False


def has_past_context(text: str) -> bool:
    text = text.lower()
    return bool(_PAST_CUE.search(text) or _LAST_MONTH.search(text) or re.search(
        r"\b(?:was|were|used to|in the past|back then|during my childhood|in (?:19|20)\d{2})\b", text
    ))


_PERSON = r"(?:sister|brother|mother|father|mum|dad|grandmother|grandfather|friend|neighbou?r|teacher)"
_PAST_EVENTS = {form for base, form in SIMPLE_PAST.items() if form != base} | {"had", "was", "were"}


def _single_verb_repair(words: list[str], index: int, replacement: str) -> bool:
    """Use the immediate clause as tense evidence for a single verb change."""
    verb = words[index]
    prefix = " ".join(words[:index]).rsplit("sentencebreak", 1)[-1].strip()
    # Retain the auxiliary and its polarity. "Saw" and "found" can be base
    # verbs ("I could saw wood", "I might found a company").
    if re.search(r"\b(?:i|we|you|they|he|she|it) "
                 r"(?:(?:can|cannot|could|might|may|must|will|would|should)(?: not)?|used to)$", prefix):
        return verb not in {"saw", "found"} and VERB_ROOTS.get(verb) == replacement

    # The past is already carried by "didn't" or habitual "used to".
    # Only undo an extra past inflection on the very next word. Exclude
    # "got used to" and base verbs that also look like past forms.
    if (prefix.endswith(" did not")
            or re.search(r"\b(?:my|our|your|their|his|her|the) [a-z]+ used to$", prefix)):
        doubled = re.fullmatch(r"([a-z]*[aeiou]([bdgmnprt]))\2ed", verb)
        return verb not in {"saw", "found"} and (
            SIMPLE_PAST.get(replacement) == verb
            or (verb.endswith("ed") and _SILENT_E.get(verb) == replacement)
            or bool(doubled and doubled[1] == replacement)
        )

    # Require a completed action in this same sentence, never a time cue
    # several claims away. Reject explicit present-day or habitual readings.
    suffix = " ".join(words[index + 1:]).split("sentencebreak", 1)[0]
    # A dated job or stay can license a tense repair. Keep this local to
    # one verb and its place. A building's opening year cannot date the job.
    if prefix in {"i", "we", "they", "he", "she", "you"} and SIMPLE_PAST.get(verb) == replacement:
        dated = _DATED_END.search(suffix)
        if dated and int(dated[1]) < date.today().year:
            place = suffix[:dated.start()].strip()
            if not place or (re.fullmatch(r"(?:at|in|near|to)(?: [a-z]+){1,5}", place)
                             and not _past_markers(place.split())
                             and not re.search(r"\b(?:i|we|they|you|he|she|it|that|which|who|where|when|"
                                               r"but|and|since|now|still|today|every|set|from|[a-z]*built)\b", place)):
                return True
    # A singular person followed by a bare verb is already ungrammatical.
    # Date it only from the immediately linked past action, not a different
    # sentence, an earlier anecdote or a general statement about that person.
    subject = rf"(?:my|our|his|her|their|your) (?:(?:eldest|older|younger|youngest) )?{_PERSON}"
    clause = prefix.rsplit(" but ", 1)[-1]
    if (SIMPLE_PAST.get(verb) == replacement and not verb.endswith("s")
            and not re.search(r"\b(?:now|today|always|usually|often|every|still|will|tomorrow|currently|"
                              r"regularly|sometimes|normally|daily|weekly|these days)\b", suffix)):
        event = None
        if re.fullmatch("when " + subject, clause):
            event = re.match(r"(?:(?:back|home|in|out) )?(?:she|he|i|we|they) (\w+)\b", suffix)
        elif re.fullmatch(subject, clause):
            event = re.match(r"(?:(?:in|back|home|out) )?the (?:night|day|week) before and (\w+)\b", suffix)
        if event and event[1] in _PAST_EVENTS:
            return True
    # Coordinated past habits may repeat a subject. Require a malformed
    # bare verb and two earlier past events, not just an adverb of frequency.
    habit = re.fullmatch(r"(he|she) (?:never|always|usually|often) (\w+) (.+) and \1 (?:always|usually|often)", prefix)
    if (habit and _past_markers([habit[2]]) and _past_markers(habit[3].split())
            and not re.search(r"\b(?:but|if|now|today|still|currently|these days|tomorrow|will)\b", prefix + " " + suffix)):
        return SIMPLE_PAST.get(verb) == replacement
    if re.search(r"\b(?:but|if|because|although|today|now|always|usually|often|every|daily|still)\b",
                 prefix + " " + suffix):
        return False
    action = r"(i|we) (\w+)(?: (?!and\b|or\b|when\b|i\b|we\b|he\b|she\b|they\b|you\b)\w+){0,8}"
    past = re.fullmatch(action + r" and then(?: \1)?", prefix)
    if not past:
        past = re.fullmatch("when " + action + r" \1", prefix)
    if not past:
        # A change of subject needs additional evidence: "they gives" and
        # "she give" are malformed. Leave a valid present verb untouched.
        past = re.fullmatch(action + r" and (she|he|they)", prefix)
        if not past or (past[3] == "they") != verb.endswith("s"):
            return False
        if past[3] == "they":
            verb = verb[:-1]
    if not _past_markers([past[2]]) or past[2] in {"saw", "found", "used"}:
        return False
    return VERB_ROOTS.get(replacement) == verb or replacement == verb + ("d" if verb.endswith("e") else "ed")


_CONTINUING = {
    "live", "work", "study", "know", "own", "like", "prefer", "believe", "want", "love", "need",
    "use", "keep", "have", "understand", "remember", "miss", "hate", "wear",
}
_SHARED_ACTION = re.compile(
    r"([a-z]+) (?:it )?(?:(?!(?:i|you|we|he|she|it|they|to|or|and|that|if|when|which|who|how|but|because|not) )"
    r"[a-z]+ ){0,8}and$"
)


def _linked_event(prefix: str, verb: str, replacement: str) -> bool:
    """The same subject must own both actions, with local past evidence."""
    if verb in _CONTINUING or SIMPLE_PAST.get(verb) != replacement:
        return False
    dated = re.fullmatch(r"when (i|we|they|he|she) (\w+)(?: home| there| back| inside| outside)? \1(.*)", prefix)
    if dated and dated[2] in _PAST_EVENTS:
        if not dated[3]:
            return True
        first = _SHARED_ACTION.fullmatch(dated[3].strip())
    elif prefix.startswith(("he ", "she ")):
        first = _SHARED_ACTION.fullmatch(prefix.split(" ", 1)[1])
    else:
        return False
    # A causative or perception verb can govern two bare verbs. Their
    # subject may be the object of the first verb ("helped us cook and eat").
    if not first or first[1] in {
        "see", "saw", "watch", "watched", "hear", "heard", "feel", "felt", "make", "made",
        "have", "had", "help", "helped", "find", "found", "was", "were", "do", "did",
    }:
        return False
    return first[1] in _PAST_EVENTS or bool(dated and first[1] in SIMPLE_PAST)


def _dated_action(prefix: str, verb: str, suffix: str, replacement: str) -> bool:
    """The action must be dated by a linked past verb in its own sentence."""
    if (verb not in SIMPLE_PAST or SIMPLE_PAST[verb] != replacement or verb in _CONTINUING
            or not re.fullmatch(r"(?:my|our|the|a|an) [a-z]+", prefix)):
        return False
    if re.match(r"(?:before|after) (?:i|we|he|she|they|you) did\b", suffix):
        return True
    # A request and its explicit reply. Don't date the verb from an unrelated
    # past event later in the sentence, e.g. "I work here and I moved in May".
    return verb in {"ask", "invite", "tell"} and bool(re.match(
        r"(?:me|him|her|us|them) to \w+(?: \w+){0,5} and (?:i|we|he|she|they) "
        r"(?:said|agreed|accepted|refused|replied)\b", suffix))


def _narrative_time(before: list[str], verb: str, after: list[str], replacement: str) -> bool:
    """Require local evidence. A preceding anecdote alone cannot move a present habit into the past."""
    parts = " ".join(before).rsplit("sentencebreak", 2)
    prefix = parts[-1].strip()
    rest = " ".join(after).split("sentencebreak", 2)
    suffix = rest[0].strip()
    sentence = f"{prefix} {suffix}"
    if re.search(r"\b(?:now|today|always|usually|normally|often|every|weekly|daily|still|will|tomorrow|currently|these days)\b", sentence):
        return False
    if not re.search(r"\b(?:sometimes|whenever|regularly|generally|each|never|might|could have)\b", sentence):
        if _linked_event(prefix, verb, replacement):
            return True
    if re.search(r"\b(?:i|you|we|they|he|she|it) last$", prefix):
        return True
    if re.match(r"(?:the (?:first|last) time|on the day) ", prefix) and _past_markers(prefix.split()):
        return True
    previous = parts[-2] if len(parts) > 1 else ""
    past_before = _past_markers(previous.split())
    if past_before and _dated_action(prefix, verb, suffix, replacement):
        return True
    # "One of them" needs a singular finite verb. A just completed
    # group event can date a follow-up action, never a continuing state.
    if (past_before and re.fullmatch(r"(?:one of (?:them|us)|he|she)(?: even| also)?", prefix)
            and not verb.endswith("s") and verb not in GRAMMAR_WORDS
            and re.search(r"\bso (?:that )?(?:i|we|you|they|he|she) could\b", suffix)):
        return True
    if re.search(r"\b(?:that|the next|the following) (?:morning|afternoon|evening|night|day)\b", sentence):
        return bool(_past_markers(prefix.split()) or past_before)
    if prefix.startswith("when ") and re.search(r"\b(?:i|we|he|she|they) (?:was|were)\b", suffix):
        return True
    # A single adjacent past action isn't enough. Look for a sequence
    # bracketed by two past actions, or a coordinated action in this clause.
    if re.search(r"\b(?:he|she|it)$", prefix) and (verb.endswith("s") or verb == "is"):
        return False  # "He lives in Leeds" is valid background in a past story.
    if prefix in {"i", "we", "they", "you"} and verb in _CONTINUING:
        # A continuing state needs its own time cue. A past event in a
        # different clause (e.g. "and moved here last May") cannot supply it.
        return False
    following = rest[1].strip() if len(rest) > 1 else ""
    if (SIMPLE_PAST.get(verb) == replacement and verb not in _CONTINUING
            and not re.search(r"\b(?:if|but|next|each|regularly|sometimes|generally|never|again|whenever)\b", suffix)):
        # A weekday alone can also mean next week. Require both preceding
        # past narration and a past-perfect explanation immediately after.
        if (past_before and re.fullmatch(
                r"on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday) (?:i|we|they)", prefix)
                and re.match(r"(?:(?:a|an|the|my|our) )?\w+ had (?:\w+ed|been|found|lost|left|seen|sent|taken)\b",
                             following)):
            return True
        # A completed trip with an explicit purpose and its duration.
        actor = {"we": "us", "i": "me", "they": "them"}.get(prefix)
        if (past_before and actor and verb in {"go", "walk", "drive", "ride", "cycle"}
                and re.match(r"to (?:the|an?) (?:[a-z]+ ){1,3}to [a-z]+\b", suffix)
                and re.match(rf"it (?:only )?took {actor} .{{1,35}}\b(?:minutes?|hours?) to\b", following)):
            return True
        # A singular giver + bare verb is ungrammatical. A one-off gift
        # and the recipient's account of first using it disambiguate the
        # tense. Do not use a birthday, by itself, to date a recurring gift.
        if (verb in {"give", "buy", "bring", "send"} and re.fullmatch(rf"my {_PERSON}", prefix)
                and re.fullmatch(r"me (?:a|an) [a-z ]{1,50} for my (?:birthday|graduation|wedding)", suffix)
                and re.search(r"\bthe first time i (?:tried|used|wore|opened|read) (?:it|them)\b",
                              " ".join(after)[:700])):
            return True
    # An action on a previously introduced object can be dated by its own
    # past-tense explanation, bracketed by completed events on both sides.
    # No tense inference from an anecdote alone, or from a change of verb.
    if (prefix in {"i", "we"} and past_before and _past_markers(following.split())
            and (past_form(verb) == replacement
                 or (re.fullmatch(r"[a-z]*[aeiou][bdgmnprt]", verb) and replacement == verb + verb[-1] + "ed"))
            and not re.search(r"\b(?:if|but|whenever|usually|sometimes|regularly|generally|each|always)\b", suffix)
            and re.match(r"(?:them|it) (?:[a-z]+ ){0,6}because (?:i|we|they|he|she|it|one|both|the [a-z]+) "
                         r"(?:had|was|were|did)\b", suffix)):
        return True
    if past_before and _past_markers(following.split()) and (
        prefix.startswith("then ") or prefix in {"he", "she", "it"}
        or (prefix in {"i", "we"} and suffix.startswith("to ") and re.match(r"there (?:was|were) ", previous.strip()))
        or re.match(r"(?:by )?(?:that|the following|the next) (?:day|week|month|year|morning|night)\b", following)
    ):
        return True
    if (past_before or re.match(r"at (?:my|our) (?:\w+ )?school ", prefix)) and (action := re.search(r"\band (\w+)", suffix)):
        if _past_markers([action[1]]):
            return True
        if (re.search(r"\bat \w+ (?:in the (?:morning|afternoon|evening)|o clock)\b", suffix[:action.start()])
                and _past_markers(suffix[action.end():].split()[:4])):
            return True
    if not has_past_context(previous) or not _past_markers(suffix.split()):
        return False
    if prefix in {"he", "she", "it"}:
        return True
    return bool(re.search(r"\b(?:early|late|then|first|before|after|until)\b.{0,40}\b(?:because|when)\b", suffix))


_BARE_VERB = re.compile(
    r"\b(?:can|cannot|could|might|may|must|shall|should|will|would|(?:do|does|did) not)"
    r"(?: (?:not|also|just|even|only|still|really|rather|never)){0,3} ([a-z]+)\b"
)
_BAD_AGREEMENT = re.compile(
    r"\b(?:(?:we|they|you|i) (?:has|is|does)|(?:we|they|you) (?:was|am)|"
    r"(?:he|she|it) (?:are|am)|i are)\b"
)
_BAD_COMPLETIONS = re.compile(
    r"\b(?:(?:once|twice|(?:two|three|four|five|six|seven|eight|nine|ten|\d+) times) "
    r"(?:the (?:day|week|month|year)|(?:a )?(?:day|week|month|year)s)"
    r"|depends? of|depended of|(?:let(?:s|ting)?|made|makes?|making) (?:him|me|us|them|you) to [a-z]+"
    r"|(?:asks?|asked|asking|wants?|wanted|wanting|told|tell|expected|expecting) "
    r"(?:him|me|us|them|you) to (?:help|work|read|pay|do|study|visit|go|play|watch|cook)ing"
    r"|one of (?:my|your|the|his|our|her|their) [a-z]+s (?:are|were|have)"
    r"|(?:he|she|i|they|we|you) (?:do|does|did) (?:went|came|made|bought|likes|plays|goes)"
    r"|(?:he|she) (?:s|has|had) never (?:plays|playing|uses|using|watches|watching|"
    r"works|working|cooks|cooking|visits|visiting|tries|trying|travels|travelling|traveling))\b"
)


def _malformed_predicates(text: str) -> Counter:
    """Catch newly introduced errors that disappear when comparing word roots."""
    problems = Counter(_BAD_AGREEMENT.findall(text))
    problems.update(_BAD_COMPLETIONS.findall(text))
    for verb in _BARE_VERB.findall(text):
        # Homographs can be base verbs: "We might found a club", "I can saw wood".
        if verb in {"saw", "found", "sing", "ring", "bring", "swing", "sting", "spring"}:
            continue
        if (verb in _PAST_FORMS or verb in {"is", "are", "am", "has", "been", "to"}
                or verb.endswith("ing") or (verb.endswith("ed") and not verb.endswith("eed"))
                or (verb.endswith("s") and not verb.endswith(("ss", "us", "is", "as")))):
            problems[verb] += 1
    return problems


_DISTINCT_COMPLEMENTS = re.compile(
    r"\b(stop(?:s|ped|ping)?|remember(?:s|ed|ing)?|forget(?:s|ting)?|forgot(?:ten)?|"
    r"tr(?:y|ies|ied|ying)|regret(?:s|ted|ting)?|would (?:like|love|prefer|hate)) "
    r"(to [a-z]+|[a-z]+ing)\b"
)


def _different_complement(before: str, after: str) -> bool:
    # "Stopped to call" and "stopped calling" have the same content
    # roots but describe different actions. A malformed bare verb such
    # as "stop play" has no licensed complement to protect.
    # "I'm used to cycling" describes familiarity, not a past habit.
    # The reverse can change an object's purpose ("is used to open")
    # into familiarity. Only an evidenced repair is aligned before this check.
    accustomed = r"\b(?:am|is|are|was|were|been|be|being|get|gets|getting|got|become|became|s|re) (?:not )?used to [a-z]+ing\b"
    if len(re.findall(accustomed, before)) != len(re.findall(accustomed, after)):
        return True

    def forms(text):
        return [action.startswith("to ") for _, action in _DISTINCT_COMPLEMENTS.findall(text)]
    left, right = forms(before), forms(after)
    if len(right) <= len(left):
        return bool(left and right and left != right)
    # A missing complement after a different verb can be repaired while
    # "I stopped running" still means exactly the same thing.
    remaining = iter(_DISTINCT_COMPLEMENTS.findall(after))
    return any(not any(other == verb and action.startswith("to ") == new.startswith("to ")
                       for other, new in remaining)
               for verb, action in _DISTINCT_COMPLEMENTS.findall(before))


_CLAUSE_VERB = re.compile(
    rf"\b(i|we|they|you|he|she|it|(?:my|our|your|their|his|her) {_PERSON}) "
    r"(?:(?:usually|often|always|sometimes|never|only|also|really|still) )*([a-z]+)\b", re.I,
)
# Only known present-tense stems can supply an otherwise ambiguous -ses
# ending. Past forms such as "chose" and "rose" also end in -se.
_SE_VERBS = {word for word in SIMPLE_PAST if word.endswith("se")} | {
    "cause", "close", "decrease", "increase", "promise", "propose", "raise", "refuse",
}


def _breaks_agreement(original: str, updated: str) -> bool:
    # A root comparison cannot tell which way agreement was changed.
    # Apply this to both the full rewrite and individual corrections.
    for (subject, old), (speaker, new) in zip(_CLAUSE_VERB.findall(original), _CLAUSE_VERB.findall(updated)):
        if subject != speaker or old == new:
            continue
        base, inflected = (old, new) if subject in {"i", "we", "they", "you"} else (new, old)
        if (inflected == base + "s" or inflected == base + "es"
                or (base.endswith("y") and inflected == base[:-1] + "ies")):
            return True
    return False


_DOUBLE_CONNECTOR = re.compile(r"\b(because|although|unless|if|while|but|so),?\s+\1\b", re.I)


def repeats_connector(answer: str, rewrite: str) -> bool:
    """Detect a broken join before normalizing the two cause clauses."""
    return bool(_DOUBLE_CONNECTOR.search(rewrite) and
                _DOUBLE_CONNECTOR.findall(rewrite.lower()) != _DOUBLE_CONNECTOR.findall(answer.lower()))


def introduces_usage_error(answer: str, rewrite: str) -> bool:
    """Grammatical vetoes also apply to non-literal, stylistic paraphrases."""
    original, updated = (normalize_spoken_text_for_similarity(t) for t in (answer, rewrite))
    # Replacing a nested reason can produce "because, because ...".
    # Ignore a restart already present in the learner's transcript.
    if repeats_connector(answer, rewrite):
        return True
    # Don't let a shared root or a discarded preposition license the
    # exact reverse of a repair supported by the surrounding words.
    if any(_usage_matches(rewrite, answer)):
        return True
    # In "looking at a book makes ...", makes is a verb. Limit this
    # protection to a singular object with a clear end boundary.
    for match in re.finditer(r"\b(?:have|has|had|with) an? (?:[a-z]+ ){0,2}[a-z]{3,}s"
                             r"(?=$|[.!?,;]| (?:who|in|at|with|from|called|named)\b)", rewrite, re.I):
        singular = re.compile(rf"\b{re.escape(match[0][:-1])}\b", re.I)
        if singular.search(answer) and not singular.search(rewrite):
            return True
    # Another part of a long answer may still need work. Only block a
    # newly introduced violation, e.g. "might opens" -> "might opening".
    if _breaks_agreement(original, updated) or _malformed_predicates(updated) - _malformed_predicates(original):
        return True
    return _different_complement(original, updated)


def changes_predicate(answer: str, rewrite: str) -> bool:
    if changes_definite_number(answer, rewrite) or introduces_usage_error(answer, rewrite):
        return True
    original, updated = (normalize_spoken_text_for_similarity(t) for t in (answer, rewrite))
    if _protected_details(answer, original) != _protected_details(rewrite, updated):
        return True
    # "I'm visiting" needn't mean "I visit". Don't turn an ongoing
    # action into a habit when both versions are well-formed.
    for text, other in ((original, updated), (updated, original)):
        for match in re.finditer(r"\b(i am|we are|they are|you are) (?:not )?([a-z]{3,})ing\b", text):
            stem = match[2]
            for verb in {stem, stem + "e", stem[:-1] if stem[-1] == stem[-2] else stem}:
                if text[:match.start()] + match[1].split()[0] + " " + verb + text[match.end():] == other:
                    return True
    if _generalises_subject(original, updated) or _generalises_subject(updated, original):
        return True
    # "In my desk" and "on my desk" can both be grammatical. A model
    # cannot tell where a learner put something. Keep spatial relationships.
    locations = [Counter(_LOCATION.findall(text)) for text in (original, updated)]
    for (prep, place) in locations[0] - locations[1]:
        if place.split()[-1] in {"same", "time", "moment", "schedule", "weekend", "morning", "evening", "night"}:
            continue
        if any(place == noun and prep != other for other, noun in locations[1] - locations[0]):
            return True
    # "For my sister" and "with my sister" assign different roles. A
    # preposition may still disappear in a paraphrase like "I call my sister".
    people = [[name.lower() for name in _PARTICIPANT.findall(t)] for t in (answer, rewrite)]
    if all(people) and len(people[0]) == len(people[1]) and people[0] != people[1]:
        return True
    routes = [_TRAVEL.findall(t) for t in (original, updated)]
    if all(routes) and routes[0] != routes[1]:
        return True
    roles = [[(subject, verb in {"have", "has", "had"}) for subject, verb in _PREDICATE.findall(t)]
             for t in (original, updated)]
    if all(roles) and roles[0] != roles[1]:
        return True
    if _perfect_forms(original) != _perfect_forms(updated):
        return True
    # Keep sentence boundaries just for time cues. Different punctuation
    # alone never prevents a natural rewrite.
    def tokens(text):
        return normalize_spoken_text_for_similarity(re.sub(r"[.!?]+\s+", " sentencebreak ", text)).split()

    before, after = tokens(answer), tokens(rewrite)
    if not (_past_markers(before) or _past_markers(after)):
        return False
    for op, i, j, k, m in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if op == "equal" or len(_past_markers(before[i:j])) == len(_past_markers(after[k:m])):
            continue
        if (j == i + 1 and m == k + 1 and before[:i] == after[:k] and before[j:] == after[m:]
                and _single_verb_repair(before, i, after[k])):
            continue
        if _past_markers(before[i:j]):
            return True
        if j == i + 1 and m == k + 1 and _narrative_time(before[:i], before[i], before[j:], after[k]):
            continue
        # Allow past-tense repairs only with evidence near this verb. A past
        # event after "but" cannot relocate an earlier present-day claim.
        prefix = re.split(r"\b(?:but|although|now|today)\b", " ".join(before[:i]))[-1]
        suffix = re.split(r"\b(?:but|although|now|today|and)\b", " ".join(before[j:]))[0]
        # A school anecdote can establish time for an uninflected third-person
        # verb in the next sentence, but not for a new first-person claim.
        if re.search(r"\b(?:i|we|you|they|she|he|it)(?: (?:still|currently|now))?$", prefix.strip()):
            prefix = prefix.rsplit("sentencebreak", 1)[-1]
        suffix = suffix.split("sentencebreak", 1)[0]
        # "I think the film I saw last spring ..." dates the viewing,
        # not the speaker's opinion. Keep cues in the changed verb's clause.
        for clause in re.finditer(r"(?<!when )\b(?=(?:i|we|you|they|he|she|it|"
                                  r"(?:my|our|your|their|his|her|the) [a-z]+)\s+([a-z]+)\b)", suffix):
            if _past_markers([clause[1]]):
                suffix = suffix[:clause.start()]
                break
        # A named month must belong to this clause. "Last May I moved.
        # I still live here" provides no reason to change "live" to "lived".
        month_prefix = re.split(r"\b(?:and|sentencebreak)\b", prefix)[-1]
        if _PAST_CUE.search(prefix + " " + suffix) or _LAST_MONTH.search(month_prefix) or _LAST_MONTH.search(suffix):
            continue
        if re.search(r"\b(?:went|was|were|did)\b.*\band (?:sometimes )?(?:we|i|they)$", prefix.strip()):
            continue
        return True
    return False


_DURATION = r"(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|sixty|half an) (?:second|minute|hour|day|week|month|year)s?"
_COMMUTE_TIME = (rf"(?:about |around |roughly )?{_DURATION} to (?:get|go|travel|commute) "
                 r"(?:to (?:work|school|college|university)|here|there|home)\b")
_TIMED_NEED = re.compile(rf"\b(it (?:only |usually |normally |just )?)needs? ({_COMMUTE_TIME}|{_DURATION}\b)", re.I)
_RETURN_TRIP = re.compile(r"(?: by \w+| on foot)?,? (?:and|but) i (?:(?:sometimes|usually|often|always) )?"
                          r"(?:walk|cycle|drive|run|ride) home\b", re.I)
_PAST_ABILITY = re.compile(
    r"\b((?:in the past|back then|at the time|when i was (?:young|little|a child)),?\s+"
    r"(?:i|you|we|he|she|they|it) )(?:can't|cannot|can not)\b", re.I
)


REPEATED_ACTION = re.compile(
    r"\b(get up|wake up|go to bed|start work|finish work) (?:in|on) the same schedule "
    r"(?=every (?:day|morning|evening|night)\b)", re.I
)

# Align only one direction, retaining the inflection and the object. In
# particular "borrow a book from him" and "lend a book to him" must differ.
_COLLOCATIONS = (
    (re.compile(r"\b(make|makes|made|making) ((?:(?:my|our|her|his|their|your) )?homework)"
                r"(?=$|[,.!?;]| (?:on|at|in|before|after|when|while|until|and|or|because|every)\b)", re.I),
     {"make": "do", "makes": "does", "made": "did", "making": "doing"}),
    (re.compile(r"\b(do|does|did|doing) ((?:a|another) (?:suggestion|decision|mistake|"
                r"reservation(?=$|[,.!?;]| (?:at|for|with|online|by|on|before|after|when|if|and|but)\b))|"
                r"(?:an|a (?:(?:very|really) )?(?:big|great|real|serious)) effort(?= to\b)|"
                r"(?:fewer|more|many|several|too many|a few|no) (?:mistakes|errors))\b", re.I),
     {"do": "make", "does": "makes", "did": "made", "doing": "making"}),
    (re.compile(r"\b(make|makes|made|making) ((?:a |another )?photos? of)\b", re.I),
     {"make": "take", "makes": "takes", "made": "took", "making": "taking"}),
    (re.compile(r"\b(borrow|borrows|borrowed|borrowing) "
                r"((?:(?:him|her|them|you) (?:my|our)|(?:me|us) your) [a-z]+)\b", re.I),
     {"borrow": "lend", "borrows": "lends", "borrowed": "lent", "borrowing": "lending"}),
    (re.compile(r"\b(rise|rises|rose|rising) ((?:my|our|the|their|its) (?:rent|prices?|fees?|taxes?|wages?))\b", re.I),
     {"rise": "raise", "rises": "raises", "rose": "raised", "rising": "raising"}),
)
_COUNTED_NOUN = re.compile(
    r"\b((?:[2-9]|\d{2,}|two|three|four|five|six|seven|eight|nine|ten|both|several|many|few) )"
    rf"({'|'.join(map(re.escape, _IRREGULAR_PLURAL))})"
    r"(?=$|[.,!?;:]| (?:in|at|on|with|for|who|which|are|were|have|\w+ing)\b)", re.I,
)
_TWO_PEOPLE = re.compile(
    rf"\b(both (?:my|our|your|their|his|her) )({_PERSON}|parent|cousin|uncle|aunt|classmate|colleague)"
    r"(?=$|[.!?;]| (?:because|are|were|have)\b)", re.I,
)
_COMPARATIVE = re.compile(
    r"(?<!more )(?<!less )\b(?:cheap|fast|slow|short|long|high|low|old|young|tall|small)\b"
    r"(?=(?: (?:at|on|in) (?:the |my |our )?[a-z]+)? than \w)", re.I,
)
_OTHER_SINGULAR = re.compile(
    r"\b(?:find|need|choose|suggest|try) other (?:way|option|reason|solution|route|example)\b", re.I
)
_OBJECT_INFINITIVE = re.compile(
    r"\b((?:expect|allow|ask|want)(?:s|ed|ing)?|(?:encourag|requir|invit|forc)(?:e|es|ed|ing)) "
    r"(everyone|someone|somebody|anyone|him|us|them|me|you|students|people|children|employees|workers) "
    r"(study|practise|practice|learn|work|try|take|help|pay|use|visit|speak|do|read|write|go|come|stay)\b", re.I
)
_ARRIVAL = re.compile(
    r"\b(arrive[ds]?|arriving) to ((?:the|a|our|my) (?:train |ferry |bus |railway )?"
    r"(?:station|terminal|hotel|airport|museum|office|theatre|theater|restaurant|bus stop))"
    r"(?=$|[,;.!?]| (?:at|on|by|in|for|after|before|with|and|but|where|when)\b)", re.I,
)


def align_arrival(answer: str, proposal: str) -> str:
    """Fix a repeated destination error only in an otherwise supplied rewrite.

    Do not touch infinitives ("arrived to help") or receptions ("arrived
    to a warm welcome"). A named building before a noun can be a modifier.
    """
    def replace(match):
        if len(re.findall(rf"(?<!\w){re.escape(match[0])}(?!\w)", answer, re.I)) != 1:
            return match[0]
        return match[1] + " at " + match[2]
    return _ARRIVAL.sub(replace, proposal)


def _usage_repairs(text: str) -> str:
    """Align usage errors only with their licensing subject, object or time cue."""
    text = _PAST_ABILITY.sub(r"\1could not", text.replace("’", "'"))
    text = REPEATED_ACTION.sub(r"\1 at the same time ", text)
    # Only a reason construction licenses this repair. An ordinary
    # "because" still carries the causal link and cannot disappear.
    text = re.sub(r"\b(reason (?:why )?[^.?!;\n]{1,120}?\bis) because\b", r"\1 that", text, flags=re.I)
    return re.sub(r"\breason why (?=[^.?!;\n]{1,120}?\bis that\b)", "reason ", text, flags=re.I)


_SUBJECT = {"me": "I", "us": "we", "him": "he", "her": "she", "them": "they", "you": "you"}
_POSSESSIVE = {"me": "mine", "us": "ours", "him": "his", "her": "hers", "them": "theirs", "you": "yours"}
_SUGGEST = re.compile(
    r"\b(suggest(?:s|ed|ing)?) (me|us|him|her|them|you) to "
    r"(?!(?:a|an|the|my|his|her|their|our|your|some|any|this|that|these|those)\b)([a-z]+)\b", re.I,
)
_ASSOCIATE = re.compile(
    r"\b((?:a|an|one) (?:old |close |good )?(?:friend|colleague|neighbou?r|classmate|relative|cousin) of) "
    r"(me|us|him|her|them|you)(?=$|[.,;!?]| (?:is|was|has|had|[a-z]+ed|took|gave|met|sent|told)\b)", re.I,
)
# Only compare the proposed change at a complete grammatical boundary.
# E.g. "since two years ago", "three times a day" and "the cost is
# familiar to me" must not be treated as errors.
_USAGE_PATTERNS = tuple((re.compile(pattern, re.I), new) for pattern, new in (
    # Compare only unambiguous silent h nouns. A broader spelling rule
    # would mislabel "a hotel" or regional pronunciations of "herb".
    (r"\ba (hour|heir|honou?r)\b", r"an \1"),
    (rf"\bsince ((?:(?:about|around|nearly|almost|over|roughly) )?{_DURATION})"
     r"(?=$|[.,;!?]| (?:and|but|now|already)\b)", r"for \1"),
    (r"\bwithout have to(?= [a-z])", "without having to"),
    (r"\bfewer (time|money|space|equipment|traffic|information|water|homework)"
     r"(?=$|[.,;!?]| (?:to|for|than|now|in|on|at|and|but)\b)", r"less \1"),
    (r"\b((?:a few|several|two|three|four|five) (?:[a-z]+ )?)"
     r"(advice|information|equipment|furniture)s\b", r"\1pieces of \2"),
    # Only the indefinite small quantity in a request can become a bit.
    # Never replace an exact number or a countable "few pieces".
    (r"\b(?<=for )a few (advice|information)s\b(?= (?:on|about|regarding)\b)", r"a bit of \1"),
    (r"\b(my|our|their|your|his|her|some|the) (homework|equipment|furniture|luggage|information|advice)s\b", r"\1 \2"),
    (r"\b(scared|afraid) from ((?:(?:deep|cold|open) )?water|heights|dogs|spiders|snakes|the dark)"
     r"(?=$|[,.!?;]| (?:and|or|but|when|because|so|as)\b)", r"\1 of \2"),
    (r"\bcosted (me|us|him|her|them|you)(?= (?:[$£€¥\d]|(?:a|an|nearly|about|more|less|almost|over)\b))", r"cost \1"),
    (r"\b(smells?|tastes?|sounds?|smelled|tasted|sounded) ((?:(?:very|really|so|quite|too) )?)"
     r"(nice|sweet|delicious|awful|wonderful|great)ly(?=$|[.,;!?]| (?:and|but)\b)", r"\1 \2\3"),
    # Avoid changing the manner of looking ("she looked sweetly").
    (r"\b(looks?|looked) ((?:(?:very|really|so|quite|too) )?)"
     r"(special|delicious|wonderful)ly(?=$|[.,;!?])", r"\1 \2\3"),
    (r"\b((?:(?:i|they|we|he|she|you|people|customers|students|visitors|readers|viewers) "
     r"(?:am|is|are|was|were|felt|feel)|either (?:delighted|happy|pleased|satisfied) or) (?:really |very |so |quite )?)"
     r"disappointing(?= with (?:the|my|our|their|his|her|your)\b)", r"\1disappointed"),
))
_RECIPROCAL_CONTACT = re.compile(
    r"\b((?:we|they|you) (?:(?:still|often|usually|sometimes|always) )?)contact with each other\b", re.I,
)
_DATED_PERFECT = re.compile(
    r"\b(?:has|have) ([a-z]{3,}ed)"
    r"(?=(?: (?!and\b|or\b|but\b|since\b|by\b|before\b|after\b|from\b|that\b|when\b|who\b|"
    r"which\b|until\b|as\b|for\b|because\b|i\b|we\b|she\b|he\b|you\b|they\b|it\b|[a-z]+ed\b)[a-z]+){0,9} "
    rf"(?:{_PAST_CUE.pattern}|{_LAST_MONTH.pattern})(?=$|[,.;!?]))", re.I,
)


# In an embedded question, move the past tense from "did" to the same
# verb. Do not consume a direct quote, a question or another subject.
_REPORTED_PAST = re.compile(
    r"\b((?:find out|found out|asked|wondered|wanted to know|knew|remembered) "
    r"(?:where|when|why|how(?: often| far| long| (?:much|many) [a-z]+)?)) did "
    r"(i|we|they|he|she|it|you|(?:the |my |our )?[a-z]{3,}s) ([a-z]+)\b(?![^.!?;]*\?)", re.I,
)
_HABIT_SUBJECT = re.compile(
    r"(?:^|(?<=[.!?] ))((?:my|our|her|his|your|their) "
    rf"{_PERSON} "
    r"(?:still|usually|often|sometimes|always|never) )([a-z]+)\b", re.I,
)


def _usage_candidates(original: str):
    yield from morphology_candidates(original)
    for match in _REPORTED_PAST.finditer(original):
        past = SIMPLE_PAST.get(match[3].lower())
        if past:
            yield match, f"{match[1]} {match[2]} {past}"
    # A model may shorten the actual subject to a pronoun in its quote.
    # Only promote the displayed change for a concrete singular subject
    # and the same lexical verb, never for a changed speaker or tense.
    for match in _HABIT_SUBJECT.finditer(original):
        verb = match[2]
        clause = re.split(r"[.!?;]", original[match.end():], maxsplit=1)[0]
        if (verb in SIMPLE_PAST and verb not in {"do", "go", "have", "read", "cost"}
                and not has_past_context(clause)):
            yield match, match[1] + _plural(verb)
    for match in _RECIPROCAL_CONTACT.finditer(original):
        for noun in ("touch", "contact"):
            yield match, f"{match[1]}keep in {noun} with each other"
    # A specific, finished time in the same clause licenses a simple past.
    # Never remove a modal's "have", or let "since last year" count as a date.
    for match in _DATED_PERFECT.finditer(original):
        if not re.search(r"\b(?:should|would|could|might|must|may|will|can|to|not|never)(?: [a-z]+){0,2} $",
                         original[:match.start()], re.I):
            yield match, match[1]
    for pattern, replacement in _USAGE_PATTERNS:
        for match in pattern.finditer(original):
            yield match, match.expand(replacement)
    for match in _ASSOCIATE.finditer(original):
        yield match, f"{match[1]} {_POSSESSIVE[match[2].lower()]}"
    for match in _SUGGEST.finditer(original):
        if match[3].islower():
            subject = _SUBJECT[match[2].lower()]
            yield match, f"{match[1]} that {subject} {match[3]}"
            yield match, f"{match[1]} {subject} {match[3]}"
    for match in _ARRIVAL.finditer(original):
        yield match, f"{match[1]} at {match[2]}"
    # The infinitive can be present in the model's full rewrite even when
    # the list of fixes omits it. "Let them go" and "make me go" stay intact.
    for match in _OBJECT_INFINITIVE.finditer(original):
        # "I expect you work ..." can mean "I suppose you work ...".
        if match[1].casefold().startswith("expect") and match[2].casefold() in {
            "you", "people", "students", "children", "workers", "employees"
        }:
            continue
        yield match, f"{match[1]} {match[2]} to {match[3]}"
    for pattern, verbs in _COLLOCATIONS:
        for match in pattern.finditer(original):
            yield match, verbs[match[1].lower()] + " " + match[2]
    for match in _COUNTED_NOUN.finditer(original):
        yield match, match[1] + _IRREGULAR_PLURAL[match[2].lower()]
    # "Both my sister and my brother" already has two heads. Never
    # generalise this agreement rule to an ordinary possessive.
    for match in _TWO_PEOPLE.finditer(original):
        if not re.match(r"[^.!?;]*\band\b", original[match.end():], re.I):
            yield match, match[0] + "s"
    for match in _COMPARATIVE.finditer(original):
        if re.search(r"\brather\b[^.!?;]*$", original[:match.start()], re.I):
            continue
        yield match, match[0] + "er"
    for match in _OTHER_SINGULAR.finditer(original):
        yield match, re.sub(r"\bother\b", "another", match[0], flags=re.I)


def retain_usage_degree(answer: str, proposal: str) -> str:
    """Recover only a confirmed verb repair when the proposal also lost emphasis."""
    degree = re.compile(r"\b(?:very|really) ", re.I)
    if degree.search(answer) and not degree.search(proposal):
        for pattern, verbs in _COLLOCATIONS:
            for match in pattern.finditer(answer):
                if not degree.search(match[2]):
                    continue
                verb = verbs[match[1].lower()]
                fixed = answer[:match.start()] + verb + " " + match[2] + answer[match.end():]
                if degree.sub("", fixed, count=1) == proposal:
                    return fixed
    return proposal


def _usage_matches(original: str, updated: str):
    """Count the replacement in both texts. A phrase elsewhere isn't evidence."""
    for match, phrase in _usage_candidates(original):
        target = re.compile(rf"\b{re.escape(phrase)}\b", re.I)
        source = re.compile(rf"\b{re.escape(match[0])}\b", re.I)
        # The target may be inside the error itself ("more easier").
        # Count only standalone occurrences outside the source phrase.
        if (len(source.findall(updated)) < len(source.findall(original))
                and len(target.findall(source.sub("", updated))) > len(target.findall(source.sub("", original)))):
            yield match, phrase


def confirmed_usage_pairs(answer: str, natural: str) -> tuple[tuple[str, str], ...]:
    """Recover clear usage fixes omitted from the model's list of errors."""
    pairs = [(m[0], phrase) for m, phrase in _usage_matches(answer, natural)]
    for match, phrase in _complement_matches(answer, natural):
        pairs.append((match[0].rstrip(), phrase.rstrip()))
    return accepted_pairs(answer, tuple(pairs))


def misquoted_usage_pairs(
    answer: str, proposal: str | None, reported: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    """Salvage a local repair when the model quoted one extra boundary word.

    Match the exact edit independently in the original and in the proposed
    replacement. This is for annotations only, never to authorise a rewrite.
    """
    if not proposal or not reported:
        return ()

    def contains(text, phrase):
        return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.I) is not None

    missing = [(old, new) for old, new in reported if not contains(answer, old) and contains(proposal, new)]
    if not missing:
        return ()
    recovered = []
    for old, new in confirmed_usage_pairs(answer, proposal):
        for quote, replacement in missing:
            for fragment in (quote.partition(" ")[2], quote.rpartition(" ")[0]):
                if not fragment or not contains(answer, fragment):
                    continue
                fixed, count = re.subn(rf"(?<!\w){re.escape(old)}(?!\w)", lambda _: new, fragment, flags=re.I)
                if count == 1 and fixed.casefold() == replacement.casefold():
                    recovered.append((old, new))
    return tuple(dict.fromkeys(recovered))


_CONTACT_OBJECT = r"(?=(?:the )?(?:(?:real|outside) world|reality)\b)"
_MALFORMED_CONTACT = re.compile(
    r"\b(?:(makes? (?:me|us|you|them|him|her) )lost in|losting (?:in|from|with)) " + _CONTACT_OBJECT,
    re.I,
)
_CONTACT_REPAIR = re.compile(r"\b(?:get|feel) lost in " + _CONTACT_OBJECT, re.I)
_FAMILIAR = re.compile(
    r"\b((?:(?:i|you|we|they|he|she|few|everyone|people) (?:am|are|is|was|were)|"
    r"(?:readers|students|users|visitors|employees|staff|people) to be) familiar) to "
    r"(?=(?:the |these |those )?(?:[a-z]+ )?(?:settings|rules|software|process|system|tools|equipment|technology|costs?)\b)",
    re.I,
)
_COMPLEMENTS = (
    (_FAMILIAR, r"\1 with "),
    # Keep the entire complement. "By my own desk" is a location.
    (re.compile(r"\b(?:on )?by (my|your|his|her|our|their) own(?=$|[.,!;?])", re.I), r"on \1 own"),
    (re.compile(r"\b(pleased|satisfied|delighted) of (it|them|that|this)(?=$|[.,!;?])", re.I), r"\1 with \2"),
    # Require evidence of discovery. "Introduce people with tickets"
    # can already be correct when "with tickets" identifies the people.
    (re.compile(r"\b(introduce[ds]?|introducing) (children|students|readers|pupils) with "
                r"(books|stories|ideas|authors|subjects) (?=(?:that |which )?they (?:might|would|could) "
                r"(?:not|never)\b)", re.I), r"\1 \2 to \3 "),
)


def _complement_matches(answer: str, candidate: str):
    # "The tune is familiar to me" is grammatical and has the opposite roles.
    for pattern, substitution in _COMPLEMENTS:
        for match in pattern.finditer(answer):
            replacement = match.expand(substitution)
            target = r"\b" + re.escape(replacement.rstrip()) + r"\b"
            if (match[0].lower() not in candidate.lower()
                    and len(re.findall(target, candidate, re.I)) > len(re.findall(target, answer, re.I))):
                yield match, replacement


def _contact_repairs(answer: str, candidate: str) -> tuple[str, str]:
    for match, replacement in sorted(_complement_matches(answer, candidate), key=lambda pair: -pair[0].start()):
        answer = answer[:match.start()] + replacement + answer[match.end():]
    # Compare only malformed abstract uses. Getting lost in a place is literal.
    if _MALFORMED_CONTACT.search(answer) and not _MALFORMED_CONTACT.search(candidate):
        return (_MALFORMED_CONTACT.sub(r"\1lose touch with ", answer),
                _CONTACT_REPAIR.sub("lose touch with ", candidate))
    return answer, candidate


def contextual_repairs(answer: str, candidate: str) -> tuple[str, str]:
    """Normalise only evidenced one-way repairs for comparison, never for display."""
    original, updated = map(_usage_repairs, _contact_repairs(answer, candidate))

    # Generic suffix stripping reads promises as promis + es. Resolve
    # agreement against the actual base word and the same finite subject
    # instead of admitting arbitrary pairs of similar-looking nouns.
    def agreement(match: re.Match) -> str:
        plural = match[1].lower() in {"i", "we", "they", "you"}
        verb = match[2]
        base = verb.removesuffix("s") if plural else verb
        if base.lower() not in _SE_VERBS or (plural and base == verb):
            return match[0]
        proposed = match[0][:-len(verb)] + (base if plural else base + "s")
        if re.search(rf"\b{re.escape(proposed)}\b", updated, re.I) and not re.search(
                rf"\b{re.escape(match[0])}\b", updated, re.I):
            return proposed
        return match[0]

    original = _CLAUSE_VERB.sub(agreement, original)
    matches = sorted(_usage_matches(original, updated), key=lambda pair: pair[0].start(), reverse=True)
    limit = len(original)
    for match, phrase in matches:
        if match.end() > limit:
            continue
        original = original[:match.start()] + phrase + original[match.end():]
        limit = match.start()

    def align_duration(match: re.Match[str]) -> str:
        opening, duration = match.groups()
        # Only a first-person return trip licenses an implicit "me" on the way out.
        personal = " to " in duration and _RETURN_TRIP.match(original, match.end())
        for verb in (("takes me", "takes") if personal else ("takes",)):
            phrase = f"{opening}{verb} {duration}"
            if re.search(rf"\b{re.escape(phrase)}\b", updated, re.I):
                return phrase
        return match.group()

    return _TIMED_NEED.sub(align_duration, original), updated


# Preserve a final silent e across regular inflections. Indiscriminately
# stripping it would conflate unrelated words, e.g. "plan" and "plane".
_SILENT_E = {form: verb for verb in (
    "live like give make take write move arrive leave believe love use save change decide"
    " practise practice dance drive ride improve prepare share choose complete create receive"
    " manage provide notice realise realize hope invite phone organise organize care lose close replace"
).split() for form in (verb + "d", verb[:-1] + "ing")}


def content_roots(tokens: list[str]) -> tuple[str, ...]:
    roots = []
    for word in tokens:
        if word in GRAMMAR_WORDS:
            continue
        # Keep inflections of the same content word together when checking meaning.
        if word in VERB_ROOTS:
            root = VERB_ROOTS[word]
        elif word.endswith("us"):
            root = word
        elif word in {"uses", "chooses", "loses", "closes", "causes", "houses", "raises", "increases", "decreases"}:
            root = word[:-1]
        elif word.endswith("ies"):
            root = word[:-3] + "y"
        elif re.search(r"(?:s|x|z|ch|sh)es$", word):
            root = word[:-2]
        else:
            root = re.sub(r"s$", "", word)
        base = _SILENT_E.get(root)
        if not root.endswith("eed"):
            root = re.sub(r"(?:ing|ed)$", "", root)
        if re.search(r"([^aeiou])\1$", root):
            root = root[:-1]
        root = base or root
        roots.append({"enjoy": "like", "unwind": "relax", "guidance": "guide"}.get(root, root))
    return tuple(roots)


def correction_text_anchors(correction: str | None) -> tuple[str, str] | None:
    if not correction:
        return None
    patterns = (
        (r'(?:Say|Use)\s+["“]([^"”]+)["”]\s+(?:instead of|rather than)\s+["“]([^"”]+)["”]\.?', True),
        (r'Change\s+["“]([^"”]+)["”]\s+to\s+["“]([^"”]+)["”]\.?', False),
    )
    for pattern, replacement_first in patterns:
        match = re.fullmatch(pattern, correction.strip(), re.I)
        if match:
            first, second = match.groups()
            return (second, first) if replacement_first else (first, second)
    return None


def part2_sentence_anchors(correction: str, answer: str) -> tuple[str, str] | None:
    """Accept a quoted sentence pair only when its original occurs in the transcript."""
    patterns = (
        r'Replace\s+["“]([^"”]+)["”]\s+with\s+["“]([^"”]+)["”]\.?',
        r'["“]([^"”]+)["”]\s*(?:→|->)\s*["“]([^"”]+)["”]\.?',
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, correction.strip(), re.I)
        if match and re.search(rf"(?<!\w){re.escape(match.group(1))}(?!\w)", answer, re.I):
            return match.group(1), match.group(2)
    return None


def spoken_correction_anchors(correction: str | None, answer: str, phase: str) -> tuple[str, str] | None:
    """Use the same anchor for the Top Fix, the repair baseline and inline marks."""
    pair = correction_text_anchors(correction)
    if pair or not correction or phase == "part1":
        return pair
    # Split only after a closing quote, never inside the quoted correction.
    head = re.split(r'(?<=["”])\s+because\s+', correction, maxsplit=1, flags=re.I)[0]
    if head != correction:
        pair = correction_text_anchors(head)
        if pair and re.search(rf"(?<!\w){re.escape(pair[0])}(?!\w)", answer, re.I):
            return pair
    return part2_sentence_anchors(head, answer) if phase == "part2_long" else None


def ungrounded_pair_reason(answer: str, candidate: str) -> str | None:
    """Extra checks for required corrections only. A style edit may still be natural."""
    # These details can disappear during English tokenisation or root
    # comparison. Check them before a proposed fix enters the baseline.
    def details(text: str):
        return (re.findall(r"[^\W\d_a-zA-Z]+", text),
                re.findall(r"\b\d+\s*[ap]\.?m\b", text.casefold()),
                re.findall(r"\b(?:and|or|but|so|by|with|also)\b", text.casefold()))

    if details(answer) != details(candidate):
        left, right = _contact_repairs(answer, candidate)
        if details(left) != details(right):
            return "qualifiers"
    original, updated = (normalize_spoken_text_for_similarity(t) for t in (answer, candidate))
    # The optional linker and regional variants do not merit a red mark.
    def optional(text: str) -> str:
        text = re.sub(r"\breason why\b", "reason", text)
        text = re.sub(r"\b(half|all|both) of (?=(?:the|my|our|your|their|his|her|these|those) )", r"\1 ", text)
        text = re.sub(r"\b(think|feel|believe|know|say|hope) that ", r"\1 ", text)
        return re.sub(r"\bat the weekend\b", "on the weekend", text)

    if optional(original) == optional(updated):
        return "optional_wording"
    # "I think that shop is open" can refer to a specific shop.
    # A determiner is already present. Don't turn it into a linker.
    if re.sub(r"\bthat the (?=[a-z]+ (?:is|was|has|can|will)\b)", "that ", updated) == original:
        return "optional_wording"
    # Both complements are valid here. Modal preferences such as
    # "would like to" are distinct and checked in changes_predicate.
    for text, other in ((original, updated), (updated, original)):
        for match in re.finditer(r"\b(?:i|we|they|you) (?:prefer|like|love|hate|start|begin) to ([a-z]+)\b", text):
            verb = match[1]
            for stem in {verb, verb.removesuffix("e"), verb + verb[-1]}:
                if text[:match.start(1)-3] + stem + "ing" + text[match.end():] == other:
                    return "optional_wording"
    return None


def supported_pair(answer: str, before: str, after: str) -> bool:
    if (not before.strip() or not after.strip() or wording_only(before, after)
            or re.search(r'["“”\r\n<>]', before + after)):
        return False
    matches = list(re.finditer(rf"(?<!\w){re.escape(before)}(?!\w)", answer, re.I))
    if len(matches) != 1:
        return False
    match = matches[0]
    candidate = answer[:match.start()] + after + answer[match.end():]
    if wording_only(answer, candidate) or ungrounded_pair_reason(answer, candidate):
        return False
    left, right = contextual_repairs(answer, candidate)
    if changes_facts(left, right):
        return False
    # Preserve the existing support for anchored third-person verb repairs
    # in a narrative ("my dad teach me" -> "my dad taught me").
    if changes_predicate(left, right):
        if not _uninflected_past_repair(before, after):
            return False
        clause = (re.split(r"[.!?]", answer[:match.start()])[-1] + before
                  + re.split(r"[.!?]", answer[match.end():])[0]).lower()
        if (re.search(r"\b(?:now|today|currently|tomorrow|these days)\b", clause)
                or (re.search(r"\b(?:every|often|daily|usually|always|weekly)\b", clause)
                    and not has_past_context(answer[:match.end()]))):
            return False
    return content_roots(normalize_spoken_text_for_similarity(left).split()) == content_roots(
        normalize_spoken_text_for_similarity(right).split()
    )


def accepted_pairs(answer: str, pairs: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    """Do not arbitrarily choose one of two incompatible fixes for the same quote."""
    by_quote = {}
    for before, after in pairs:
        if supported_pair(answer, before, after):
            key = before.casefold()
            by_quote.setdefault(key, {})[normalize_spoken_text_for_similarity(after)] = (before, after)
    return tuple(next(iter(choices.values())) for choices in by_quote.values() if len(choices) == 1)


def _uninflected_past_repair(before: str, after: str) -> bool:
    old, new = (normalize_spoken_text_for_similarity(t).split() for t in (before, after))
    if len(old) != len(new):
        return False
    changed = [i for i in range(len(old)) if old[i] != new[i]]
    if len(changed) != 1 or not changed[0]:
        return False
    i = changed[0]
    return (old[i-1] in {"he", "she", "it", "dad", "mum", "mother", "father", "teacher"}
            and old[i] not in GRAMMAR_WORDS and not old[i].endswith("s")
            and bool(_past_markers([new[i]])) and content_roots([old[i]]) == content_roots([new[i]]))


def validate_spoken_fixes(
    answer: str, correction: str | None, errors: tuple[tuple[str, str], ...], phase: str,
) -> tuple[str | None, tuple[tuple[str, str], ...]]:
    """Only anchor real errors, independent of the optional full paraphrase."""
    checked = accepted_pairs(answer, errors)
    if correction:
        anchors = spoken_correction_anchors(correction, answer, phase)
        if anchors and not supported_pair(answer, *anchors):
            correction = None
        elif not anchors and re.search(r'["“”]|→|->', correction):
            correction = None
    return correction, checked


def local_paraphrase(original: str, natural: str) -> bool:
    """Allow small edits in long speech without accepting a deleted claim."""
    left, right = comparable_words(original), comparable_words(natural)
    # These relations disappear from content_roots. In a fallback with
    # no semantic evidence, preserve their order and number exactly.
    def connectors(words):
        # "and" and "but" can both join two asserted clauses.
        return ["and" if w == "but" else w for w in words if w in {"and", "or", "but", "so", "with"}]

    if connectors(left) != connectors(right):
        return False
    diff = SequenceMatcher(None, left, right, autojunk=False)
    if diff.ratio() < 0.60:
        return False
    for op, i, j, k, m in diff.get_opcodes():
        if op == "equal":
            continue
        before, after = content_roots(left[i:j]), content_roots(right[k:m])
        if before == after:
            continue
        if (before, after) in {(("talk",), ("speak",)), (("speak",), ("talk",)),
                               (("clean",), ("tidy",)), (("tidy",), ("clean",))}:
            continue
        # Anaphora: "the shop is busy" -> "it gets busy". The named
        # subject must actually have appeared earlier in the answer.
        if (after == ("get",) and len(before) == 1 and before[0] in content_roots(left[:i])
                and right[k:m] == ["it", "gets"] and left[j-1] == "is"):
            continue
        if (left[i:j] == ["this", "job"] and left[i-1:i] == ["started"]
                and not after and "work" in left[:i]):
            continue
        return False
    return True
