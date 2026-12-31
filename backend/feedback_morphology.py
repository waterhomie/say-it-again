"""One-way grammatical equivalences for checking model-proposed corrections.

These are hypotheses for comparison, not text to show a learner. A bare
word is never enough to license a change of tense, voice or participant.
"""

import re


IRREGULAR_PLURAL = {
    "child": "children", "woman": "women", "man": "men", "person": "people", "tooth": "teeth", "foot": "feet",
    "scarf": "scarves", "knife": "knives", "shelf": "shelves", "leaf": "leaves", "loaf": "loaves",
    "calf": "calves",
}


def regular_plural(noun: str) -> str:
    if re.search(r"[^aeiou]y$", noun):
        return noun[:-1] + "ies"
    return noun + ("es" if noun.endswith(("s", "x", "z", "ch", "sh")) else "s")


# Keep the auxiliary and qualifiers. A participle after "have" isn't a
# second finite past verb. Avoid noun compounds like "has rose bushes".
_PERFECT = re.compile(
    r"\b((?:have|has|had)(?:n['’]t)? (?:(?:not|never|already|just|recently|ever) )?)"
    r"(saw|rose|went|broke|took|gave|wrote|ate|chose|knew|drove|wore|spoke|fell|forgot|began|grew)\b", re.I,
)
_PARTICIPLE = {
    "saw": "seen", "rose": "risen", "went": "gone", "broke": "broken", "took": "taken",
    "gave": "given", "wrote": "written", "ate": "eaten", "chose": "chosen", "knew": "known",
    "drove": "driven", "wore": "worn", "spoke": "spoken", "fell": "fallen", "forgot": "forgotten",
    "began": "begun", "grew": "grown",
}
# Avoid words that can be nouns in this position. "I might have work
# on Sunday" says nothing about whether the speaker worked last Sunday.
_MODAL_PERFECT = re.compile(
    r"\b((?:would|could|should|might|must|may)(?: not|n['’]t)? have (?:never |already |just )?)"
    r"(learn|arrive|decide|manage|remember|enjoy|receive|consider|attend)\b", re.I,
)
_EXPERIENCE = re.compile(
    r"\b((?:i|we|you|they|he|she)['’]d|(?:he|she)['’]s) never "
    r"(use|try|visit|play|watch|travel|work|live|cook)\b"
    r"(?= [^.!?;,\n]{0,100}\bbefore(?:[,.!?;]|$))", re.I,
)

# The reporting verb and lack of a quotation distinguish an embedded
# question from the speaker repeating "Where was ...?" verbatim.
_REPORT = (
    r"\b((?:(?:ask(?:ed|ing|s)?|wonder(?:ed|ing|s)?|wanted to know|told)"
    r"(?: (?!and\b|but\b|or\b)[a-z]+){0,6}|"
    r"remember(?:ed|s)?|recall(?:ed|s)?|forgot(?:ten)?|knows?|knew|sure) )"
)
_EMBEDDED = re.compile(
    _REPORT +
    r"((?:where|when|how|why|what|which)(?: [a-z]+)?) (was|were|is|are) "
    r"(it|they|i|we|you|he|she|(?:the|my|our|his|her|their|your) [a-z]+"
    r"(?: (?!and\b|or\b|but\b|before\b|after\b|because\b|is\b|was\b|were\b|are\b)[a-z]+)?)"
    r"(?=$|[.,;!]| (?:and|or|but|before|after|because)\b)", re.I,
)
_EMBEDDED_AUX = re.compile(
    _REPORT + r"(if|whether|where|when|why|how(?: soon| long| often| far)?) "
    r"(can|could|would|should|will|might|had|has|have) "
    r"(i|we|they|she|he|it|you|(?:(?:any|some|every)(?:one|body|thing)|nobody|nothing|no one)(?: else)?)"
    r"( (?:(?:not|already|just|never) )?([a-z]+))\b", re.I,
)
_POSSESSIVE = {"my": "mine", "our": "ours", "their": "theirs", "your": "yours"}
_PREDICATIVE = re.compile(r"\b(is|are|was|were) (my|our|their|your)(?=$|[.!;])", re.I)
_COMPARATIVE = (r"(?:(?:bright|dark|light|hard|fast|slow|cheap|small|high|low|quiet|strong|short|"
                r"long|deep|young|old|clean|warm|cold|tall|clear|loud|cool|smooth)er|"
                r"(?:eas|heav|happ|bus|nois|friendl|health)ier|nicer|larger|wider|"
                r"closer|bigger|simpler|safer|better|worse)")
_MISSING_MORE = re.compile(
    r"\b(far|even) (important|comfortable|convenient|expensive|interesting|difficult|useful|"
    r"effective|efficient|popular|enjoyable|reliable) than(?= \w)", re.I,
)
_DISCUSS = re.compile(
    r"\b(discuss(?:es|ed|ing)?) about (it|something|anything|the|my|our|your|their|his|her|this|these|"
    r"those|what(?:ever)?|how|why|whether)\b", re.I,
)
_PARTITIVE = re.compile(
    r"\b((?:one|two) of (?:my|our|your|his|her|their) )([a-z]{3,}) "
    r"(is|was|has|are|were|have|(?:told|gave|asked|sent|showed|helped|called) (?:me|us|him|them|you)|"
    r"[a-z]{3,}ed(?= (?:until|before|after|at|in|by|near|to|for)\b))\b", re.I,
)
# At a sentence boundary there's no predicate to confirm the noun.
# Limit this case to countable people. "Two of my friend groups" must
# keep its noun modifier, and "one of my family" is fine as it stands.
_PARTITIVE_END = re.compile(
    r"\b((?:one|two|three|four|five|six|seven|eight|nine|ten|[1-9]\d*) of (?:my|our|your|his|her|their) )"
    r"(friend|colleague|neighbou?r|classmate|relative|cousin|child|teacher|student|sibling)(?=$|[.,;!?])", re.I,
)
_COUPLE = re.compile(
    r"\b(a couple of )([a-z]{3,})(?=$|[.,;!?]| (?:at|in|on|from|for|who|with|are|were|have)\b)", re.I,
)
_MASS_NOUNS = {"water", "money", "rice", "work", "homework", "advice", "information", "furniture",
               "luggage", "traffic", "equipment"}
_MODAL_BE = r"\b((?:should|could|can|might|must|will|would|may)(?: not)? be )"
# No following object. Avoid noun readings such as "could be wear on the hinge".
_MODAL_PASSIVE = re.compile(
    _MODAL_BE + r"(teach|write|speak|build|sell|choose|send|keep|give|make)"
    r"(?=$|[.,!?;]| (?:at|in|on|during|before|after|when|if|unless)\b)", re.I,
)
_DEGREE = r"(?:a bit |quite |very |really |too |so )?"
_RULES = (
    # "Walk" can be a travel verb. Align it as a counted noun only when
    # the same preposition follows in the proposal. Never change the route.
    (r"\b((?:for|took|take) (?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|\d{2,}|several)"
     r"(?: (?:short|long|quick|slow))? (?:walk|ride|drive)) (in|on|at|from|to|for)\b", r"\1s \2"),
    # Count a duration without pluralising a modifier in "two night shifts".
    (r"\b(for (?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|\d{2,}) (?:morning|night))"
     r"(?=$|[.,!?;]| (?:in|at|on|before|after|while|until|during)\b)", r"\1s"),
    (r"\b(morning|night)s (shifts?|classes|flights?|sessions?)\b", r"\1 \2"),
    (r"\b(once|twice|(?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|\d{2,}) times) "
     r"(day|week|month|year)(?=$|[,.!?;]| (?:and|or|but|when|during|at|for|to|because)\b)", r"\1 a \2"),
    (_MODAL_BE + r"(allow|ask|expect)(?= to [a-z])", r"\1\2ed"),
    (_MODAL_BE + r"(encourage|invite|require|force|advise)(?= to [a-z])", r"\1\2d"),
    (_MODAL_BE + r"(save|reduce|improve|reuse|recycle)(?= (?:if|when|by|unless)\b)", r"\1\2d"),
    (r"\b((?:got|gets?|felt|feel|feels) " + _DEGREE + r")(confuse|tire|bore|excite|surprise)\b", r"\1\2d"),
    (r"\b((?:am|is|are|was|were) (?:pleasantly|genuinely|really|very) )(surprise|confuse|excite)"
     r"(?=$|[.,!?;]| (?:by|at|to|when|that|and|but)\b)", r"\1\2d"),
    (r"\b((?:i|he|she|we|you|they) (?:am|is|are|was|were|feel|felt) " + _DEGREE
     + r")satisfying(?= with\b)", r"\1satisfied"),
    # An inanimate stimulus can be boring. A person can be bored OR boring.
    (r"\b((?:film|movie|book|(?:first|second) half|episode|lesson|concert|lecture|game|show|story|match)"
     r" (?:was |is |seemed )?" + _DEGREE + r")bored\b", r"\1boring"),
    (r"\b((?:gets?|got|becomes?|became|is|was) (?:too|quite|very|so|really) )noise\b", r"\1noisy"),
    (r"\b((?:gets?|got|becomes?|became|is|was) (?:too|quite|very|so|really) )crowd\b", r"\1crowded"),
    (r"\btoo much (people|children|women|men|cars|books|things|questions|students|visitors)\b", r"too many \1"),
    (r"\btoo many (water|rice|sugar|flour|salt|filling|money|traffic|information|advice)"
     r"(?=$|[,.!?;]| (?:in|on|at|to|for|and|or|but)\b)", r"too much \1"),
    # A following infinitive distinguishes available space from countable
    # rooms or compounds such as "few room dividers".
    (r"\bfew (room|space|time|money)(?= to [a-z])", r"little \1"),
    # "Costed" is valid for calculating a budget ("we have costed more
    # projects"). Keep the price or comparison in the corroborating phrase.
    (r"\b((?:have|has|had)(?:n['’]t)?(?: not| only| just)?) costed "
     r"([$£€¥]\d+|(?:less|more)(?=$|[.,!?;]| (?:to|than (?:the|a|an|before|that|this|last))\b))", r"\1 cost \2"),
    (rf"\bmore ({_COMPARATIVE})"
     r"(?=$|[,.!?;]| (?:than|to|for|and|but|here|there|now|in|at|when|if|since|after|before)\b)", r"\1"),
    # "Then" can refer to a time. Require a second item to compare.
    (rf"\b((?:be|is|are|was|were|seems?|looks?|sounds?) (?:much |a lot |far )?"
     rf"(?:(?:more|less) [a-z]+|{_COMPARATIVE})) then"
     r"(?= (?:[a-z]+ing|the|a|an|my|our|their|your|his|her|it|i|we|they|you|he|she)\b)", r"\1 than"),
    # Do not infer "many" for "how much books cost" (a price).
    (r"\bhow much (children|people|(?!(?:news|glass|grass|gas|rice|couscous|happiness|business|"
     r"progress|access|stress|tennis|fitness|chess|savings)\b)[a-z]{3,}(?<!s)s)"
     r"(?= (?:to (?:get|buy|bring|use)|(?:i|we|they|you) (?:need|have|had|should|would|could)|"
     r"(?:do|did|should|can|will) (?:i|we|they|you))\b)", r"how many \1"),
    # A final s alone isn't plural evidence ("news", "chaos", "focus").
    (r"\b(there) was (plenty of (?:children|people|men|women|places|things|options|choices|opportunities|"
     r"reasons|questions|students|visitors|shops|restaurants|rooms|tables|seats|books|tickets|cars|buses))"
     r"(?=$|[.,!?;]| (?:here|there|to|in|on|at|for|with|who|where|and|but)\b)", r"\1 were \2"),
    # A fresh clause rules out "the rooms she suggested have a balcony".
    (r"(?:^|(?<=[.,;!?] )|(?<= and ))((?:(?:then|so|later) )?(?:i|he|she|we|they|you|"
     r"(?:one of )?(?:my|our|your|his|her|their|the|a) [a-z]+) suggest(?:s|ed)?) have"
     r"(?= (?:a|an|some|the|our)\b)", r"\1 having"),
    (r"\b(explain(?:s|ed|ing)?) (me|us|them|him|you) "
     r"((?:a|an|the|this|that) [a-z]+)(?=$|[.,;!]| (?:and|but|before|after|because)\b)", r"\1 \3 to \2"),
    # A silent final e drops before -ing. Limit this equivalence to
    # verbs requiring a gerund, not "remember to ..." vs "remember ...ing".
    (r"\b(enjoy(?:s|ed)?|avoid(?:s|ed)?|finished|keep|kept|mind) to ([a-z]{2,}[^aeiou])e\b",
     r"\1 \2ing"),
)
_PATTERNS = [(re.compile(pattern, re.I), replacement) for pattern, replacement in _RULES]


# Closed paradigms. Do not infer a verb from an arbitrary plural or -ing word.
_VERB_IRREGULAR = """
begin began begun, break broke broken, bring brought, build built, buy bought, catch caught,
choose chose chosen, come came come, do did done, draw drew drawn, drink drank drunk, drive drove driven,
eat ate eaten, fall fell fallen, feel felt, find found, fly flew flown, forget forgot forgotten,
get got, give gave given, go went gone, grow grew grown, hang hung, hear heard, hold held, keep kept, know knew known,
lead led, leave left, lend lent, lose lost, make made, meet met, pay paid, read read, ride rode ridden,
run ran run, say said, see saw seen, sell sold, send sent, set set, show showed shown, sing sang sung, sit sat, sleep slept,
speak spoke spoken, spend spent, stand stood, swim swam swum, take took taken, teach taught,
tell told, think thought, throw threw thrown, understand understood, wake woke woken, wear wore worn, win won, write wrote written
"""
_VERB_REGULAR = (
    "advise allow arrive ask attend borrow breathe call change check clean consider convert cook cycle decide divide encourage "
    "enjoy expect explain finish force help invite learn like listen live manage move open play practise "
    "practice receive remember require sign sort start stay study talk transform translate try turn use "
    "visit wait walk want watch work"
).split()


def _regular_past(base: str) -> str:
    if re.search(r"[^aeiou]y$", base):
        return base[:-1] + "ied"
    return base + ("d" if base.endswith("e") else "ed")


def _gerund(base: str) -> str:
    stem = base[:-1] if base.endswith("e") and base != "see" else base
    if base in {"begin", "forget", "get", "put", "run", "set", "sit", "swim", "win"}:
        stem += base[-1]
    return stem + "ing"


def _verb_paradigms():
    forms, participles, irregular, simple_past = {}, {}, {}, {}
    for entry in [*_VERB_IRREGULAR.split(","), *_VERB_REGULAR]:
        base, *past = entry.split()
        irregular.update((word, base) for word in past if word != base and base != "do")
        y = base.endswith("y") and base[-2] not in "aeiou"
        third = base[:-1] + "ies" if y else base + ("es" if base.endswith(("ch", "sh", "s", "o")) else "s")
        if not past:
            past = [_regular_past(base)]
        simple_past[base] = past[0]
        participles[base] = past[-1]
        for form in [third, _gerund(base), *past]:
            if form != base:
                forms[form] = base
    return forms, participles, irregular, simple_past


_VERB_FORMS, _VERB_PARTS, IRREGULAR_ROOTS, SIMPLE_PAST = _verb_paradigms()


def past_form(verb: str) -> str:
    """Comparison form for a known base verb, never a standalone correction."""
    return SIMPLE_PAST.get(verb) or _regular_past(verb)


def gerund_base(word: str) -> str | None:
    """Only match known gerunds. Dropping -ing can confuse 'hop' and 'hope'."""
    return _VERB_FORMS.get(word) if word.endswith("ing") else None


_VERB_TAIL = r"((?: (?:not|never|even|only|just|also|still|really|already|ever|recently|probably)){0,3} )([a-z]+)\b(?!-)"
_VERB_BARE = re.compile(
    r"\b((?:could|would|might|should|must|do|does|did)(?:n['’]t)?|(?:ca|wo)n['’]t|"
    r"can|cannot|will|may|shall|used to)" + _VERB_TAIL, re.I)
_VERB_CAUSE = re.compile(r"\b((?:make|makes|made|making) (?:me|him|her|you|us|them))" + _VERB_TAIL, re.I)
# "Her" may instead introduce a noun phrase ("let her paid leave expire").
_LET = re.compile(r"\b((?:lets?|letting) (?:me|him|you|us|them))" + _VERB_TAIL, re.I)
_INFINITIVE = re.compile(
    r"\b((?:forget(?:s|ting)?|forgot(?:ten)?|remember(?:s|ed)?|want(?:s|ed)?|decide[ds]?|"
    r"plan(?:s|ned)?|hope[ds]?|manage[ds]?|how|what|where|when|who|whether) to)" + _VERB_TAIL, re.I)
_OBLIGATION = re.compile(
    r"(?:^|(?<=[.!?,;] )|(?<= and )|(?<= but )|(?<= so )|(?<= because ))"
    r"((?:(?:i|we|you|they|he|she|it) had|"
    r"(?:i|we|you|they) have|(?:he|she|it) has) to)" + _VERB_TAIL, re.I)
DIFFICULTY = r"(?:have|has|had|having) (?:some |a lot of |no )?(?:trouble|difficulty|a hard time)"
_GERUND_COMPLEMENT = re.compile(
    rf"\b({DIFFICULTY}|"
    # "Getting used to ..." can itself be the subject. A tool "is used to open" something.
    r"(?:^|(?<=[.!?,;] ))getting used to|"
    r"(?:(?:i|we|you|he|she|they|people)(?: (?:often|still|never|can|could|will|have|has|had|"
    r"can['’]t|couldn['’]t|not|to)){0,2} (?:(?:am|is|are|was|were)(?:n['’]t)?|get|gets|got|been)|"
    r"i['’]m|(?:we|they|you)['’]re|(?:he|she)['’]s) (?:not )?(?:(?:still |slowly )?getting )?used to) "
    r"([a-z]+)\b(?!-)", re.I)
_VERB_HAVE = re.compile(
    r"\b((?:have|has|had)(?:n['’]t)?|(?:i|we|you|they)['’]ve|(?:i|we|you|they|he|she|it)['’]d)"
    + _VERB_TAIL, re.I)
_VERB_PASSIVE = re.compile(r"\b(am|is|are|was|were|be|being|been)" + _VERB_TAIL + r"(?= (to|into|by)\b)", re.I)
_VERB_PUT = re.compile(r"\bputted(?= (?:it|them|the \w+|my \w+) (?:in|into|on|under|inside) (?:my|a|the) \w+)", re.I)
_SUBJECT = re.compile(r"\b(?:i|we|you|they|he|she|it|this|that|(?:the|a|an|my|our|your|his|her|their) [a-z]+) $", re.I)
_RELATIVE_OBJECT = re.compile(r"\b(?:a|an|the|my|our|their) (?:[a-z]+ ){1,2}(?:that|which) $", re.I)
_OBJECT = re.compile(
    r" (?:it|me|us|him|them|you|(?:a|an|the|my|our|your|his|her|their) "
    r"(?!(?:next|last|same|previous|following|morning|afternoon|evening|night|day|week|month|year|time)\b)[a-z]+)\b", re.I,
)


def _regular_base(verb: str) -> str | None:
    # Only invert -ed after a subject and an auxiliary that requires a
    # bare verb. Don't strip an ending from a base like "need" or "feed".
    if len(verb) < 5 or not verb.endswith("ed") or verb.endswith("eed"):
        return None
    stem = verb[:-2]
    if verb.endswith("ied"):
        return stem[:-1] + "y"
    if re.search(r"([bdgmnprt])\1$", stem):
        return stem[:-1]
    # Restore silent e for productive endings such as -clude, -ize and
    # -ate and short vowel-consonant stems like "hope" (vs. "hopped").
    if re.search(r"(?:[cvz]|clud|vid|uid|at|plet|[aio]s|[bcdfgkpt]l|[aeioun]g|"
                 r"[^aeiou][aiou]r|^[^aeiou]+[aeiou][bdklmnprst])$", stem):
        return stem + "e"
    return stem


def _past_perfect_context(text, match):
    # 'd can mean would. Require a completed event close to this clause.
    previous = re.split(r"[.!?]\s+", text[:match.start()].rstrip(".!? "))[-1]
    previous = re.split(r",\s+(?:and|but)\s+", previous, flags=re.I)[-1]
    following = re.split(r"[.!?]", text[match.end():])[0]
    # Indirect "asked if" means "asked whether". A separate condition still blocks the repair.
    previous = re.sub(r"\b(asked(?: (?:me|us|him|her|them|you))?|wondered|wanted to know) if$",
                      r"\1 whether", previous, flags=re.I)
    if re.search(r"\b(?:if|would|could|tomorrow|next|otherwise|suppose|wish)\b", previous + " " + following, re.I):
        return False
    event = (r"\b(?:was|were|had|came|went|got|said|told|took|gave|bought|chose|left|arrived|asked|wondered|"
             r"(?:i|we|she|he|they|you|it|(?:my|the|our) \w+) [a-z]{3,}ed)\b")
    already = re.search(r"\balready\b", match[2], re.I)
    past = re.search(event, previous, re.I) or re.search(r"\b(?:when|before|by the time)\b.*" + event, following, re.I)
    return (already or past) if match[1].lower() == "had" else (already and past)


def _verb_variants(match, target):
    phrase = match[1] + match[2] + target
    yield match, phrase
    aux = match[1].lower().replace("’", "'")
    if aux.endswith(("'ve", "'d")):
        expanded = re.split(r"['’]", match[1])[0] + (" had" if aux.endswith("'d") else " have")
    elif aux.endswith("n't"):
        expanded = {"ca": "can", "wo": "will"}.get(aux[:-3], aux[:-3]) + " not"
    else:
        return
    yield match, expanded + match[2] + target


def _verb_candidates(text: str):
    for match in _GERUND_COMPLEMENT.finditer(text):
        verb = match[2]
        if verb not in _VERB_PARTS and verb not in {"focus", "concentrate", "wake", "put", "read", "share"}:
            continue
        # "They are used to open the doors" may describe a set of keys.
        if re.match(r"they(?:['’]re| (?:are|were)) (?:not )?used to", match[1], re.I):
            continue
        # "I'm used to work" can refer to a noun, as can "sleep deprivation".
        if match[1].lower().endswith("used to") and verb not in {"do", "wake"} and not (
                (verb == "live" and re.match(r" (?:in|on|at|near|with|abroad|here|there)\b", text[match.end():], re.I))
                or _OBJECT.match(text[match.end():]) or re.match(
                    r" (?:up|down|out|off|early|late|quickly|slowly|alone)\b", text[match.end():], re.I)):
            continue
        yield match, match[1] + " " + _gerund(verb)

    for match in (m for pattern in (_VERB_BARE, _VERB_CAUSE, _INFINITIVE, _OBLIGATION, _LET)
                  for m in pattern.finditer(text)):
        aux, _, verb = (word.lower() for word in match.groups())
        if verb in {"had", "has"} and match.re is _VERB_BARE and aux.startswith(("do", "did")):
            yield from _verb_variants(match, "have")
            continue
        base = _VERB_FORMS.get(verb)
        if not base and match.re is _VERB_BARE and _SUBJECT.search(text[:match.start()]):
            # Affirmative "did" may itself be the verb in "I did guided tours".
            if aux in {"do", "does", "did"} and not match[2].strip() and not _OBJECT.match(text[match.end():]):
                continue
            base = _regular_base(verb)
        if not base or verb in {"saw", "fell"} or match[3] != verb:
            continue
        # Only undo an extra past ending after "had to" or "let me".
        if match.re in (_OBLIGATION, _LET) and SIMPLE_PAST.get(base) != verb:
            continue
        if verb == "found" and not (re.search(r"(?:n['’]t|not)\b", aux + match[2], re.I)
                                    and re.match(r" (?:it|him|her|me|us|them|you)\b", text[match.end():], re.I)):
            continue
        # Avoid noun uses ("the tin can costs"), gerunds after do, and "am used to".
        if aux in {"can", "will", "may", "used to"} and not re.search(
                r"\b(?:i|we|you|they|he|she|it) $", text[:match.start()], re.I):
            continue
        if aux.startswith(("do", "did")) and (verb.endswith("ing") or
                verb.endswith("s") and not re.match(r" (?:it|me|us|them|you|to|the|my|a)\b", text[match.end():], re.I)):
            continue
        if match.re is _VERB_CAUSE and (verb.endswith("s") or verb in {"known", "understood", "lost", "wanted", "heard"}):
            continue
        yield from _verb_variants(match, base)

    # More specific perfect-tense checks below take precedence.
    covered = {m.end() for pattern in (_PERFECT, _MODAL_PERFECT, _EXPERIENCE) for m in pattern.finditer(text)}
    for match in _VERB_HAVE.finditer(text):
        aux, adv, verb = (word.lower() for word in match.groups())
        if match.end() in covered or match[3] != verb or (verb.endswith(("ing", "s")) and verb not in _VERB_PARTS):
            continue
        if aux.endswith(("'d", "’d")) and not _past_perfect_context(text, match):
            continue
        base = _VERB_FORMS.get(verb, verb)
        part = _VERB_PARTS.get(base)
        if not part and aux == "had" and len(verb) >= 5:
            # Unknown participles ("shown", "hidden") and nominal objects
            # ("I was told a story that he had lunch") are not bare verbs.
            if (verb.endswith(("ed", "en", "wn")) or verb in _MASS_NOUNS
                    or verb in {"lunch", "dinner", "breakfast", "coffee", "class", "trouble"}):
                continue
            subject = _SUBJECT.search(text[:match.start()])
            # An object can precede the subject in a relative clause
            # ("the restaurant that my cousin had recommended").
            if (subject and (_OBJECT.match(text[match.end():]) or _RELATIVE_OBJECT.search(text[:subject.start()]))
                    and _past_perfect_context(text, match)):
                yield from _verb_variants(match, _regular_past(verb))
            continue
        if not part or part == verb or verb in {"work", "saw", "live", "help", "practice", "use"}:
            continue
        # Bare nominal complements ("have lunch", "have play time") give no tense evidence.
        if verb == base and base not in {
            "arrive", "attend", "bring", "choose", "consider", "decide", "enjoy", "forget", "give", "go",
            "learn", "make", "manage", "receive", "remember", "say", "see", "speak", "take", "tell",
        } and not (adv.strip() and re.match(r"(?:$|[.,;?!]| (?:it|them|me|him|us|her|my|our|the|a|an|to|up|this|that|"
                                            r"yet|[a-z]+ing)\b)", text[match.end():], re.I)):
            continue
        yield from _verb_variants(match, part)

    for match in _MODAL_PASSIVE.finditer(text):
        yield match, match[1] + _VERB_PARTS[match[2].lower()]
    for match in _VERB_PASSIVE.finditer(text):
        aux, _, verb, link = (word.lower() for word in match.groups())
        if aux == "be" and verb in {"allow", "ask", "expect", "encourage", "invite", "require", "force", "advise"}:
            continue  # covered by the existing modal passive
        if ((link == "to" and verb in {"tell", "teach", "ask", "invite", "require", "allow", "force", "encourage", "advise", "expect"})
                or (link == "into" and verb in {"turn", "change", "make", "convert", "divide", "transform", "translate"})
                or (link == "by" and verb in {"build", "write", "make", "teach", "invite", "choose", "sell", "buy"})):
            yield match, match[1] + match[2] + _VERB_PARTS[verb]
    for match in _VERB_PUT.finditer(text):
        sentence = re.split(r"[.!?;]", text[:match.start()])[-1] + re.split(r"[.!?;]", text[match.end():])[0]
        if not re.search(r"\b(?:golf|putter|greens?|holes?|cups?|balls?)\b", sentence, re.I):
            yield match, "put"


def morphology_candidates(text: str):
    yield from _verb_candidates(text)
    for match in _MISSING_MORE.finditer(text):
        clause = re.split(r"[.,;!?]", text[:match.start()])[-1]
        if not re.search(r"\b(?:rather|more|less|not|never|hardly|no)\b|n['’]t\b", clause, re.I):
            yield match, match.expand(r"\1 more \2 than")
    # Keep approximations ("about ten") and objects before the verb
    # ("what should we discuss about the trip?") out of this repair.
    for match in _DISCUSS.finditer(text):
        clause = re.split(r"[.,;!?]", text[:match.start()])[-1]
        if not re.search(r"\b(?:what|which|that|anything|nothing|something|much|more|lots?)\b", clause, re.I):
            yield match, match.expand(r"\1 \2")
    for match in (m for pattern in (_PARTITIVE, _PARTITIVE_END, _COUPLE) for m in pattern.finditer(text)):
        # The following predicate must agree with the number, not the
        # possessive. Requiring it here keeps modifiers ("tyre shops") out.
        prefix, noun = match[1], match[2]
        predicate = match[3] if match.re is _PARTITIVE else ""
        wrong_agreement = {"are", "were", "have"} if prefix.lower().startswith("one") else {"is", "was", "has"}
        if predicate.lower() in wrong_agreement:
            continue
        if (noun != noun.lower() or noun in IRREGULAR_PLURAL.values()
                or noun.endswith("s") and not noun.endswith("ss") and noun != "bus"
                or noun in _MASS_NOUNS or noun in {"family", "class", "staff", "team", "group", "fish", "sheep"}):
            continue
        plural = IRREGULAR_PLURAL.get(noun, regular_plural(noun))
        yield match, prefix + plural + (" " + predicate if predicate else "")
    for match in _PERFECT.finditer(text):
        verb = match[2].lower()
        if verb == "rose" and (match[2][0].isupper() or not re.match(
            r" (?:sharply|steadily|slightly|rapidly|considerably|so much|by \d|from \d|to \d)", text[match.end():], re.I
        )):
            continue
        if verb == "saw" and not re.match(
            r"(?:$|[,.!?;]| (?:so|by|to|since|in|over|from|recently|again|sharply|a|the|me|him|her|it|us|them|you)\b)",
            text[match.end():], re.I,
        ):
            continue
        phrase = match[1] + _PARTICIPLE[verb]
        yield match, phrase
        if re.search(r"n['’]t | not ", phrase):
            expanded = re.sub(r"n['’]t ", " not ", phrase)
            yield match, expanded if expanded != phrase else phrase.replace(" not ", "n't ")
    for match in _MODAL_PERFECT.finditer(text):
        yield match, match[0] + ("d" if match[2].lower().endswith("e") else "ed")
        if match[2].lower() == "learn":
            yield match, match[0] + "t"
    for match in _EXPERIENCE.finditer(text):
        # Keep "before" out of nested clauses like "food I hadn't seen before".
        context = re.split(r"[.!?;,\n]|\bbefore\b", text[match.end():], maxsplit=1, flags=re.I)[0]
        if re.search(r"\b(?:i|you|we|he|she|it|they|who|that|which|and|or|when|if|had|was|were)\b", context, re.I):
            continue
        verb = match[2].lower()
        past = match[1].lower().endswith("d")
        if past:  # 'd could mean "would". Require an earlier past event.
            previous = re.split(r"[.!?]\s+", text[:match.start()].rstrip(".!? "))[-1]
            if not re.search(r"\b(?:was|were|had|took|went|gave|lent|bought|[a-z]{3,}ed)\b", previous, re.I):
                continue
        elif verb == "live":  # "She's never live" can refer to a broadcast.
            continue
        participle = {"try": "tried", "travel": "travelled"}.get(verb, verb + ("d" if verb.endswith("e") else "ed"))
        yield match, f"{match[1]} never {participle}"
        yield match, f"{match[1][:-2]} {'had' if past else 'has'} never {participle}"
    for match in _EMBEDDED.finditer(text):
        # "Which child was the winner" already has a subject. Only move
        # a pronoun here ("what colour was it"), never a noun phrase
        # whose role in a what/which question could be ambiguous.
        if match[2].lower().startswith(("which", "what")) and " " in match[4]:
            continue
        yield match, match.expand(r"\1\2 \4 \3")
    for match in _EMBEDDED_AUX.finditer(text):
        aux, verb = match[3].lower(), match[6].lower()
        if aux in {"had", "has", "have"}:
            singular = match[4].lower() not in {"i", "we", "they", "you"}
            if aux != "had" and (aux == "has") != singular:
                continue
            if not (verb.endswith("ed") or verb in _VERB_PARTS.values()
                    or verb in {"been", "hidden", "shown", "put", "read"}):
                continue
        elif (match[2].lower() in {"if", "whether"} and verb not in _VERB_PARTS
              and verb not in {"be", "have", "put", "read"}):
            continue
        # Keep the predicate in the evidence: a different action cannot confirm the inversion.
        if "?" not in re.split(r"[.!;]", text[match.end():], maxsplit=1)[0]:
            yield match, match.expand(r"\1\2 \4 \3\5")
            if match[2].lower() == "if":
                yield match, match.expand(r"\1whether \4 \3\5")
    for match in _PREDICATIVE.finditer(text):
        yield match, match[1] + " " + _POSSESSIVE[match[2].lower()]
    for pattern, replacement in _PATTERNS:
        for match in pattern.finditer(text):
            yield match, match.expand(replacement)
