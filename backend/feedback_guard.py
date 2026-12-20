"""Shared, local checks for model-suggested edits to a spoken answer."""

from __future__ import annotations

from difflib import SequenceMatcher
import re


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


def changes_facts(before: str, after: str) -> bool:
    """Compare ordered facts, including repeated amounts and negative contractions."""
    def details(text: str):
        words = normalize_spoken_text_for_similarity(text).replace("cannot", "can not").split()
        return (re.findall(r"\d+(?:[.:]\d+)*", text),
                ["really" if word == "very" else word for word in words
                 if word in FACT_QUALIFIERS or word in {"very", "really"}])
    return details(before) != details(after)


def _comparable_words(text: str) -> list[str]:
    text = normalize_spoken_text_for_similarity(text)
    text = re.sub(r"\bon my own\b", "by myself", text)
    text = re.sub(r"\bat weekends\b", "on weekends", text)
    # With a relative clause the preposition can be omitted for concision.
    text = re.sub(r"\bon (?=every (?:single )?(?:day|morning|evening|night) (?:that|when)\b)", "", text)
    variants = {"enjoy": "like", "enjoys": "likes", "enjoyed": "liked", "enjoying": "liking"}
    return [variants.get(word, word) for word in text.split()]


def wording_only(before: str, after: str) -> bool:
    """A stylistic alternative alone isn't evidence of an error in speech."""
    return _comparable_words(before) == _comparable_words(after)


VERB_ROOTS = {
    "taught": "teach", "goes": "go", "went": "go", "came": "come", "took": "take",
    "taken": "take", "gave": "give", "given": "give", "bought": "buy", "made": "make",
    "saw": "see", "seen": "see", "wrote": "write", "written": "write", "ate": "eat",
    "eaten": "eat", "spoke": "speak", "spoken": "speak", "felt": "feel", "met": "meet",
    "lent": "lend", "sent": "send", "spent": "spend", "built": "build", "kept": "keep",
    "brought": "bring", "caught": "catch", "thought": "think", "found": "find", "lost": "lose",
    "chose": "choose", "chosen": "choose", "broke": "break", "broken": "break", "knew": "know",
    "known": "know", "got": "get", "gotten": "get", "left": "leave", "heard": "hear",
    "said": "say", "told": "tell", "held": "hold", "paid": "pay", "sold": "sell",
    "grew": "grow", "grown": "grow", "began": "begin", "begun": "begin", "won": "win",
    "ran": "run", "swam": "swim", "swum": "swim", "sang": "sing", "sung": "sing",
    "drove": "drive", "driven": "drive", "rode": "ride", "ridden": "ride", "gone": "go",
    "wore": "wear", "worn": "wear", "sat": "sit", "stood": "stand", "slept": "sleep",
    "fell": "fall", "fallen": "fall", "forgot": "forget", "forgotten": "forget", "rang": "ring",
}


# Check finite verbs before reducing them to roots. "I lived" and "I live"
# have the same root, but only one claims the speaker still lives there.
_PAST_CUE = re.compile(
    r"\b(?:yesterday|ago|last (?:night|week|month|year|weekend|summer|winter|monday|tuesday|"
    r"wednesday|thursday|friday|saturday|sunday)|when (?:i|he|she|we|they) (?:was|were))\b"
)
_LAST_MONTH = re.compile(
    r"(?<!since )\blast (?:january|february|march|april|may|june|july|august|"
    r"september|october|november|december)\b"
)
_PAST_FORMS = {"was", "were", "had", "did"} | (set(VERB_ROOTS) - {"goes"})
_PREDICATE = re.compile(
    r"\b(i|you|we|he|she|they) (am|are|is|was|were|have|has|had) (?:not )?(?:a|an|the|my|our|their)\b"
)
_TRAVEL = re.compile(
    r"\b(?:go|went|walk|walked|cycle|cycled|bike|biked|ride|rode|drive|drove|travel|commute|"
    r"(?:take|takes|took) (?:it|me|us|you|him|her|them)) "
    r"(to|from|at|in|around|through|towards)\b"
)
_PARTICIPANT = re.compile(
    r"\b(?i:to|with|for|from) (?:[A-Z][a-z]+|(?i:my|our|your|their|his|her) [a-z]+)\b"
)


def _past_markers(words: list[str]) -> list[str]:
    return [word for word in words if word in _PAST_FORMS
            or (len(word) > 3 and word.endswith("ed") and not word.endswith("eed"))]


def _perfect_forms(text: str) -> list[str]:
    # "I've lived here" describes a different time span from "I lived here".
    verbs = re.findall(r"\b(?:have|has|had) (?:(?:not|never|already|always|just) )?(\w+)", text)
    return [verb for verb in verbs if verb == "been" or _past_markers([verb])]


def _protected_details(raw: str, text: str) -> tuple:
    """Preserve distinctions that disappear when function words and suffixes are removed."""
    return (
        re.findall(r"[$£€¥%]", raw),
        len(re.findall(r"\b(?:have|has|had) to\b", text)),
        len(re.findall(r"\b(?:am|is|are|was|were|be|being|get|gets|got) used to\b", text)),
        re.findall(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)days\b", text),
        # Preserve "my friends" vs "my friend" but allow "two friend" -> "two friends".
        re.findall(r"\b(?:my|our|your|their|his|her) ([a-z]{2,}s)\b", text),
    )


_SPECIFIC_SUBJECT = re.compile(
    r"\b(?:the|this|that) "
    r"((?:(?!(?:the|this|that|and|or|but|because|is|was|are|were)\b)[a-z]+ ){0,4}?)"
    r"([a-z]+) (is|was)\b"
)


def _generalises_subject(before: str, after: str) -> bool:
    """A particular place or item cannot stand for its entire category."""
    for match in _SPECIFIC_SUBJECT.finditer(before):
        if after.count(match[0]) >= before.count(match[0]):
            continue
        modifiers, noun, verb = match.groups()
        # A numbered group may need both a plural noun and verb for agreement.
        if re.search(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|both|many|few|several)\b", modifiers):
            continue
        if re.search(r"[^aeiou]y$", noun):
            plural = noun[:-1] + "ies"
        else:
            plural = noun + ("es" if noun.endswith(("s", "x", "z", "ch", "sh")) else "s")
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


def _single_verb_repair(words: list[str], index: int, replacement: str) -> bool:
    """Use the immediate clause as tense evidence for a single verb change."""
    verb = words[index]
    prefix = " ".join(words[:index]).rsplit("sentencebreak", 1)[-1].strip()
    # Retain the auxiliary and its polarity. "Saw" and "found" can be base
    # verbs ("I could saw wood", "I might found a company").
    if re.search(r"\b(?:i|we|you|they|he|she|it) "
                 r"(?:(?:can|cannot|could|might|may|must|will|would|should)(?: not)?|used to)$", prefix):
        return verb not in {"saw", "found"} and VERB_ROOTS.get(verb) == replacement

    # Require a completed action in this same sentence, never a time cue
    # several claims away. Reject explicit present-day or habitual readings.
    suffix = " ".join(words[index + 1:]).split("sentencebreak", 1)[0]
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


def changes_predicate(answer: str, rewrite: str) -> bool:
    original, updated = (normalize_spoken_text_for_similarity(t) for t in (answer, rewrite))
    if _protected_details(answer, original) != _protected_details(rewrite, updated):
        return True
    if _generalises_subject(original, updated) or _generalises_subject(updated, original):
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
        # A verb after "did" takes its base form. The auxiliary still carries the past.
        if before[max(0, i-2):i] == after[max(0, k-2):k] and "did" in before[max(0, i-2):i]:
            continue
        if _past_markers(before[i:j]):
            return True
        # Allow past-tense repairs only with evidence near this verb. A past
        # event after "but" cannot relocate an earlier present-day claim.
        prefix = re.split(r"\b(?:but|although|now|today)\b", " ".join(before[:i]))[-1]
        suffix = re.split(r"\b(?:but|although|now|today|and)\b", " ".join(before[j:]))[0]
        # A school anecdote can establish time for an uninflected third-person
        # verb in the next sentence, but not for a new first-person claim.
        if re.search(r"\b(?:i|we|you|they|she|he|it)$", prefix.strip()):
            prefix = prefix.rsplit("sentencebreak", 1)[-1]
        suffix = suffix.split("sentencebreak", 1)[0]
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
                 r"to (?:work|school|college|university)\b")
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


def _usage_repairs(text: str) -> str:
    """Align usage errors only with their licensing subject, object or time cue."""
    text = _PAST_ABILITY.sub(r"\1could not", text.replace("’", "'"))
    text = REPEATED_ACTION.sub(r"\1 at the same time ", text)
    # Only a reason construction licenses this repair. An ordinary
    # "because" still carries the causal link and cannot disappear.
    text = re.sub(r"\b(reason (?:why )?[^.?!;\n]{1,120}?\bis) because\b", r"\1 that", text, flags=re.I)
    return re.sub(r"\breason why (?=[^.?!;\n]{1,120}?\bis that\b)", "reason ", text, flags=re.I)


def contextual_repairs(answer: str, candidate: str) -> tuple[str, str]:
    """Compare a proposed duration fix in one direction, preserving explicit travellers."""
    original, updated = map(_usage_repairs, (answer, candidate))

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
    " manage provide notice realise realize hope invite phone organise organize care"
).split() for form in (verb + "d", verb[:-1] + "ing")}


def content_roots(tokens: list[str]) -> tuple[str, ...]:
    roots = []
    for word in tokens:
        if word in GRAMMAR_WORDS:
            continue
        # Keep inflections of the same content word together when checking meaning.
        if word in VERB_ROOTS:
            root = VERB_ROOTS[word]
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


def supported_pair(answer: str, before: str, after: str) -> bool:
    if not before.strip() or not after.strip() or wording_only(before, after):
        return False
    matches = list(re.finditer(rf"(?<!\w){re.escape(before)}(?!\w)", answer, re.I))
    if len(matches) != 1:
        return False
    match = matches[0]
    candidate = answer[:match.start()] + after + answer[match.end():]
    if wording_only(answer, candidate):
        return False
    left, right = contextual_repairs(answer, candidate)
    if changes_facts(left, right):
        return False
    # Preserve the existing support for anchored third-person verb repairs
    # in a narrative ("my dad teach me" -> "my dad taught me").
    if changes_predicate(left, right) and not _uninflected_past_repair(before, after):
        return False
    return content_roots(normalize_spoken_text_for_similarity(left).split()) == content_roots(
        normalize_spoken_text_for_similarity(right).split()
    )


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
    checked = tuple((old, new) for old, new in errors if supported_pair(answer, old, new))
    if correction:
        change = correction.partition(" because ")[0]
        anchors = correction_text_anchors(correction) or correction_text_anchors(change)
        if not anchors and phase == "part2_long":
            anchors = part2_sentence_anchors(correction, answer)
        if anchors and not supported_pair(answer, *anchors):
            correction = None
        elif not anchors and re.search(r'["“”]|→|->', correction):
            correction = None
    return correction, checked


def narrative_repairs(answer: str, pairs: tuple[tuple[str, str], ...]) -> str:
    """Use already validated agreement repairs as context for a past narrative."""
    for before, after in pairs:
        if _uninflected_past_repair(before, after):
            answer = re.sub(rf"(?<!\w){re.escape(before)}(?!\w)", lambda _: after, answer, count=1, flags=re.I)
    return answer


def local_paraphrase(original: str, natural: str) -> bool:
    """Allow small edits in long speech without accepting a deleted claim."""
    left, right = _comparable_words(original), _comparable_words(natural)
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
