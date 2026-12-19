"""Ordered comparison of equivalent spoken phrases for Part 1 Natural, never Top Fix."""

import re

from .feedback_guard import content_roots, normalize_spoken_text_for_similarity

_HOURS = "one two three four five six seven eight nine ten eleven twelve".split()
_CLOCK = re.compile(
    rf"\b(at|by|before|after|around) ({'|'.join(_HOURS)}|1[0-2]|[1-9])"
    r"(?::00)?(?:\s*([ap])\.?m\b| (in the morning|in the evening)\b)?(?!\w|[.:]\d)"
)
_ADJUNCT = re.compile(
    r" ((?:after|before) (?:school|work|class|dinner|lunch|breakfast)|in my free time|"
    r"every (?:day|morning|evening|weekend)|on weekends|at night)$"
)

# Canonical forms are comparison keys only. Keep the verb's arguments in order
# and never replace arbitrary nouns based on similarity or a percentage match.
_PHRASES = (
    (r"favourite", "favorite"),
    (r"(?:every single|each) (day|morning|week|month|year)", r"every \1"),
    (r"(?:when i have|during my|in my) (?:free|spare) time", "in my free time"),
    (r"lots of", "a lot of"),
    (r"speak (to|with)", r"talk \1"),
    (r"on my own", "by myself"),
    (r"eat (a (?:nice |good )?)?(breakfast|lunch|dinner)", r"have \1\2"),
    (r"take the (bus|train|subway|metro) to (work|school|college|university)", r"go to \2 by \1"),
    (r"walk to (work|school|college|university)", r"go to \1 on foot"),
    (r"get up (?:in|on|at) the same (?:schedule|time)", "get up at the same time"),
    (r"(?:stick to|keep to) the same (schedule|routine)", r"follow the same \1"),
    (r"do not (?:really )?have a (?:(?:specific|particular) )?favorite", "do not have a favorite"),
    (r"every (\w+) for me is good", r"every \1 is good for me"),
    (r"any (\w+) is a good one for me", r"every \1 is good for me"),
    (r"^(\w+) i (like|enjoy|love) because", r"i \2 \1 because"),
)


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


def _canonical(text: str, morning: bool, fillers: set[str]) -> tuple[str, ...]:
    def clock(match):
        prep, hour, period, spoken = match.groups()
        if spoken:
            period = "a" if spoken == "in the morning" else "p"
        if hour in _HOURS:
            hour = str(_HOURS.index(hour) + 1)
        if not period and morning and hour != "12":
            period = "a"
        return f"{prep} {hour}{period + 'm' if period else ''}"

    text = _CLOCK.sub(clock, text.lower().replace("’", "'"))
    text = re.sub(r"\b(i|we|they|you)'ll\b", r"\1 will", text)
    text = re.sub(r"\b(we|they|you)'re\b", r"\1 are", text)
    text = re.sub(r"\b(he|she|there|that|it|morning|evening|day|weekend)'s\b", r"\1 is", text)
    text = normalize_spoken_text_for_similarity(text)
    if fillers:
        text = " ".join(w for w in text.split() if w not in fillers)
    for pattern, replacement in _PHRASES:
        text = re.sub(rf"\b(?:{pattern})\b", replacement, text)
    text = _routine(_recurring_preferences(text))

    # A repeated first-person subject can be implicit in a coordinated verb phrase.
    text = re.sub(r"\bi ((?:(?!he |she |they |we |you |and |but |or )\w+ ){1,12})and i ", r"i \1and ", text)
    return ordered_roots(_clause_order(text).split())


def ordered_roots(words: list[str]) -> tuple[str, ...]:
    """Retain relationships and alternatives even when they use grammar words."""
    roots = []
    for word in words:
        if word in {"and", "or", "but", "with", "by"}:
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
