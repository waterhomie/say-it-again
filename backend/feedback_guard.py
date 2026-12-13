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
                [word for word in words if word in FACT_QUALIFIERS])
    return details(before) != details(after)


def _comparable_words(text: str) -> list[str]:
    text = normalize_spoken_text_for_similarity(text)
    text = re.sub(r"\bon my own\b", "by myself", text)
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
    "fell": "fall", "fallen": "fall", "forgot": "forget", "forgotten": "forget",
}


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
        root = re.sub(r"(?:ing|ed)$", "", root)
        if re.search(r"([^aeiou])\1$", root):
            root = root[:-1]
        root = {"liv": "live", "lik": "like", "giv": "give", "mak": "make", "tak": "take", "writ": "write"}.get(root, root)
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


def _supported_pair(answer: str, before: str, after: str) -> bool:
    # A replacement cannot change the person, object, quantity or polarity.
    if not before.strip() or not after.strip() or changes_facts(before, after) or wording_only(before, after):
        return False
    if len(re.findall(rf"(?<!\w){re.escape(before)}(?!\w)", answer, re.I)) != 1:
        return False
    left, right = (normalize_spoken_text_for_similarity(s).split() for s in (before, after))
    return content_roots(left) == content_roots(right)


def validate_spoken_changes(
    answer: str, correction: str | None, natural: str | None,
    errors: tuple[tuple[str, str], ...], phase: str,
) -> tuple[str | None, str | None, tuple[tuple[str, str], ...]]:
    """Validate the same values for the coaching cards and the session transcript."""
    checked = tuple((old, new) for old, new in errors if _supported_pair(answer, old, new))
    anchors = None
    if correction:
        change = correction.partition(" because ")[0]
        anchors = correction_text_anchors(correction) or correction_text_anchors(change)
        if not anchors and phase == "part2_long":
            anchors = part2_sentence_anchors(correction, answer)
        if anchors and not _supported_pair(answer, *anchors):
            correction = anchors = None
        elif not anchors and re.search(r'["“”]|→|->', correction):
            # Do not display a quoted claim we cannot locate as a sentence-only fix.
            correction = None
    if natural:
        pairs = checked + ((anchors,) if anchors else ())
        supported = any(re.search(rf"(?<!\w){re.escape(new.strip(' .,!?'))}(?!\w)", natural, re.I)
                        for _, new in pairs)
        if (not supported or changes_facts(answer, natural) or wording_only(answer, natural)
                or _overwritten(answer, natural)):
            natural = None
    return correction, natural, checked


def _overwritten(original: str, natural: str) -> bool:
    left, right = _comparable_words(original), _comparable_words(natural)
    if not left or len(right) > len(left) * 1.35 + 3:
        return True
    # Even one inflection can change half of a two-word answer.
    if content_roots(left) == content_roots(right):
        return False
    diff = SequenceMatcher(None, left, right, autojunk=False)
    if diff.ratio() < 0.60:
        return True
    for op, i, j, k, m in diff.get_opcodes():
        if op == "equal":
            continue
        # A single new content word can change the object or invent a location.
        # Allow common optional verb paraphrases only as suggestions.
        before, after = content_roots(left[i:j]), content_roots(right[k:m])
        if not after or before == after:
            continue
        if after == ("get",) and left[i:j] and left[j-1] in {"is", "are", "was", "were"}:
            continue
        if (before, after) not in {(("talk",), ("speak",)), (("speak",), ("talk",)),
                                   (("clean",), ("tidy",)), (("tidy",), ("clean",))}:
            return True
    return False
