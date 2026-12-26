"""Ordered comparison of equivalent spoken phrases for Natural, never Top Fix."""

import re

from .feedback_guard import VERB_ROOTS, content_roots, normalize_spoken_text_for_similarity
from .spoken_register import REGISTER, reduce_wordiness

_HOURS = "one two three four five six seven eight nine ten eleven twelve".split()
_CLOCK = re.compile(
    rf"\b(at|by|before|after|around) ({'|'.join(_HOURS)}|1[0-2]|[1-9])"
    r"(?::00)?(?:\s*([ap])\.?m\b| (in the morning|in the evening)\b)?(?!\w|[.:]\d)"
)
_ADJUNCT = re.compile(
    r" ((?:after|before) (?:school|work|class|dinner|lunch|breakfast)|in my free time|"
    r"every (?:day|morning|evening|weekend|week|month|year)|on weekends|at night)$"
)

# Canonical forms are comparison keys only. Keep the verb's arguments in order
# and never replace arbitrary nouns based on similarity or a percentage match.
_PHRASES = REGISTER + (
    (r"favourite", "favorite"),
    (r"much (fewer|more|less)", r"far \1"),
    (r"(teach|teaches|taught) (me|him|her|us|them) how to (?=play |ride |swim\b|cook\b|drive\b)", r"\1 \2 to "),
    (r"in (my|our|their|your) day to day life", r"in \1 daily life"),
    (r"(?:most important|main|biggest|primary) reason", "main reason"),
    (r"reason why", "reason"),
    (r"more fair", "fairer"),
    (r"lose (?:the |my |our )?connection with(?= (?:(?:my|our|your) )?(?:friends|family|people|colleagues)\b)", "lose touch with"),
    (r"at weekends", "on weekends"),
    (r"fine (?:with|for) me", "fine for me"),
    (r"i find it (easy|hard|difficult|convenient) to", r"it is \1 for me to"),
    (r"meet with (?=(?:my|our|the) )", "meet "),
    (r"before i go to sleep", "before bed"),
    (r"although (i|we|they|he|she|it) (do|does|did) not", r"but \1 \2 not"),
    (r"(?:every single|each) (day|morning|evening|night|week|weekend|month|year)", r"every \1"),
    (r"approximately (?=\d|once |twice |[a-z]+ (?:minutes?|hours?|days?|weeks?)\b)", "about "),
    (r"(?:like|enjoy) the way (?=(?:i|we|he|she|they|it|you) )", "like how "),
    (r"i am really into (?=[a-z]+ing\b)", "i really like "),
    (r"(i|we|they|you) make use of", r"\1 use"),
    (r"(i|we|they|you) have a tendency to", r"\1 tend to"),
    (r"for the purpose of (?=[a-z]+ing\b)", "to "),
    (r"the introduction of (?=(?:a|an|the) )", "introducing "),
    (r"result in a reduction in", "reduce"),
    (r"((?:waiting|journey|travel|processing) times?) for ([a-z]+s)", r"\2 \1"),
    (r"(extend(?:s|ing|ed)? it) to the (entire|whole)", r"\1 across the \2"),
    (r"(i|we|they|you) do this (?=on a |every |daily |weekly |monthly |yearly )", r"\1 do it "),
    (r"somewhere to (?=[a-z]+\b)", "a place to "),
    (r"(i|we|they|you) make a phone call to (?=(?:my|our|your|their|the) )", r"\1 call "),
    (r"i am of the opinion that", "i think"),
    (r"we are of the opinion that", "we think"),
    # A second possessive can be implicit only for a short, parallel pair.
    (r"(carry|pack|store|keep|hold) (my|our|your|their|his|her) ([a-z]+) and \2 ([a-z]+)", r"\1 \2 \3 and \4"),
    (r"(?:when i have|during my|in my) (?:free|spare|leisure) time", "in my free time"),
    (r"lots of", "a lot of"),
    (r"speak(s|ing)? (to|with)", r"talk\1 \2"),
    (r"normally", "usually"),
    (r"(watch(?:es|ing|ed)?|see|saw) films", r"\1 movies"),
    (r"on my own", "by myself"),
    (r"eat (a (?:nice |good )?)?(breakfast|lunch|dinner)", r"have \1\2"),
    (r"get up (?:in|on|at) the same (?:schedule|time)", "get up at the same time"),
    (r"(?:stick to|keep to) the same (schedule|routine)", r"follow the same \1"),
    (r"do not (?:really )?have a (?:(?:specific|particular) )?favorite", "do not have a favorite"),
    (r"every (\w+) for me is good", r"every \1 is good for me"),
    (r"any (\w+) is a good one for me", r"every \1 is good for me"),
    (r"^(\w+) i (like|enjoy|love) because", r"i \2 \1 because"),
)


_DURATION = re.compile(
    r"\bthe (?:amount of )?time (it takes (?:me|us|them|him|her|you)) to "
    r"((walk|cycle|drive|travel)(?: (?:to|from) (?:the |my |our )?[a-z]+| home| there)?) "
    r"is ((?:approximately |about )?)(\d+|[a-z]+) (minutes?|hours?)\b", re.I,
)


def _short_journey(text: str) -> str:
    def duration(m: re.Match[str]) -> str:
        actor = m[1].capitalize() if m[0][0].isupper() else m[1]
        return f"{actor} {'about ' if m[4] else ''}{m[5]} {m[6]} to {m[2]}"

    text = _DURATION.sub(duration, text)
    # Resolve "there" only for an adjacent statement of distance from
    # home with exactly the same named destination in both sentences.
    return re.sub(r"\b(there is (?:a|an) ([a-z]+)) (?:near|in close proximity to) "
                  r"((?:my|our|their|your) (?:home|house|flat|office|school)\. "
                  r"it takes (?:me|us|them|him|her|you) (?:about )?\w+ (?:minutes?|hours?) "
                  r"to (?:walk|cycle|drive|travel)) to the \2\b", r"\1 near \3 there", text, flags=re.I)


def register_suggestion(answer: str, proposal: str) -> str | None:
    """Shorten only phrases the proposal targeted. Never import an unverified clause."""
    result = reduce_wordiness(answer, proposal)
    # Keep the speaker's purpose, using only an infinitive that appeared
    # in the proposal and denotes the same action as the original gerund.
    purpose = re.search(r"\bfor the purpose of ([a-z]+ing)\b(?= ([a-z]+)\b)", result, re.I)
    if purpose and not re.match(r"[^.!?;]*\b(?:and|or) \w+ing\b", result[purpose.end():], re.I):
        actions = [v for v in re.findall(rf"\bto ([a-z]+) {purpose[2].lower()}\b", proposal.lower())
                   if purpose[1].lower() in {v + "ing", v.removesuffix("e") + "ing", v + v[-1] + "ing"}]
        if len(actions) == 1:
            link = "To " if purpose[0][0].isupper() else "to "
            result = result[:purpose.start()] + link + actions[0] + result[purpose.end():]
    for pattern, spoken in REGISTER:
        old = re.compile(rf"\b{pattern}\b", re.I)
        if not old.search(answer) or len(old.findall(answer)) != 1 or old.search(proposal):
            continue
        new = re.compile(rf"\b{spoken}\b", re.I)
        if not new.search(answer) and len(new.findall(proposal)) == 1:
            result = old.sub(lambda m: spoken.capitalize() if m[0][0].isupper() else spoken, result)
    # An impersonal duration in the suggestion must not erase the speaker.
    m = _DURATION.search(answer)
    if m and re.search(rf"\b{m[5]}[- ]{m[6].rstrip('s')} {m[3]}\b", proposal, re.I):
        result = _short_journey(result)
    if result == answer:
        return None
    if not re.search(r"\b(?:once|twice|times)\b", answer, re.I):
        result = re.sub(r"\bon a (daily|weekly|monthly|yearly) basis\b",
                        lambda m: "every " + _FREQUENCIES[m[1]], result)
    return reduce_wordiness(result)


_FREQUENCIES = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}
_DESTINATION = r"(?:work|school|college|university|(?:the|my) [a-z]+)"
_TRIPS = (
    (r"(?:cycl(?:e|es|ed|ing)|bik(?:e|es|ed|ing)|(?:ride|rides|rode|riding) a (?:bike|bicycle))", "by bike"),
    (r"walk(?:s|ed|ing)?", "on foot"),
    (r"(?:take|takes|took|taking) the (bus|train|subway|metro)", r"by \1"),
    (r"(?:take|takes|took|taking) a (taxi|cab)", r"by \1"),
)


def preserve_frequency(answer: str, proposal: str) -> str:
    """A recurring habit need not happen exactly once per period."""
    periods = re.findall(r"\bon a (daily|weekly|monthly|yearly) basis\b", answer, re.I)
    if len(periods) != 1 or re.search(r"\b(?:once|twice|times)\b", answer, re.I):
        return proposal
    unit = _FREQUENCIES[periods[0].lower()]
    count = re.compile(rf"\bonce (?:a|per) {unit}\b", re.I)
    if len(count.findall(proposal)) != 1:
        return proposal
    return count.sub(lambda m: ("Every " if m[0][0].isupper() else "every ") + unit, proposal)


def frequency_suggestion(answer: str, proposal: str, tip: str) -> str | None:
    """Keep a supported frequency edit without changing what happens or when."""
    periods = list(re.finditer(r"\bon a (daily|weekly|monthly|yearly) basis\b", answer, re.I))
    if len(periods) != 1 or re.search(r"\b(once|twice|times)\b", answer, re.I):
        return None
    match = periods[0]
    phrase = "every " + _FREQUENCIES[match[1].lower()]
    if (match[0].lower() not in tip.lower() or phrase not in tip.lower()
            or len(re.findall(rf"\b{phrase}\b", proposal, re.I)) != 1
            or re.search(rf"\b{phrase}\b", answer, re.I)):
        return None
    return answer[:match.start()] + (phrase.capitalize() if match[0][0].isupper() else phrase) + answer[match.end():]


def _habits(text: str) -> str:
    # Only treat adverbs as frequency equivalents. "Daily news" is a noun
    # phrase, and "twice daily" is not interchangeable with "once a day".
    def frequency(match):
        return "every " + _FREQUENCIES[match[1]]

    text = re.sub(r"\b(?:on a )?(daily|weekly|monthly|yearly)"
                  r"(?: basis\b|(?=$| (?:and|but|because|although|if|when|so|i|we|they|he|she|"
                  r"usually|often|sometimes|typically)\b))", frequency, text)
    text = re.sub(r"\bby bicycle\b", "by bike", text)
    text = re.sub(r"\b(one time|two times) (?=(?:a|per) (?:day|week|month|year)\b)",
                  lambda m: "once " if m[1] == "one time" else "twice ", text)
    text = re.sub(rf"\b(?:go|goes|went|going|travel(?:s|led|ed|ling|ing)?) to ({_DESTINATION}) "
                  r"(?:(every \w+) )?(by \w+|on foot)\b",
                  lambda m: f"go to {m[1]} {m[3]}" + (f" {m[2]}" if m[2] else ""), text)
    for verb, mode in _TRIPS:
        pattern = rf"\b{verb} to (?P<destination>{_DESTINATION})\b"
        text = re.sub(pattern, rf"go to \g<destination> {mode}", text)
    return text


def _recurring_preferences(text: str) -> str:
    """Resolve an omitted topic only when a later universal statement supplies it."""
    topic = re.search(r"\bevery (morning|evening|day|weekend) is good for me\b", text)
    if not topic or "do not have a favorite" not in text:
        return text
    noun = topic.group(1)
    text = re.sub(rf"\bdo not have a favorite {noun}\b", "do not have a favorite", text)
    claim = topic.group()
    # The speaker has both denied a single favourite and explicitly said all
    # are good. A repeated conclusion may be expressed just once.
    text = re.sub(rf"\bevery {noun} is my favorite {noun}\b", claim, text)
    if text.count(claim) == 2 and text.endswith(claim):
        text = text.replace(f"{claim} because i ", "i ", 1)
    return text


def _routine(text: str) -> str:
    # Do not equate a general routine with a wake-up time unless the action
    # and its frequency are independently present in the same clause.
    if "every morning" not in text:
        return text
    repeated = r"get up at the same time (?:every day )?(?:and (?:i )?)?always (?:get up )?"
    routine = r"follow the same (?:routine|schedule) (?:every day )?and (?:i )?always get up "
    return re.sub(rf"\b(?:{repeated}|{routine})(?=(?:at|before|after|by) \d)",
                  "get up at the same time and always get up ", text)


def _clause_order(text: str) -> str:
    """A time adjunct can move within its clause, never across another claim."""
    parts = re.split(r" (and|but|or|because|although|if|when|so) ", text)
    for i in range(0, len(parts), 2):
        clause = parts[i]
        time = _ADJUNCT.search(clause)
        if time and re.match(r"^(?:i|we|they|he|she|it) ", clause):
            parts[i] = f"{time[1]} {clause[:time.start()]}"
    return " ".join(parts)


def spoken_predicates(text: str) -> str:
    """Compare non-possessive 'have' and reason clauses before counting finite verbs."""
    text = reduce_wordiness(_short_journey(text))
    # Compare light verbs before the role check: "go for a walk" does
    # not assign a beneficiary. Retain the actor, activity and modifiers.
    text = re.sub(r"\b((?:i|we|they|you) (?:(?:always|usually|often|sometimes|never) )?)"
                  r"(?:engage in|go for) (a (?:(?:short|long|quick|brisk|slow) )?(?:walk|stroll|hike|swim))\b",
                  r"\1take \2", text, flags=re.I)
    # Only omit an identical subject repeated within a short, coordinated action.
    text = re.sub(r"\b(i|we) ((?:(?!he |she |they |we |i |you |and |but |or )\w+ ){1,9})and then \1 ",
                  r"\1 \2and then ", text, flags=re.I)
    # Keep the past on the action itself and retain 'mainly'. Do not remove a
    # past copula from a present action, or cross a sentence or another clause.
    def reason(m: re.Match[str]) -> str:
        verb, link = m[2].lower(), m[3].lower()
        if link == "was" and not (verb.endswith("ed") or verb in VERB_ROOTS):
            return m[0]
        return m[1] + " mainly because"

    return re.sub(
        r"\bthe (?:main|most important|primary|biggest) reason (?:why )?"
        r"((?:i|we) ([a-z]+)(?: (?!and\b|or\b|but\b|if\b|when\b|that\b|because\b)[a-z]+){1,8}?) "
        r"(is|was) (?:that|because)\b", reason, text, flags=re.I,
    )


def _spoken_clauses(text: str) -> str:
    # A habitual sport can be named as the activity itself. Preserve
    # the frequency and keep directed trips ("go running to ...") apart.
    sports = {"swimming": "swim", "running": "run", "jogging": "jog", "skiing": "ski", "walking": "walk"}
    text = re.sub(
        r"\b(i|we|they|you) ((?:often |sometimes |usually |always )?)go (swimming|running|jogging|skiing|walking)"
        r"(?= (?:once|twice|every|three times|four times|each|most|on (?:saturdays|sundays))\b)",
        lambda m: m[1] + " " + m[2] + sports[m[3]], text,
    )
    text = re.sub(r"\b(talk|chat) with (him|her|them|us|me|you)(?= while | when |$)", r"talk with \2", text)
    # An impersonal journey duration can also be expressed as a walk.
    # Keep a named traveller, the estimate and the starting place intact.
    text = re.sub(r"\bit (?:takes (?:only )?|only takes )((?:(?:about|around) )?(?:\d+|[a-z]+)) "
                  r"minutes to walk there from\b",
                  lambda m: "it is " + ("only " if "only" in m[0].split() else "") + m[1] + " minute walk from", text)
    text = re.sub(r"\bthe things i need (?:in (?:my )?daily life|every day|day to day)\b",
                  "the things i need day to day", text)
    text = re.sub(r"\b(easy|convenient) for me to (buy|get|find) (?=the things i need\b)", r"\1 to \2 ", text)
    # A fronted object must still be the object of the same verb. Do not
    # apply this to comparisons, multiple objects or arbitrary reordered words.
    text = re.sub(r"\bfor ([a-z]+s) (i (?:usually |often |always |sometimes )?(?:order|buy)) (online|in person)\b",
                  r"\2 \1 \3", text)
    if re.search(r"\b(?:recorders?|recordings?|transcribe|dictation)\b", text):
        text = re.sub(r"\btranscribes? what i say\b", "convert my voice into text", text)
        text = re.sub(r"\b(turn|turns|convert|converts) ((?:(?:my|our|your) )?(?:voice|speech|audio)) into (?:words|text)\b",
                      r"convert \2 into text", text)
    return text


def _canonical(text: str, morning: bool, fillers: set[str]) -> tuple[str, ...]:
    def clock(match):
        prep, hour, period, spoken = match.groups()
        if spoken:
            period = "a" if spoken == "in the morning" else "p"
        if hour in _HOURS:
            hour = str(_HOURS.index(hour) + 1)
        # An unrelated mention of morning doesn't fix the time of an
        # appointment elsewhere in the answer. Only recover a wake-up time.
        waking = re.search(r"\b(?:get up|wake up|(?:get|got) out of bed) $", match.string[:match.start()])
        if not period and morning and waking and hour != "12":
            period = "a"
        return f"{prep} {hour}{period + 'm' if period else ''}"

    text = _CLOCK.sub(clock, text.lower().replace("’", "'"))
    text = re.sub(r"\b(that would be [^.!?,;]+),? i think(?=[.!?]|$)", r"i think \1", text)
    text = re.sub(r"\b(i|we|they|you)'ll\b", r"\1 will", text)
    text = re.sub(r"\b(we|they|you)'re\b", r"\1 are", text)
    text = re.sub(r"\b(he|she|there|that|it|morning|evening|day|weekend)'s\b", r"\1 is", text)
    text = normalize_spoken_text_for_similarity(text)
    if fillers:
        text = " ".join(w for w in text.split() if w not in fillers)
    for pattern, replacement in _PHRASES:
        text = re.sub(rf"\b(?:{pattern})\b", replacement, text)
    text = _spoken_clauses(_habits(_routine(_recurring_preferences(text))))

    # A repeated first-person subject can be implicit in a coordinated verb phrase.
    text = re.sub(r"\bi ((?:(?!he |she |they |we |you |and |but |or )\w+ ){1,12})and i ", r"i \1and ", text)
    return ordered_roots(_clause_order(text).split())


def ordered_roots(words: list[str]) -> tuple[str, ...]:
    """Retain relationships and alternatives even when they use grammar words."""
    roots = []
    for i, word in enumerate(words):
        if word in {"very", "really"}:
            roots.append("really")
        elif (word == "so" and i + 1 < len(words) and words[i + 1] in {"i", "we", "they", "you", "he", "she"}
              and "instead" in words[i + 2:i + 7]):
            # A short sentence stating the alternative can be joined with
            # "so ... instead". Keep "so" in ordinary cause/result pairs.
            continue
        elif word in {"and", "or", "but", "so", "with", "by", "sometimes"}:
            roots.append(word)
        else:
            roots.extend(content_roots([word]))
    return tuple(roots)


def equivalent_phrasing(answer: str, candidate: str, fillers: set[str]) -> bool:
    """Require a complete ordered match after normalization, not a similarity threshold."""
    def exact_values(text):
        # Ignore zero minutes only on the hours the clock parser recognizes.
        return re.findall(r"\d+[.:]\d+", _CLOCK.sub("", text.lower()))

    if exact_values(answer) != exact_values(candidate):
        return False
    morning = all(re.search(r"\bmorning\b", text, re.I) for text in (answer, candidate))
    original = _canonical(answer, morning, fillers)
    return bool(original) and original == _canonical(candidate, morning, fillers)
