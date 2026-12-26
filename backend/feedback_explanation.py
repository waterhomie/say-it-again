"""Explain a verified Top Fix without inferring any new corrections."""

import re

from .feedback_morphology import SIMPLE_PAST, morphology_candidates, regular_plural as _plural


_WORD = re.compile(r"[a-z]+(?:['’][a-z]+)?|[0-9]+", re.I)
_QUOTED = re.compile(r"""(?<!\w)["“‘']([a-z][a-z'’ -]+)[.,]?["”’']""", re.I)
_RULE_BREAK = re.compile(r""";\s+|(?:,|(?<=,["”’']))\s+(?:and|while)\s+""", re.I)
_COUNT = {"two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
          "several", "many", "few", "both"}
_BASE = {"didn't", "doesn't", "don't", "should", "could", "would", "might", "must", "can", "will",
         "may", "wouldn't", "couldn't", "shouldn't", "can't", "won't"}
# A spelling ending in -ing alone is weak evidence (e.g. "Something in the
# room"). Keep the action and its short complement in the same clause.
_ACTIVITY = re.compile(
    r"(looking|reading|watching|walking|working|studying|listening|speaking|learning|going|playing|"
    r"eating|sitting|running|travelling|traveling|riding|driving|taking|living|waiting|cooking|"
    r"shopping|swimming|cycling|talking|writing) (?:(?:up|down|out|back) )?"
    r"(?:at|on|in|to|from|with|for|by|a|an|the|my|our|your)(?: [a-z]+){1,3}", re.I
)
_NOUN_GROUP = re.compile(
    r"(?:the|that|this|a) (kind|type|sort|cost|price|amount|number) of "
    r"(?!(?:[a-z]+ )*(?:and|or|who|which|that|when|if)\b)[a-z]+(?: [a-z]+){0,3}", re.I,
)
_DETERMINER = r"(?:the|a|an|this|that|my|our|your|his|her|their)"
# Match the entire subject. An arbitrary span before "and I" could be a
# separate clause, as in "My sister works and I cook".
_SHARED_SUBJECT = re.compile(
    rf"(?:you|he|she|(?-i:[A-Z][a-z]+)|{_DETERMINER} (?:(?:older|younger|little|best|close) )?[a-z]+) and i",
    re.I,
)
_SIMPLE_THIRD_PERSON = re.compile(rf"(?:he|she|it|{_DETERMINER} (?:[a-z]+ )?[a-z]+)", re.I)
_NAMED_DAY = re.compile(
    r"in\s+(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s+(morning|afternoon|evening)(s?)\b", re.I
)


def _third_person(verb: str) -> str:
    if verb in {"do", "go"}:
        return verb + "es"
    return "has" if verb == "have" else _plural(verb)


def _agreement_reason(subject: str, word: str, fixed: str, rule: str) -> str | None:
    # Require an actual claim about the ending. "My book is singular" alone
    # does not assert that every singular subject takes -s.
    too_broad = (
        re.search(r"\b(?:s|es)\b", rule)
        and re.search(r"\b(?:singular subjects|(?<!is )(?:a|every|any|each) singular subject|"
                      r"(?:if|when) the subject is singular)\b", rule)
        and not re.search(r"\b(?:third person|3 rd person|except|other than|apart from|unless|not|"
                          r"never|do(?:es)?n['’]t)\b", rule)
    )
    # Only strip clear context markers. Splitting at every comma could
    # lose the first person in a list such as "Sam, Alex and I".
    subject = re.sub(r"^(?:yes,|no,|well,|for example,|if|when|because|but|so) ", "", subject, flags=re.I)
    subject = re.sub(r" (?:usually|always|often|sometimes|never|also|both)$", "", subject, flags=re.I)
    if _SHARED_SUBJECT.fullmatch(subject) and word == _third_person(fixed):
        only_i = (re.search(r"\b(?:i|first person singular)\b", rule) and subject.casefold() not in rule
                  and not re.search(r"\b(?:compound|plural|both)\b", rule))
        if not rule or only_i or too_broad:
            return (f"“{subject}” is a plural subject, like “we”. "
                    f"Use the base form in the simple present, as in “we {fixed}”.")
    if not too_broad:
        return None
    if fixed == _third_person(word):
        # A relative clause can separate the head from the verb. Keep the
        # provider's head only when the answer also supports that reading.
        head = re.split(r" (?:that|who|which) ", subject, maxsplit=1, flags=re.I)[0]
        if _SIMPLE_THIRD_PERSON.fullmatch(head) and (
                head == subject or (rule.startswith(f"{head.casefold()} is singular ")
                                    and not re.search(r"\b(?:and|or)\b", subject, re.I))):
            return (f"“{head}” is third-person singular, so use “{fixed}” in the simple present. "
                    f"Compare “I {word}” and “you {word}”.")
        if "verb" in rule.split() and fixed in rule.split():
            return (f"In the simple present, “{fixed}” is the third-person singular form of “{word}”. "
                    f"Compare “I {word}” and “you {word}”.")
    if word == _third_person(fixed) and subject.casefold() in {"i", "you"}:
        return (f"In the simple present, say “I {fixed}” and “you {fixed}”. "
                f"Use “{word}” for the third-person singular, as in “she {word}”.")
    return None


def _second_point(why: str, focus: str, forms: tuple[str, str]) -> bool:
    """Look for a separate instruction about words outside this correction."""
    clauses = re.split(r"\b(?:and|while|also|plus)\b|[.;]\s+", why)[1:]
    for clause in clauses:
        if not re.search(r"\b(?:needs?|takes?|requires?|change|use|should|singular|plural|tense|followed by)\b", clause):
            continue
        quotes = [q for q in _QUOTED.findall(clause) if q not in {"ing", "es"}]
        # A contrast such as “they leave” still illustrates leave/leaves.
        if any(token in forms for q in quotes for token in _WORD.findall(q) if len(token) >= 4):
            continue
        if quotes and not any(re.search(rf"\b{re.escape(q)}\b", focus) for q in quotes):
            return True
    return False


def _cites_other_fix(why: str, before: str, after: str, errors: tuple[tuple[str, str], ...],
                     *, separate_rule: bool = False) -> bool:
    """Don't attach another pair's quoted verb or noun to the chosen correction."""
    def anchors(phrase: str) -> set[str]:
        # Permit dictionary forms in an explanation, e.g. "invite someone"
        # for "invited me". Short grammar words alone give no evidence.
        words = _WORD.findall(phrase.casefold())
        return {re.sub(r"(?:ing|ed|es|s)$", "", w).removesuffix("e") for w in words
                if len(w) >= 4 and w not in {"someone", "something", "that", "with", "from", "this", "your"}}

    quotes = _QUOTED.findall(why)
    cited = anchors(" ".join(quotes))
    focus = anchors(before + " " + after)
    if cited & focus:
        return False
    for old, new in errors:
        if re.search(rf"\b{re.escape(before)}\b", old, re.I) and re.search(rf"\b{re.escape(after)}\b", new, re.I):
            continue
        if cited & anchors(old + " " + new):
            return True
        # Short cues and phrases made up of short words (“on her own”)
        # only count in a separate rule and must match the other pair.
        if separate_rule and any(
                (len(q) <= 3 or " " in q) and not re.search(rf"\b{re.escape(q)}\b", before + " " + after, re.I)
                and any(re.search(rf"\b{re.escape(q)}\b", side, re.I) for side in (old, new)) for q in quotes):
            return True
    return False


def _focused_reason(before: str, after: str, why: str, errors: tuple[tuple[str, str], ...]) -> str | None:
    """Check separate rules before handling insertions, deletions or short anchors."""
    first, *rest = _RULE_BREAK.split(why, maxsplit=1)
    if rest:
        first_other = _cites_other_fix(first, before, after, errors, separate_rule=True)
        last_other = _cites_other_fix(rest[0], before, after, errors, separate_rule=True)
        if first_other != last_other:
            rule = rest[0] if first_other else first
            if re.search(r"\b(?:past|tense|subject|verb|noun|adjective|plural|singular|order|takes?|use|needs?|"
                         r"comparison|uncountable)\b", rule, re.I):
                rule = re.sub(r""",(["”’'])$""", r"\1", rule)
                rule = rule[0].upper() + rule[1:]
                return rule if re.search(r"""[.!?]["”’']?$""", rule) else rule + "."
    return None if _cites_other_fix(why, before, after, errors) else why


def repair_reason(answer: str, before: str, after: str, why: str | None, *,
                  errors: tuple[tuple[str, str], ...] = ()) -> str | None:
    """Keep the provider's explanation unless the local evidence supports a more precise rule."""
    if why and errors:
        why = _focused_reason(before, after, why, errors)
    contact = re.search(r"\bkeep in (touch|contact) with each other\b", after, re.I)
    if contact and re.search(r"\bcontact with each other\b", before, re.I):
        return (f"Use “keep in {contact[1].lower()} with” for regular communication. "
                "If you use “contact” as a verb, put the person directly after it.")
    original = list(_WORD.finditer(before))
    old = [m[0].casefold().replace("’", "'") for m in original]
    new = _WORD.findall(after.casefold().replace("’", "'"))
    if len(new) == len(old) + 1 and old and len(old) <= 6:
        if (not why and len(old) == 3 and old[0] in {"tell", "tells", "told"}
                and old[1] in {"me", "you", "him", "her", "us", "them"}
                and (old[2] in SIMPLE_PAST or old[2] in {"add", "wait"})
                and new == old[:2] + ["to", old[2]]):
            return ("To report an instruction, use “to” and the base form of the verb "
                    f"after the person, as in “{' '.join(new)}”.")
        for i, verb in enumerate(old[:-1]):
            if (verb in {"listen", "listens", "listened", "listening"}
                    and new == old[:i + 1] + ["to"] + old[i + 1:]):
                example = " ".join(new[i:])
                return f"Use “to” after “{verb}” to introduce the person or thing you hear, as in “{example}”."
    if (len(new) == len(old) + 1 and "how" in old and old.index("how") + 1 < len(old)
            and new == old[:old.index("how") + 1] + ["to"] + old[old.index("how") + 1:]
            and not why):
        return "To explain a method, use “how to” followed by the base form of the verb."
    if len(old) != len(new):
        return why
    changes = [i for i in range(len(old)) if old[i] != new[i]]
    matches = list(re.finditer(rf"(?<!\w){re.escape(before)}(?!\w)", answer, re.I))
    if len(changes) != 1 or len(matches) != 1:
        return why

    i = changes[0]
    word, fixed = old[i], new[i]
    start = matches[0].start() + original[i].start()
    if (word, fixed) == ("costed", "cost") and any(
            match.start() <= start < match.end()
            and replacement.casefold() == match[0].casefold().replace("costed", "cost")
            for match, replacement in morphology_candidates(answer)):
        return ("For a price, the past participle of “cost” is “cost”. "
                "“Costed” means someone worked out the cost, as in “We costed the project”.")
    prefix = re.split(r"[.!?\n]", answer[:start])[-1].strip()
    explanation = (why or "").casefold()
    rule = " ".join(_WORD.findall(explanation))
    # Distinguish infinitival "to" from prepositional "to" (e.g. "look
    # forward to seeing"). Narrow a bare rule only at a verified verb.
    question_word = re.search(r"\b(how|where|when|whether|what) to$", prefix.casefold())
    if (question_word and SIMPLE_PAST.get(fixed) == word and
            (not rule or re.fullmatch(r"after to (?:we )?use (?:the )?base (?:form(?: of the verb)?|verb)", rule))):
        construction = question_word[0]
        return f"Here “{construction}” takes the base form of the verb, so say “{construction} {fixed}”."
    if (word == fixed + "s" and fixed in {"advice", "information", "furniture", "equipment", "luggage", "homework"}
            and rule == f"{fixed} is uncountable" and len(new) <= 3 and i == len(new) - 1):
        return f"“{fixed.capitalize()}” is uncountable here, so say “{' '.join(new)}” without a plural -s."
    modal = re.search(r"\b((?:should|could|can|may|might|must|will|would) be)$", prefix.casefold())
    if (modal and re.match(rf"after {modal[1]} use (?:the base form of )?be\b", rule)
            and any(match.start() <= start < match.end()
                    and replacement.casefold() == match[0].casefold().removesuffix(word) + fixed
                    for match, replacement in morphology_candidates(answer))):
        return f"In the passive, “{modal[1]}” already includes “be”. Follow it with the past participle “{fixed}”."
    if (word, fixed) == ("in", "on"):
        time = _NAMED_DAY.match(answer, start)
        if time and (not why or re.fullmatch(
                r"(?:(?:we )?use )?on (?:with|for|before) (?:days? (?:and|or) )?(?:all )?parts? of (?:the |a )?day",
                rule)):
            day, part, plural = time.groups()
            part = part.lower()
            return (f"Say “on {day.capitalize()} {part}{plural.lower()}” because the day is named. "
                    f"For {part}s in general, say “in the {part}”.")
    if (re.search(r"\b(?:have|has|had|having) (it|them)$", prefix, re.I)
            and word in {"repair", "fix", "clean", "deliver", "paint", "install", "check", "replace"}
            and fixed == word.removesuffix("e") + "ed"):
        return ("Use “have + object + past participle” when someone else does the work. "
                f"The object receives the action, so say “{fixed}”.")
    preceding = re.search(r"\b([a-z]+(?:'[a-z]+)?|\d+)$", prefix.casefold().replace("’", "'"))
    if not preceding:
        return why
    clue = preceding[1]
    # “Use X Y after X” would produce X X Y. Match only the complete
    # instruction so “use Y after X, as in X Y” remains intact.
    if rule in {f"use {clue} {fixed} after {clue}", f"after {clue} use {clue} {fixed}"}:
        why, explanation, rule = None, "", ""
    mixed = _second_point(explanation, " ".join([clue, *old, *new]), (word, fixed))

    # A bare preposition rule can hide the roles of the two participants.
    if clue == "familiar" and (word, fixed) == ("to", "with") and (not why or mixed or re.fullmatch(
            r"(?:be )?familiar (?:always )?(?:takes|needs|requires|is followed by) (?:the preposition )?with", rule)):
        return ("“I’m familiar with the route” means I know it. "
                "In “The route is familiar to me”, the route is the thing I recognize.")
    if clue in {"depend", "depends", "depended"} and (word, fixed) == ("of", "on"):
        wrong_class = re.fullmatch(r"depend(?:s|ed)? on is (?:the |a )?(?:correct |right )?preposition", rule)
        # Retain specific collocations. Ground a dictionary-form hint in the actual verb used.
        generic = clue != "depend" and re.fullmatch(r"depend (?:takes|needs|requires) (?:the preposition )?on", rule)
        if not why or mixed or wrong_class or generic:
            return (f"In “{clue} on”, “{clue}” is the verb. "
                    "The preposition “on” introduces the factor that affects the result.")

    # A plural repair inside the subject isn't a singular verb ending.
    if not why and fixed == _plural(word) and re.search(r"\bone of (?:the|my|our|your|his|her|their)$", prefix, re.I):
        return f"“One of” picks one member of a group, so use the plural for the group, as in “one of {clue} {fixed}”."
    if (clue in _COUNT or re.fullmatch(r"[2-9]|[1-9]\d+", clue)) and fixed == _plural(word):
        quantity = "a few" if re.search(r"\ba\s+few$", prefix, re.I) else clue
        dropped_article = quantity == "a few" and "a few" not in rule and f"few {fixed}" in rule
        if why and not mixed and "plural" in explanation and not dropped_article:
            return why
        return f"“{quantity.capitalize()}” calls for a plural noun here, so say “{quantity} {fixed}”."

    # A short quote may start inside the subject. The noun ending the phrase
    # is not by itself the subject of the following finite verb.
    # In "the number of international students is ...", the following
    # finite verb shows that students belongs inside the subject.
    tail = answer[start + len(word):]
    if re.match(r"\s+(?:is|was|are|were|has|have|had|can|could|will|would|might|should)\b", tail, re.I):
        return why
    agreement = _agreement_reason(prefix, word, fixed, rule)
    if agreement:
        return agreement
    activity = _ACTIVITY.fullmatch(prefix)
    if (activity and fixed in {word + "s", word + "es"}
            and not re.search(r"\b(?:and|or|who|which|that|when|if)\b", prefix, re.I)
            and (not why or mixed or (clue in explanation and activity[1].casefold() not in explanation
                                      and "gerund" not in explanation))):
        return f"“{prefix}” is the subject. It describes one activity, so use “{fixed}”."
    group = _NOUN_GROUP.fullmatch(prefix)
    if (group and not prefix.lower().startswith("a number of ")
            and fixed in {word + "s", word + "es"} and group[1].casefold() not in explanation):
        return f"In “{prefix}”, the verb agrees with “{group[1]}”, so use “{fixed}” for the singular subject."

    if (clue in {"stop", "stops", "stopped", "stopping"}
            and not re.search(r"\b(?:bus|tram|train|a|the|next|last|main) stops?$", prefix, re.I)
            and fixed in {word + "ing", word.removesuffix("e") + "ing", word + word[-1] + "ing"}):
        meaning = re.search(r"\b(?:no longer|cease|quit|give up|(?:end|finish|stop) (?:an|the) activity)\b",
                            explanation)
        if mixed or not meaning or "always" in explanation:
            return (f"“Stop {fixed}” means “no longer {word}”. "
                    "Use “stop to do something” when you pause one activity to do another.")
        return why

    # A semicolon can also join the original clue to its explanation.
    # Split only if the second half introduces a different correction.
    if why and mixed and ";" in why:
        first, rest = why.split(";", 1)
        if (len(first.split()) >= 5 and re.search(r"\b(?:use|verb|tense|noun|after|question)\b", rest, re.I)
                and re.search(rf"\b(?:{re.escape(fixed)}|{re.escape(clue)})\b", first, re.I)):
            why = first.rstrip(" .") + "."
    if why and not mixed:
        return why
    if (re.search(r"\b(i|we|he|she|they|you) used to$", prefix, re.I)
            and word in {fixed + "ing", fixed.removesuffix("e") + "ing", fixed + fixed[-1] + "ing"}):
        return f"For a past habit, use the base verb after “used to” here, as in “used to {fixed}”."
    if clue == "responsible" and (word, fixed) == ("of", "for"):
        return "Use “responsible for” before a noun or an -ing form to describe a duty."
    if clue == "responsibility" and fixed == "for" and re.search(r"\btak(?:e|es|ing) responsibility$", prefix, re.I):
        return "Use “take responsibility for” to name the person or thing in your care."
    if i == 2 and old[0] in _COUNT and old[1].endswith(("able", "ful", "ive")) and fixed == _plural(word):
        return f"“{old[0].capitalize()}” refers to more than one, so use the plural “{fixed}” even after “{clue}”."
    if clue in _BASE:
        return f"After “{clue}”, use the base form of the verb, “{fixed}”."
    if clue in {"he", "she", "it"} and fixed == word + "s":
        return f"In the simple present, add -s to the verb after “{clue}”."
    if mixed:
        # If a complete first rule explains this very fix, keep just that
        # rule. Never cut a sentence merely because it has a conjunction.
        first = re.split(r";\s+|[.]\s+|,\s+(?:and|while)\s+", why, maxsplit=1)[0]
        if first != why and re.search(rf"\b{re.escape(fixed)}\b", first, re.I):
            return first.rstrip(". ") + "."
    return why
