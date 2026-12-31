"""A second, local check for optional style suggestions rejected by literal alignment.

The speaker's claims are the reference. Require matching high-risk details AND
support in both directions. A high model score alone never establishes fidelity.
"""

from __future__ import annotations

from collections import Counter
from difflib import SequenceMatcher
from itertools import groupby
import re
from time import monotonic

from .feedback_guard import (
    VERB_ROOTS, changes_definite_number, changes_motion_or_emphasis, content_roots, introduces_usage_error,
    normalize_spoken_text_for_similarity, wording_only,
)
from .feedback_morphology import gerund_base
from .meaning_model import entailment
from .part1_paraphrase import spoken_predicates
from .spoken_alignment import action_alignment, collapsed_repeat, conflicting_shortening, same_reference, shorten_from_source


# Comparison keys only, never text shown to the learner. Keep separate markers
# for estimates, limits and degree rather than stripping these as stop words.
_EQUIVALENTS = tuple((re.compile(rf"\b(?:{expression})\b"), term) for expression, term in (
    (r"generally|normally", "usually"),
    (r"on the majority of (?=(?:weekdays|weekends|weekday mornings|days|evenings)\b)", "most "),
    (r"frequently", "often"),
    (r"seldom", "rarely"),
    (r"on a (daily|weekly|monthly|yearly) basis", r"\1"),
    (r"daily|every single day", "every day"),
    (r"weekly|every single week", "every week"),
    (r"per (day|week|month|year)", r"a \1"),
    (r"my intention was to reduce the amount of time i spent", "i intended to spend less time"),
    (r"our intention was to reduce the amount of time we spent", "we intended to spend less time"),
    (r"every other (day|week|month|year)", r"every two \1s"),
    (r"a single (?=(?:second|minute|hour|day|morning|afternoon|evening|night|week|month|year)\b)", "one "),
    (r"a dozen", "twelve"),
    (r"(?:a (?:huge|tremendous)|an enormous) amount of", "a huge amount of"),
    (r"apiece|per person", "each"),
    (r"at (?:a )?minimum|a minimum of|no fewer than", "at least"),
    (r"at (?:a )?maximum|a maximum of|no more than", "at most"),
    (r"on (?=\w+ (?:mornings|evenings|nights|days) a (?:week|month|year)\b)", ""),
    (r"(?:about|around|approximately|roughly) (?=\d|\w+ (?:times|seconds?|minutes?|hours?|days?|weeks?|months?|years?|"
     r"miles?|metres?|kilometres?|dollars?|pounds?|yuan|euros?)\b)", "roughly "),
    (r"almost", "nearly"),
    (r"(?:a little(?: bit)?|a bit) (?=(?:more|less|too|farther|further|\w+er|\w+ed)\b)", "slightly "),
    (r"mainly|largely|primarily|to a large extent", "mostly"),
    (r"the (?:main|primary) (?:occasion on which|time) (i|we|they|you) "
     r"((?:(?!only |if |not |or |and |but )\w+ ){1,6})is when", r"\1 mostly \2when"),
    (r"especially", "particularly"),
    (r"definitely|undoubtedly", "certainly"),
    (r"really", "very"),
    (r"(?<!would )rather (?!(?:than|not)\b)", "quite "),
    (r"much (?=(?:more|less|further|farther|\w+er)\b)", "considerably "),
    (r"(?<=would )be inclined to", "tend to"),
    (r"(?:am|are|is) able to", "can"),
    (r"kids", "children"),
    (r"more important|of greater importance", "more important"),
    (r"essential|necessary", "necessary"),
    (r"permitted", "allowed"),
    (r"mum|mom", "mother"),
    (r"dad", "father"),
    (r"except when", "unless"),
    (r"except in (?=(?:heavy|light) (?:rain|snow)\b)", "unless "),
    (r"provided that (?=(?:i|we|you|they|he|she)\b)", "if "),
    (r"underneath", "under"),
    (r"just under|slightly less than", "just under"),
    (r"not (?:running )?as (?:often|frequently)", "less frequent"),
    (r"^from what (i|we|they|you) have (heard|seen|read)", r"\1 have \2"),
    (r"^it was ([a-z ]{2,36}?) who (?=(?:first )?(?:[a-z]+ed|took|went|sent|gave|told|helped)\b)", r"\1 "),
    (r"one of the (\w{3,})s (?=(?:near|by|next to|towards|at)\b)", r"a \1 "),
    (r"(i|we|you|they) (?:am|are) (nearly |already |just )?done (?=\w+ing\b)", r"\1 have \2finished "),
    (r"would not mind (?=\w+ing\b)|would be (?:ok|fine) with (?=\w+ing\b)", "would accept "),
    (r"would only (\w+) ((?:a|the|this|that) \w+) if", r"would not \1 \2 unless"),
    (r"^i (still )?have ((?:(?!and |or |but |with )\w+ ){1,8})in my possession$", r"i \1have \2"),
    (r"i (have|had) ((?:more |some |enough )?time) at my disposal", r"i \1 \2"),
    (r"we (have|had) ((?:more |some |enough )?time) at our disposal", r"we \1 \2"),
    (r"made a suggestion about (?=[a-z]+ing\b)", "suggested "),
    (r"(?:at|in) (?=(?:primary|secondary|high) school\b)", "in "),
    (r"there (was|is) (an? \w+) (?=\w+ing\b)", r"\2 \1 "),
    (r"did not have to|(?:was|were) not required to", "was optional"),
    (r"do not have to|does not have to|(?:is|are|am) not required to", "optional"),
    (r"optional pay anything(?= to | for |$)", "optional pay"),
    (r"(?:is|are|am) required to|(?:have|has) to", "must"),
    (r"due to|owing to|on account of", "because of"),
    (r"because there s no", "because there is no"),
    (r"in the absence of", "without"),
    (r"prior to", "before"),
    (r"(?:in )?(?:close )?proximity to|(?<=live )close to|(?<=lives )close to|(?<=located )close to", "near"),
    (r"the (?:largest|greatest) (?:amount|number) of", "the most"),
    (r"not (?:have |get )?enough|insufficient", "insufficient"),
    (r"^so (?=(?:we|i|they|he|she|it)\b)", "therefore "),
    (r"make use of", "use"),
    (r"principal reason|primary reason", "main reason"),
    (r"main reason for (?:doing so|this|doing this)", "main reason"),
    (r"obtained (?=permission\b|approval\b)", "got "),
    (r"^the main reason for my visits is", "the main reason i visit is"),
    (r"^the main reason for our visits is", "the main reason we visit is"),
    (r"took place", "happened"),
))
_NUMBERS = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|twenty|thirty|forty|fifty|sixty|"
    r"seventy|eighty|ninety|hundreds?|thousands?|millions?|billions?|dozens?|half|quarter|double|twice|once|thrice|first|"
    r"third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|next|alternate|minimum|maximum|least|most|nearly|"
    r"over|under|roughly|around|approximately|exactly|only|just|more|less|fewer|every|each|all|both|either|neither|none|"
    r"such a (?:small|large) amount that|so much that|increase[ds]?|decrease[ds]?|reduction|decline[ds]?|shorter|longer|"
    r"few|little|several|many|huge amount of|everyone|everybody|everything|everywhere|anyone|anybody|anything|anywhere|"
    r"free|fee|seconds?|minutes?|hours?|days?|nights?|mornings?|afternoons?|evenings?|weeks?|months?|"
    r"years?|weekends?|weekdays?|metres?|miles?|kilometres?|dollars?|pounds?|yuan|euros?|percent|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)days?|january|february|march|april|june|july|august|september|october|"
    r"november|december|yesterday|today|tomorrow|ago|already|still|yet|now|soon|late|early|earlier|later|before|after|until|"
    r"always|usually|often|sometimes|occasionally|rarely|hardly|ever|never|regularly|mostly)\b"
)
_SCOPE = re.compile(
    r"\b(?:yes|no|not|nothing|nobody|without|even if|if|unless|as long as|provided(?! me| us| him| her| them| with)|"
    r"instead|rather than|despite|although|because|"
    r"therefore|prefer|tend to|inclined|inclination|used to|required to|be able to|keep(?:s)?(?= \w+ing\b)|"
    r"must|should|shall|will|would|can|could|might|may|maybe|perhaps|"
    r"(?:choos(?:es?|ing)|chose|chosen|opt(?:s|ed|ing)?|choice|need(?:s|ed)?)(?= (?:not )?to )|"
    r"probably|possibly|certainly|likely|unlikely|sure|unsure|hesitate|reluctant|cautious|keen|accept|"
    r"older|younger|young|old|slightly|quite|very|extremely|completely|considerably|partly|particularly|significantly|"
    r"strongly|strong|weak|deep|slight|faint|somewhat|fairly|pretty|kind of|sort of|a (?:little )?bit|"
    r"enough|insufficient|necessary|had to|allowed|permission|optional|at most|at least|"
    r"heard|seen|noticed|suspect|doubt|guess|assume|suppose|expect|expected|expecting|hope|hoping|apparently|reportedly|"
    r"certain|uncertain|think|believe|love|hate|willing|unwilling|intend|want|wish|seem|seems|"
    r"oppose[ds]?|opposing|against|in favou?r of|support(?:s|ed|ing)?)\b"
)
_PEOPLE = re.compile(
    r"\b(?:i|we|they|he|she|you|our|us|your|his|her|their|my|me|him|them|"
    r"(?:grand)?(?:mother|father|parents?|children|child|daughter|son)|sisters?|brothers?|friends?|cousins?|"
    r"uncles?|aunts?|nieces?|nephews?|wife|husband|partner|neighbours?|colleagues?|"
    r"myself|ourselves|yourself|yourselves|herself|himself|themselves)\b"
)
_VALUES = re.compile(r"[$£€¥%]|[+-]?\d+(?:[.,:/]\d+)*(?:\s*[ap]\.?m\.?)?", re.I)
_COUNTED_SET = re.compile(
    r"\b((two|three|four|five|six|seven|eight|nine|ten) (?:\w+ )?\w+s (?:and|but)) "
    r"(i|we|they|you|he|she) ((?:only |just )?\w+ one) of the \2(?= for |[.,!?]|$)", re.I
)
_LINKS = re.compile(r"\b(from|for|with|to|by|near|behind|in|on|under|at|beside|above|through|within|outside|inside) "
                    r"(?:(?:my|the|his|her|our|your|their|a|an) )?(\w+)\b")
_PLACE = re.compile(r"\b(?!in the mood (?:for|to)\b)(?:on|in|at|by|near|behind|outside|inside) "
                    r"(?:the|my|our|their) \w+\b")
_CONTENT = set(("a an the is was were are am be to of it that which this those so but for as with in by from at on and or do "
                "does did however though only also therefore insufficient optional").split())

# Unlike _EQUIVALENTS these are cues for the local model, not proof of
# equivalence. A change of grammatical subject or aspect needs more evidence.
_CUES = tuple((re.compile(rf"\b(?:{phrase})\b"), word) for phrase, word in (
    (r"to the best of my knowledge|as far as i know", "i know"),
    (r"i reckon|my impression is|in my opinion", "i think"),
    (r"was not aware|did not know", "did not know"),
    (r"my preference is for", "i prefer"),
    (r"have a definite preference for", "certainly prefer"),
    (r"wish to", "want to"),
    (r"not far from", "near"),
    (r"not too keen", "not very keen"),
    (r"would not be opposed to", "would accept"),
    (r"be in favou?r of", "support"),
    # Negation can move from a noun to its verb. Keep the attitude
    # itself and the action for which permission was given (see _DETAILS).
    (r"have no (?:particular )?objections? to", "do not mind"),
    (r"has no (?:particular )?objections? to", "does not mind"),
    (r"had no (?:particular )?objections? to", "did not mind"),
    (r"given permission to", "allowed to"),
    (r"any one person", "anyone"),
    # Focus and quantity are different uses of "one". An explicit
    # restriction on a past result still needs both "only" and "one".
    (r"the one who", "the person who"),
    (r"^((?:yes|no|yeah) )although", r"\1but"),
    (r"the (\w+ (?:i|we|you|they) (?:received|got|saw|heard)) was limited to a single", r"the only \1 was one"),
    (r"the first time|my first experience of", "first"),
    (r"my intention was to|i intended to", "i wanted to"),
    (r"there appears to|there seems to|appears to|seems to", "seems to"),
    (r"till", "until"),
    (r"currently|right now", "now"),
    # A temporal introduction. Don't erase ordering in "at first light"
    # or "at the beginning of the year".
    (r"^(?:in the beginning|initially|at first) (?=(?:i|we|they|he|she|it|there) )", "initially "),
    (r"spotted", "noticed"),
    (r"a great deal", "a lot"),
    (r"such a small amount that", "so little that"),
    (r"such a large amount that", "so much that"),
    (r"the opportunity", "the chance"),
    (r"got the (most|least) enjoyment out of$", r"enjoyed the \1"),
    (r"after closing time(?= but | and |$)", "after closing"),
    (r"(he|she) shut (?=the (?:shop|store|cafe|market)\b)", r"\1 closed "),
    (r"the following (?=morning|afternoon|evening|night|day|week|month|year)", "the next "),
    (r"a (?=(?:large|small|big|old|new) \w+ (?:by|with|for)\b)", "one "),
    (r"approximately|around (?=(?:noon|midday|midnight)\b)", "roughly "),
    (r"(?:a )?gradual (?:decrease|reduction) in|gradually decreased", "gradual decline"),
    (r"(?:a )?considerable reduction in the length of|considerably shorter", "considerably shorter"),
    (r"(?:a )?decrease in|(?:a )?reduction in|fewer", "less"),
    (r"whether or not", "whether"),
    (r"went round", "went around"),
    (r"the ease with which you can", "how easy it is to"),
    (r"how long it takes|the time it takes", "time required"),
    (r"the (?:activity|thing|experience|event|person|place) i would like to talk about is", "i would like to talk about"),
))
_DETAILS = re.compile(
    r"\b(?:exactly|even|family|close to|good|great|terrible|impossible|barely|entirely|better|worse|adult|adults|"
    r"(?:run|jog|swim|walk)(?= (?:before|after|every|each|once|twice)\b)|"
    r"lent|loan|lend|borrow|borrowed|gave|donated|offered|asked|agreed|insist|seem|know|want|wanted|wish|"
    r"hearsay|appears|apparently|formerly|previously|seemed|plans|intend|intended|gradual|"
    r"(?:do|does|did) not mind|allowed to \w+)\b"
)


def _clause_order(text: str) -> str:
    """Align a fronted modifier with its trailing form. Keep cause and effect ordered."""
    text = text.lower().replace("’", "'").strip(".!? ")
    # Only move a single delimited clause. Multiple conditions can have
    # different scope, and "even if" and "only if" must keep their modifiers.
    parts = text.split(", ")
    if len(parts) != 2:
        return text
    left, right = parts
    if re.match(r"^(?:if|unless|before|after|when|by the time|although|because)\b", left):
        if not re.search(r"\b(?:if|unless|before|after|when|although|because|only|even|not)\b", right):
            return right + " " + left
    if right.startswith("so ") and not re.search(r"\b(?:if|unless|because|so)\b", left):
        return right[3:] + " because " + left
    return text


def _normal(text: str) -> str:
    # Coordinate the same subject consistently with or without a comma.
    text = re.sub(r",(?= and then (?:I|we)\b)", "", text, flags=re.I)
    text = _clause_order(spoken_predicates(text))
    # Expand unambiguous contractions before comparing tense and negation.
    text = re.sub(r"\b(\w+)'ll\b", r"\1 will", text)
    text = re.sub(r"\b(you|we|they)'(re|ve)\b", lambda m: m[1] + (" are" if m[2] == "re" else " have"), text)
    text = re.sub(r"\b(i|we|you|he|she|they|it)'d (?=(?:already |just |never |always )?(\w+)\b)",
                  lambda m: m[1] + (" had " if m[2].endswith("ed") or m[2] in {"had", "been"} or m[2] in VERB_ROOTS
                                    else " would "), text)
    words = normalize_spoken_text_for_similarity(text).replace("cannot", "can not")
    if re.search(r"\b(?:sort|group|arrange|categorise|classify|organise)\b", words):
        words = words.replace(" according to ", " by ")
    words = re.sub(r"\b(unless|if|when) it is (rain|snow)ing (heavily|lightly)\b",
                   lambda m: f"{m[1]} {'heavy' if m[3] == 'heavily' else 'light'} {m[2]}", words)
    for pattern, term in _EQUIVALENTS:
        words = pattern.sub(term, words)
    # A stative absence in a present-tense explanation. Never move it to
    # another time (was no / will be no) or drop the negative.
    if not re.search(r"\b(?:was|were|had|would have|will|yesterday|tomorrow|last|next)\b", words):
        words = re.sub(r"\bbecause of the absence of (?:a|an) ", "because there is no ", words)
    # "two tickets ... one of the two" still means one out of two.
    # Keep the antecedent and subset amounts. Never drop a different
    # count or a following noun, such as "one of the two buses".
    words = _COUNTED_SET.sub(r"\1 \3 \4", words)
    return " ".join(words.split())


def _names(text: str) -> list[str]:
    # Internal capitals and non-Latin words should not disappear when tokenising English.
    return re.findall(r"[^\W\d_a-zA-Z]+|(?<!^)\b[A-Z][a-z]+(?:[A-Z]\w*)?\b|\b[A-Z]{2,}\b", text)


def _tense(words: list[str]) -> tuple:
    """Check finite verbs, not the suffixes of adjectives and passive participles."""
    past = perfect = ongoing = 0
    for i, word in enumerate(words):
        if word in {"was", "were", "did", "had"}:
            past += 1
            continue
        previous = next((w for w in reversed(words[max(0, i-3):i]) if w not in
                         {"not", "already", "recently", "just", "never", "always", "quite", "very", "mostly", "now"}
                         and not w.endswith("ly")), "")
        if previous in {"is", "am", "are", "was", "were", "been", "be", "being"}:
            # In "my job was helping", the verb names the job.
            ongoing += word.endswith("ing") and not (i >= 2 and words[i-2] in {
                "job", "role", "responsibility", "responsibilities", "task"
            })
        elif (word in VERB_ROOTS and word != "goes") or (len(word) > 3 and word.endswith("ed") and not word.endswith("eed")):
            if previous in {"have", "has", "had"}:
                perfect += 1
            else:
                past += 1
    return past, perfect, ongoing


def _order(left: str, right: str, *, rephrased: bool = False) -> bool:
    # The bag of words in "X because Y" and "Y because X" can be identical.
    a, b = left.split(), right.split()
    old_tense, new_tense = _tense(a), _tense(b)
    if rephrased:
        old_tense, new_tense = tuple(map(bool, old_tense)), tuple(map(bool, new_tense))
    if old_tense != new_tense:
        return False
    # A past narrative can contain a fact that is still true today.
    # Do not backshift "there are" solely because the first verb was past.
    existential = r"\bthere (is|are|was|were)\b"
    x, y = re.findall(existential, left), re.findall(existential, right)
    if x and y and x != y:
        return False
    shared = (set(a) & set(b)) - _CONTENT
    important = {word for word in shared if a.count(word) == b.count(word) == 1}
    if rephrased:
        # Speaker order and ownership are separately checked in _same_claim.
        important -= {"i", "me", "we", "us", "my", "our", "you", "they", "he", "she", "which", "where"}
        if not re.search(r"\b(?:not|if|unless|because|before|after|until|when|than|but|or)\b", left + " " + right):
            important -= {"now", "then", "seems", "have", "has", "would", "gradual"}
    # An unchanged time adjunct may move as a unit inside a single claim.
    # Never move it across two claims, alternatives or a condition.
    boundary = r"\b(?:but|and|or|if|unless|although|because|before|after|until|when|than|not)\b"
    if not re.search(boundary, left + " " + right):
        important.difference_update({"then", "now"})
        adjunct = (r"\b(?:on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
                   r"(?:just )?(?:under |over |nearly |roughly )?(?:an?|one|two|three|\d+) (?:hours?|minutes?|days?))\b")
        times = re.findall(adjunct, left)
        if len(times) == 1 and times == re.findall(adjunct, right):
            important.difference_update(times[0].split())
    # A comparative can precede or follow the item it describes. Keep
    # both compared items on their original sides of "than".
    if "than" in important:
        important -= {word for word in important if word.endswith("er") and
                      a.index(word) < a.index("than") and b.index(word) < b.index("than")
                      and not _PEOPLE.fullmatch(word)}
    if [w for w in a if w in important] != [w for w in b if w in important]:
        return False
    if any(p != q and x == y for p, x in _LINKS.findall(left) for q, y in _LINKS.findall(right)
           if x in important):
        return False
    # A duplicated noun in a later clause must not mask a changed origin.
    origins = r"(?<!different )\bfrom (?:the |my |his |her |our |their )?(\w+)\b"
    if re.findall(origins, left) != re.findall(origins, right):
        return False
    # Do not let a different inflection of the same verb change its tense.
    for old, new in ((a, b), (b, a)):
        for past in set(old) - set(new):
            root = VERB_ROOTS.get(past)
            if root and root in new and root not in old:
                return False
            if past.endswith("ed") and any(v in new and v not in old for v in (past[:-1], past[:-2])):
                return False
    return True


def _participants(text: str) -> list[str]:
    actors = {"me": "i", "us": "we", "him": "he", "them": "they"}
    return [actors.get(w, w) for w in _PEOPLE.findall(text)]


def _same_participants(a: str, b: str) -> bool:
    actual, proposed = _participants(a), _participants(b)
    if actual == proposed:
        return True
    # "I stop before I ride home" -> "I stop before riding home".
    # Permit ellipsis only with one unambiguous speaker.
    if (set(actual) == set(proposed) in ({"i"}, {"we"}) and len(actual) == len(proposed) + 1
            and re.search(r"\b(?:before|after|while) \w+ing\b", b)):
        return True
    # "My first attempt ..." can become "I first tried ...". Do not
    # identify "my" and "I" in sentences that could transfer ownership.
    for owner, speaker in (("my", "i"), ("our", "we")):
        if actual == [owner] and proposed == [speaker] and re.search(
            rf"\b{owner} (?:first |last )?(?:visit|visits|attempt|plan|task|choice|preference|intention)\b", a
        ):
            return True
        if (actual == [speaker] and proposed == [owner] and re.search(rf"\bthe time {speaker} spend \w+ing\b", a)
                and not re.search(r"\b(?:for|with|to|from|by|on|at|in) " + owner + r"\b", b)):
            return True
    return False


def _metric_as_subject(text: str) -> str:
    """Compare a change in a measurement with its verbal form.

    Move the complete measurement, including its object. Require an
    exact match of the remaining sentence before checking both directions.
    """
    text = re.sub(r"\bappears to have\b", "seems to have", text)
    text = re.sub(r"\bthere (seems to have|has|had) been a gradual (decrease|reduction|increase) in "
                  r"(the (?:number|amount|price|cost|length|size|rate) of (?:\w+ ){0,8}\w+)$",
                  lambda m: f"{m[3]} {m[1]} gradually " + ("increased" if m[2] == "increase" else "decreased"), text)
    text = re.sub(r"\bthere (has|had) been a considerable (reduction|increase) in the length of "
                  r"((?:my|our|his|her|their|your|the|an?) (?:\w+ ){0,3}?\w+)"
                  r"(?= (?:although|because|but|while|when|by the time) |$)",
                  lambda m: f"{m[3]} {m[1]} got considerably " + ("longer" if m[2] == "increase" else "shorter"), text)
    text = re.sub(r"\b(?:gotten|got|become) (?:a lot|considerably) (longer|shorter)\b", r"got considerably \1", text)
    text = re.sub(r"\bby the time of (my|our|their|his|her|your) (arrival|departure)\b",
                  lambda m: "by the time " + {"my": "i", "our": "we", "their": "they", "his": "he",
                                              "her": "she", "your": "you"}[m[1]]
                  + (" arrived" if m[2] == "arrival" else " left"), text)
    return re.sub(r"\bentirely\b", "completely", text)


_INTENT = re.compile(r"\b(?:(?:plan(?:s|ned|ning)?|decid(?:e[sd]?|ing)|tr(?:y|ies|ied|ying)|"
                     r"attempt(?:s|ed|ing)?) (?:not )?to |"
                     r"(?:have|has|had) (?:the|a|an) (?:chance|opportunity|ability|intention|desire) to )")


def _same_spoken_frame(left: str, right: str) -> bool:
    """Match a whole construction before the strict bidirectional check.

    Only one frame may change. The rest of the sentence must still match,
    including the alternatives, action, participants and any restrictions.
    """
    # A scheduling request by phone can contract two light verbs at once.
    # Keep the recipient, channel, modality and any conditions unchanged.
    appointment = re.sub(r"\bmake an appointment\b", "book an appointment", left, count=1)
    if appointment != left and right in {
        appointment,
        re.sub(r"\bmake a phone call\b", "call", appointment, count=1),
    }:
        return True
    # A universal object may be expressed as one word. Keep its
    # restriction verbatim and avoid a plural subject or quantified people.
    universal = re.sub(r"\b(fits?|holds?|contains?|includes?|keeps?|kept|carr(?:y|ies|ied)|packed|bought|found|got) all the things "
                       r"(?=(?:that )?(?:i|we|they|you) (?:need|want|bought|packed|ordered|left|brought)\b)",
                       r"\1 everything ", left)
    if universal != left and right == universal:
        return True
    # Preserve the force of an obligation and the person responsible.
    # "It isn't necessary" and "must not" must never share this path.
    duty = re.fullmatch(r"it is necessary for (everyone|everybody|people|children|parents|students|"
                        r"teachers|adults|drivers|workers|employees|residents) to (.+)", left)
    if duty:
        verb = "needs" if duty[1] in {"everyone", "everybody"} else "need"
        return right == f"{duty[1]} {verb} to {duty[2]}"

    # A frequency or habitual marker can move around a light verb. Only
    # compare the same activity and object, with all other words intact.
    usage = re.sub(r"\b(do|does|did) not make much use of (it|them)\b", r"\1 not use \2 much", left)
    if usage != left and right == usage:
        return True
    activity = re.sub(r"\b(used to|did not use to|usually|often|sometimes|always|never) "
                      r"(?:go for|take) a (run|jog|swim|walk)(?= (?:before|after|every|each|once|twice)\b)",
                      r"\1 \2", left)
    if activity != left and right == activity:
        return True
    # Looking up the time does not imply opening an app, a message or
    # the device itself. Require the same owner and explicit purpose.
    clock = re.sub(r"\bopen (my|our|their|your) (phone|mobile) to (?:see|check) what time it is\b",
                   lambda match: match[0].replace("open ", "check ", 1), left)
    if clock != left and right == clock:
        return True
    # Retain the speaker's stance even when the preamble repeats it.
    if left.startswith("in my opinion i think "):
        claim = left.removeprefix("in my opinion i think ")
        return (right == "i think " + claim or
                (right == "in my opinion " + claim and re.match(
                    r"^(?:i|we|you|they|he|she|it|there|the|a|an|my|our|people) ", claim) is not None))
    if re.match(r"^(?:yes |yeah |well )?i (?:still )?have (?:it|them) in my possession(?: but | and |$)", left):
        return right == left.replace(" in my possession", "", 1)
    # A hypothetical suggestion can repeat the same modal in the
    # linking verb. Never remove the modal from the proposed action.
    help_frame = re.fullmatch(r"((?:i think |we think )?)one thing that (would|could) be helpful "
                              r"(?:for|to) ([a-z]+) \2 be (\w+ing .+)", left)
    if help_frame:
        speaker, modal, group, action = help_frame.groups()
        if group == "people" or group.endswith("s"):
            if right == f"{speaker}{group} {modal} benefit from {action}":
                return True
            # Resolve "they" only in an immediately attached relative
            # clause. The beneficiaries must do the same activity.
            place = re.fullmatch(r"having ((?:a|an|the) (?:[a-z]+ ){0,2}[a-z]+) where they (could .+)", action)
            if place and right in {
                f"{speaker}{place[1]} where {group} {place[2]} {modal} be helpful",
                f"{speaker}one helpful thing for {group} {modal} be {action.removeprefix('having ')}",
            }:
                return True
        return right in {f"{speaker}one thing that {modal} help {group} is {action}",
                         f"{speaker}one helpful thing for {group} {modal} be {action}"}
    # A comparison of how the speaker feels, not a claim about where
    # someone belongs or another person's judgement of the speaker.
    feeling = re.fullmatch(r"(.*\b(?:made|makes) me feel )((?:a lot |considerably )?)(more|less) "
                           r"like a person who (?:did|does) not belong there", left)
    if feeling:
        degrees = ("a lot ", "considerably ") if feeling[2] else ("",)
        return any(right == f"{feeling[1]}{degree}{feeling[3]} like an outsider" for degree in degrees)
    # "Arrive" may refer to the destination in a repeated travel time
    # comparison. Do not elide it on first mention or change the duration.
    if left.count(" to get there") == 2 and left.endswith(" to get there"):
        duration = r"\b(?:seconds?|minutes?|hours?|days?) to get there\b"
        if len(re.findall(duration, left)) == 2 and right == left.removesuffix("get there") + "arrive":
            return True
    # "How many" can name a measurement without claiming that the
    # quantity is large. Check the group and activity as well as the
    # direction, degree and uncertainty of the change.
    number = re.fullmatch(r"(.*?)\bthere (would|could|might|will) be (much|any) (?:of a )?difference "
                          r"in the number of (people|[a-z]+s) ([a-z]+ing)( .*)?", left)
    if number:
        start, modal, degree, group, action, rest = number.groups()
        verb = gerund_base(action)
        actual = f"{start}it {modal} make {degree} difference to how many {group} "
        return bool(verb and right == actual + verb + (rest or ""))

    # A habitual action and its simultaneous activity have the same
    # subject. A different actor or a change of frequency is not an ellipsis.
    time = re.fullmatch(r"the time when (i|we) ((?:usually|often|always) (?:\w+ ){1,6})"
                        r"is when \1 (am|are) (\w+ing .+)", left)
    if (time and (time[1] == "i") == (time[3] == "am")
            and not re.search(r"\b(?:not|or|and|but|if|when|unless)\b", time[2])):
        return right == f"{time[1]} {time[2]}while {time[4]}"

    # "Choose X over Y" expresses preference. Elsewhere "over" can mark
    # a lower bound, so never remove it from the quantity check globally.
    if " in preference to " in left:
        choice = re.sub(
            r"\b((?:choose|chooses|chose|chosen|choosing)(?: (?:it|them|this|that|the \w+))?)"
            r" in preference to (?=(?:the|this|that|these|those|my|our|your) \w+)",
            r"\1 over ", left, count=1,
        )
        if choice != left and choice == right:
            return True

    # A request for permission must remain a request by the same person.
    # "We could ..." on its own would imply permission had been granted.
    request = re.fullmatch(r"((i|we) (?:approached|contacted|wrote to) [\w ]{1,64})"
                           r" with a request for permission to (.+)", left)
    if request and not re.search(r"\b(?:but|and|if|not|or|unless|without)\b", request[1]):
        return right == f"{request[1]} and asked if {request[2]} could {request[3]}"

    # Keep a desire distinct from actually carrying out the action.
    cause = re.fullmatch(r"the thing that made (me|us) want to ((?:\w+ ){1,8})was that (.+)", left)
    if cause and not re.search(r"\b(?:and|if|that|because|but|not|or|when|unless|was)\b", cause[2]):
        speaker = "i" if cause[1] == "me" else "we"
        return right == f"{speaker} wanted to {cause[2]}because {cause[3]}"
    return False


def _same_claim(left: str, right: str, *, close: bool) -> bool:
    """Extra guard for structural changes before requiring very strong two-way support."""
    if _same_spoken_frame(left, right) or same_reference(left, right):
        return True
    if "been a gradual " in left or "been a considerable " in left:
        if _metric_as_subject(left) == _metric_as_subject(right):
            return True

    def cues(text):
        for pattern, term in _CUES:
            text = pattern.sub(term, text)
        # Keep a personal evaluation distinct from a beneficiary ("paid
        # for me"). Only move an explicit viewpoint on a single opinion.
        if re.fullmatch(r"for (me|us) [\w ]{1,60} (?:is|was|would be) (?:good|great|ideal|enough|fine|perfect)", text):
            text = re.sub(r"^for (me|us) (.*)$", r"\2 for \1", text)
        return " ".join(text.split())

    a, b = cues(left), cues(right)
    # Removing a focus phrase must not change who did the action.
    for person in re.findall(r"\b(\w+) (?:is|was) the one who\b", left):
        if person not in b.split():
            return False
    # An instrument can move behind its object ("use my phone to take
    # photos" -> "take photos on my phone"). Match the entire action,
    # object, owner and remaining context, not a bag of shared nouns.
    tool = re.fullmatch(r"(.+ )use ((?:my|our|their|the) (?:phone|tablet|laptop|computer|camera|app|device)) "
                        r"(to|for) (\w+) (.+)", a)
    if tool:
        subject, instrument, link, action, rest = tool.groups()
        verb = b.removeprefix(subject).partition(" ")[0]
        if (link == "to" and action == verb
                or link == "for" and action in {verb + "ing", verb.removesuffix("e") + "ing"}):
            match = re.fullmatch(rf"{re.escape(subject + verb)} (.+?) (?:on|with|using) {re.escape(instrument)}( .*)?", b)
            if match and match[1] + (match[2] or "") == rest and not re.search(r"\b(?:or|but|and|not|if|unless)\b", rest):
                return True
    # One swapped word might be a changed fact. A cue elsewhere in
    # the sentence must not license the swap.
    if close and a != b:
        return False
    if any(p.findall(a) != p.findall(b) for p in (_NUMBERS, _SCOPE, _DETAILS)):
        return False
    if not _order(a, b, rephrased=True):
        return False
    # Possessives in nominalisations can become subjects. Match the
    # people in sequence and protect prepositional ownership explicitly.
    def actors(text):
        owners = {"my": "i", "our": "we", "their": "they", "your": "you", "his": "he", "her": "she"}
        return [actor for actor, _ in groupby(owners.get(w, w) for w in _participants(text))]

    ownership = r"\b(?:with|for|from|by|at|in|on|under|near|behind) (?:my|our|their|his|her|your) \w+\b"
    return actors(a) == actors(b) and re.findall(ownership, a) == re.findall(ownership, b)


def _isolated_change(a: str, b: str) -> bool:
    """A longer edit elsewhere can hide a single swapped object or negated action."""
    # A deleted qualifier and an unrelated word swap are two edits, even
    # though most of the sentence is identical. Check explicit equivalences
    # in _same_claim so "short, brief walks" cannot become "brief talks".
    # Articles can move within a noun phrase ("the people living nearby"
    # vs "local people"), so only flag a separate content-word swap here.
    x, y = a.split(), b.split()
    # Inflections elsewhere must not camouflage a one-word substitution
    # or a swap of two actions. Use stems to detect a risk, never to
    # establish equivalence. Explicitly verified paraphrases still apply.
    if len(x) == len(y):
        edits = [(u, v) for u, v in zip(x, y) if u != v]
        if len(edits) > 1:
            roots = [(content_roots([u]), content_roots([v])) for u, v in edits]
            changed = [(u, v) for u, v in roots if u != v]
            if (len(changed) == 1 and all(changed[0])
                    or len(changed) == 2 and all(changed[0]) and changed[0] == changed[1][::-1]):
                return True
    if 0 < len(x) - len(y) <= 3 and len(x) <= 256:
        edits = [e for e in SequenceMatcher(None, x, y, autojunk=False).get_opcodes() if e[0] != "equal"]
        if (len(edits) == 2 and any(op == "delete" for op, *_ in edits)
                and any(op == "replace" and j - i == end - start == 1
                        and x[i] not in _CONTENT and y[start] not in _CONTENT
                        for op, i, j, start, end in edits)):
            return True
    # Compare aligned clauses after reducing spoken frames. For example
    # "we didn't open" still needs checking when "the reason ... was"
    # disappeared earlier in the sentence.
    left, right = (re.split(r"\b(?:because|unless|if|although|but|while)\b", s) for s in (a, b))
    if len(left) != len(right):
        return False
    for old, new in zip(left, right):
        x, y = old.split(), new.split()
        if len(x) == len(y) and x != y:
            changed = [i for i, pair in enumerate(zip(x, y)) if pair[0] != pair[1]]
            if len(changed) == 1 and changed[0] and x[changed[0] - 1] in {"not", "a", "an", "the", "my", "our"}:
                return True
    return False


def _feelings(text: str) -> list[str]:
    # "A feeling of calmness" can become "a sense of calm". Compare
    # the object of the feeling even when most of the reply is identical.
    return [m.removesuffix("ness") for m in re.findall(r"\b(?:feeling|sense) of (\w+)", text)]


_LOCATION = re.compile(r"\b((?:in|on|under|beside|behind|at) (?:a|the|my|our) "
                       r"(?:seat|bench|desk|shelf|table|counter|row)) (?:near|towards?) the "
                       r"(front|back|middle|end) of\b")


def _strong_support(before: str, after: str) -> float:
    confidence = min(entailment(before, after) or (0.,))
    return confidence if confidence >= .985 else 0.


def _support(before: str, after: str, *, previous: str = "") -> float:
    if before == after:
        return 1.
    if (not before or not after or _names(before) != _names(after)
            or _VALUES.findall(before) != _VALUES.findall(after)
            or changes_definite_number(before, after) or introduces_usage_error(before, after)):
        return 0.
    # "Personal" repeats "my". Normalise this redundant modifier before
    # comparing the two first-person hedges, keeping the confidence check.
    before = re.sub(r"^in my (?:own )?personal opinion, (?=i think )", "In my opinion, ", before, flags=re.I)
    a, b = _normal(before), _normal(after)
    if not a or not b:
        return 0.
    if changes_motion_or_emphasis(before, after):
        # A seat towards the back describes a position. Walking toward
        # the back describes a direction. Require the same object, area
        # and surrounding claim before considering a static reading.
        if (not _LOCATION.search(a) or not _LOCATION.search(b)
                or _LOCATION.sub(r"\1 near the \2 of", a) != _LOCATION.sub(r"\1 near the \2 of", b)):
            return 0.
        return _strong_support(before, after)
    if a == b:
        return 1.
    # A surviving clause can be perfectly fluent and still be incomplete.
    # Check both directions so adding an unrelated clause also fails.
    for longer, shorter in ((a, b), (b, a)):
        for link in re.finditer(r" (?:and|but|or|so|because|although) ", longer):
            if longer[:link.start()] == shorter or longer[link.end():] == shorter:
                return 0.
    # Deciding to act and doing it are different. Match the rest of the
    # claim so equivalent wording like "made up my mind" remains eligible.
    # Check each marker separately, including nested "plan to try to".
    if any(left[:m.start()] + left[m.end():] == right
           for left, right in ((a, b), (b, a)) for m in _INTENT.finditer(left)):
        return 0.
    # The chance to do something does not guarantee that it happens.
    # Only possession is at risk here. Giving someone the opportunity
    # can also be expressed as letting them do something.
    opportunity = r"\b(?:get|gets|got|have|has|had) (?:the|a|an) (?:chance|opportunity) to\b"
    if len(re.findall(opportunity, a)) != len(re.findall(opportunity, b)):
        return 0.
    if conflicting_shortening(before, after):
        return 0.
    # Order alone won't catch moving an understatement from the cost
    # to the quality of an item. Keep the modified word attached.
    degree = r"\b(?:a (?:little )?bit|slightly|somewhat) (?!of )(\w+)\b"
    if re.findall(degree, a) != re.findall(degree, b):
        return 0.
    # A hedge can change form without licensing another change to the
    # claim. Do not treat a quantity such as "a bit of advice" as degree.
    softer = r"\ba (?:little )?bit (?=(?:\w+(?:ful|less|ous|ive|able|ish)|slow|fast|cold|warm|noisy|quiet)\b)"
    if re.search(softer, a) and "slightly " in b:
        return _strong_support(before, after) if re.sub(softer, "slightly ", a, count=1) == b else 0.
    # Check the actual adverb before normalization ("really" and "very"
    # share a comparison key, but "I very enjoyed it" is ungrammatical).
    # Only move the intensifier across a single verb and its direct object.
    emphatic = re.sub(
        r"\b((?:I|we|you|they|he|she) )((?:enjoy(?:s|ed)?|love[sd]?|like[sd]?|appreciate[sd]?|miss(?:es|ed)?) "
        r"(?:it|them|(?:the|my|our|this|that) (?:(?!(?:and|or|but|if|when|to|not|that|who) )[a-z]+ ){0,2}[a-z]+))"
        r" very much(?=[.!]?$)", r"\1really \2", before, flags=re.I)
    if emphatic != before and emphatic == after:
        return _strong_support(before, after)
    action = action_alignment(a, b)
    if action is False:
        # A comma after a fronted time phrase can move only one side of
        # the comparison through _clause_order. Retry the exact action
        # alignment with that same phrase in its original position.
        intro = r"^((?:before|after) (?:the|my|our) [a-z]+),?(?= (?:i|we|he|she|they|you) )"
        left, right = (re.match(intro, s, re.I) for s in (before, after))
        if (left and right and left[1].lower() == right[1].lower()
                and left[0].endswith(",") != right[0].endswith(",")):
            same_order = (_normal(re.sub(intro, r"\1", s, flags=re.I)) for s in (before, after))
            action = action_alignment(*same_order) is True
    if action is not None:
        return _strong_support(before, after) if action else 0.
    feelings, revised_feelings = _feelings(a), _feelings(b)
    if feelings and revised_feelings and feelings != revised_feelings:
        return 0.
    # A repeated place may narrow the second claim. "I don't always
    # want a chat there" and "I don't always want a chat" differ even
    # when both replies begin by mentioning the same place.
    places = Counter(_PLACE.findall(a))
    if any(n > 1 for n in places.values()) and not same_reference(a, b):
        revised = Counter(_PLACE.findall(b))
        # A terminal "there" can refer back to one unambiguous place.
        place = next(iter(places))
        there = (places == {place: 2} and revised == {place: 1} and a.endswith(place)
                 and b.endswith(" there") and "there" not in a.split())
        if not there and any(n > 1 and revised[place] < n for place, n in places.items()):
            return 0.
    # Sharing a verb can also apply the first clause's emphasis to both
    # objects. "I really liked X and liked Y" differs from "I really liked X and Y".
    repeated = re.search(r"\b(i|we|they|you|he|she) (?:very|particularly|quite|mostly|only) "
                         r"(\w+) .{1,80} and \1 \2\b", a)
    if repeated and b.split().count(repeated[2]) < 2:
        return 0.
    common = (set(a.split()) & set(b.split())) - _CONTENT - {"i", "you", "we", "they", "he", "she"}
    if not common:
        return 0.
    # Require a real change of phrasing. Near-identical sentences with a
    # single substituted fact routinely earn very high entailment scores.
    close = (len(set(a.split()) ^ set(b.split())) < 3 and abs(len(before.split()) - len(after.split())) < 2
             or _isolated_change(a, b))
    aligned = (not close and all(p.findall(a) == p.findall(b) for p in (_NUMBERS, _SCOPE, _DETAILS))
               and _order(a, b) and _same_participants(a, b))
    if not aligned and not _same_claim(a, b, close=close):
        return 0.
    scores = entailment(before, after)
    if not scores or (not aligned and min(scores) < 0.985):
        return 0.
    # "It is a fresh smell" -> "It's fresh" can omit a noun introduced
    # immediately before. Resolve an ellipsis only with unchanged context,
    # strong forward evidence and the same pronoun. Never add the context
    # when a check on the facts failed or the new wording adds information.
    if (previous and aligned and scores[0] >= .985 and scores[1] < .95
            and b.startswith("it is ") and len(b) < len(a)
            and _references(before) == _references(after)):
        noun = re.match(r"it is an? (?:\w+ ){0,2}(\w{3,})(?= with | that | which |$)", a)
        if (noun and noun[1] not in b.split()
                and normalize_spoken_text_for_similarity(previous).split().count(noun[1]) == 1):
            resolved = re.sub(r"^it(?: is|['’]s) ", f"The {noun[1]} is ", after, flags=re.I)
            # Only supply the omitted head for comparison. Prepending the
            # whole previous sentence can inflate scores through overlap.
            if resolved != after:
                contextual = entailment(before, resolved)
                if contextual and min(contextual) >= .99:
                    return min(contextual)
    return min(scores)


def supported_style_edit(sentence: str, old: str, new: str) -> bool:
    """Check a rejected correction as optional wording, never as a fault.

    A long, unchanged context can hide a changed detail. Require a shared
    content word and strong support for both the isolated edit and its
    sentence. The final proposal still goes through the whole-answer gate.
    """
    if not (2 <= len(old.split()) <= 14 and 1 <= len(new.split()) <= 14):
        return False
    changed = sentence.replace(old, new)
    # A single verb such as "bought" can replace "made a purchase of".
    # Require an exact action match and two-way support for these pairs.
    action = action_alignment(_normal(sentence), _normal(changed))
    if action is not None:
        return action and _support(sentence, changed) >= .985
    if len(old.split()) < 3 or len(new.split()) < 2:
        return False
    if shorten_from_source(sentence, changed) == changed:
        return True
    # Some substitutions require their explicit purpose ("check my phone
    # to see what time it is"). The phrase alone is ambiguous. In this
    # case use a whole construction with an exact match on all other words.
    if _same_spoken_frame(_normal(sentence), _normal(changed)):
        return _support(sentence, changed) >= .985
    # Allow a descriptive frame to change, not its subject or modifiers.
    # A shared adjective alone would let "a strong feeling of calmness"
    # become "a strong sense of fear".
    def concepts(text):
        return [word.removesuffix("ness") for word in _normal(text).split()
                if word not in {"a", "an", "the", "of", "feeling", "sense", "feels", "feel"}]

    subject = concepts(old)
    return (bool(subject) and subject == concepts(new) and _support(old, new) >= .985
            and _support(sentence, changed) >= .985)


def active_use_suggestion(text: str, proposal: str) -> str | None:
    """Unpack a nominalisation only if the proposal confirms action and purpose.

    Preserve the original time and restriction, even if the proposal dropped
    them. Copy the complement from the learner, never from the model.
    """
    if re.search(r'[<>\[\]{}"“”]', text + proposal):
        return None
    match = re.search(r"(?:^|(?<=, )|(?<=but )|(?<=and ))(my|our) use of (it|them) is "
                      r"(now |currently )?(mostly|mainly|largely) (?:restricted|limited|confined) to "
                      r"(?=([a-z]+ [a-z]+)\b)", text, re.I)
    if not match or "my use of" in text[match.end():].casefold() or "our use of" in text[match.end():].casefold():
        return None
    actor = "I" if match[1].lower() == "my" else "we"
    if actor == "we" and not match.start():
        actor = "We"
    action = re.search(rf"\b{actor} (?:(?:currently|now) )?(?:mainly|mostly|largely) use {match[2]} (for|at) "
                       rf"{re.escape(match[5])}\b", proposal, re.I)
    if not action:
        return None
    if action[1].lower() == "at" and not re.search(r"\b(?:events|gatherings|meetings|parties|concerts)$", match[5], re.I):
        return None
    phrase = f"{actor} {match[3] or ''}mostly use {match[2]} {action[1].lower()} "
    return text[:match.start()] + phrase + text[match.end():]


def _keep_stance(before: str, after: str) -> str:
    """Restore explicit degree and opinion before checking the whole sentence."""
    # Keep the strength of a feeling at the original position. A later
    # meaning check still has to approve what the feeling is about.
    degree = re.match(r"(.*\ba )(strong|deep|slight|faint) (?:feeling|sense) of ", before)
    if degree and after.startswith((degree[1] + "sense of ", degree[1] + "feeling of ")):
        pos = len(degree[1])
        after = after[:pos] + degree[2] + " " + after[pos:]
    hedge = re.match(r"^(I|We)(?: would|['’]d) (be inclined to|tend to) (\w+ \w+ \w+)\b", before)
    if not hedge:
        return after
    opening = rf"^({hedge[1]}(?: would|['’]d) )(?={re.escape(hedge[3])}\b)"
    return re.sub(opening, rf"\1{hedge[2]} ", after)


def _keep_counted_subject(before: str, after: str) -> str:
    """Keep the original person in 'had two tickets but only used one'.

    A reduced second clause can silently change the actor. Restore the
    exact subject only between matching, unique anchors on both sides.
    The shortened reference must still be verified against the original.
    """
    matches = _COUNTED_SET.findall(before)
    if len(matches) != 1:
        return after
    prefix, _, subject, action = matches[0]
    short = rf"\b{re.escape(prefix)} {re.escape(action)}\b"
    return re.sub(short, f"{prefix} {subject} {action}", after) if len(re.findall(short, after)) == 1 else after


def quoted_simplification(answer: str, tip: str, shorter: str | None) -> str | None:
    """Use a quoted expression only to corroborate a learner-derived alternative."""
    quote = re.match(r'^(?:you could say|try saying|try) ["“]([^"”\n]{4,100})["”]', tip, re.I)
    if not quote:
        return None
    phrase = quote[1].strip(" .,!?")
    if len(phrase.split()) < 2 or phrase.casefold() in answer.casefold():
        return None
    if shorter and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", shorter, re.I):
        return shorter
    return active_use_suggestion(answer, phrase)


def _align(original: list[str], suggested: list[str]) -> list[tuple[str, str]]:
    """Align intact sentences on either side of a split or a merge.

    A shared anchor only identifies a pair to verify. Never copy the
    unmatched middle, even if it looks plausible in the full passage.
    """
    if len(original) == len(suggested):
        return list(zip(original, suggested))
    if min(len(original), len(suggested)) < 2:
        return []

    def anchors(sentence):
        return {word for word in normalize_spoken_text_for_similarity(sentence).split()
                if len(word) >= 4 and word not in _CONTENT}

    left, right = ([anchors(s) for s in group] for group in (original, suggested))
    shared = [[len(a & b) for b in right] for a in left]
    pairs = [(s, "") for s in original]
    previous = -1
    for i, matches in enumerate(shared):
        best = max(matches)
        if best < 2 or matches.count(best) > 1:
            continue
        j = matches.index(best)
        if j > previous and all(row[j] < best for k, row in enumerate(shared) if i != k):
            pairs[i] = original[i], suggested[j]
            previous = j
    return pairs


def _same_context(sentence: str, suggestion: str) -> bool:
    """A comma before a conjunction doesn't change which object was introduced."""
    return sentence == suggestion or re.sub(r", (?=but |and )", " ", sentence) == re.sub(
        r", (?=but |and )", " ", suggestion)


def recover_style(answer: str, proposal: str, fallback: str | None = None, *, source: str = "text") -> str | None:
    """Independently verify proposed sentences, keeping existing safe wording elsewhere."""
    if max(len(answer), len(proposal)) > 3000 or re.search(r'[<>\[\]{}"“”]', answer + proposal):
        return None
    original, suggested, safe = (re.split(r"(?<=[.!?])\s+(?=[A-Z])", text.strip())
                                 for text in (answer, proposal, fallback or answer))
    if max(len(original), len(suggested)) > 12:
        return None
    deadline = monotonic() + 1.5
    if len(original) == 2 and len(suggested) == 1:
        return collapsed_repeat(answer, proposal)
    aligned = _align(original, suggested)
    if not aligned:
        return None
    suggested = [_keep_counted_subject(a, _keep_stance(a, b)) for a, b in aligned]
    support = []
    rebuilt = set()
    for i, (a, b) in enumerate(zip(original, suggested)):
        if monotonic() >= deadline:
            support.append(0.)
            continue
        previous = original[i - 1] if i and _same_context(original[i - 1], suggested[i - 1]) else ""
        # Prefer a provable shortening to an ambiguous pronoun, even when
        # a model gives two sentences with different referents a high score.
        # Use the previous original only when we know it will be kept.
        context = previous
        if i and support[-1] < .85 and len(safe) == len(original) and safe[i - 1] == original[i - 1]:
            context = original[i - 1]
        shorter = shorten_from_source(a, b, context, source=source) if b and a != b else None
        if shorter and not introduces_usage_error(a, shorter):
            suggested[i] = shorter
            support.append(1.)
            rebuilt.add(i)
        else:
            support.append(_support(a, b, previous=previous))
    proposal = " ".join(suggested)
    pairs = list(zip(original, suggested))
    if min(support) >= 0.95:
        return proposal
    # One short elliptical sentence can be unclear by itself. A second
    # score in context may resolve it, never a mismatch of protected facts.
    if (2 <= len(pairs) <= 3 and min(support) >= 0.85 and sum(s < 0.95 for s in support) == 1
            and monotonic() < deadline and min(entailment(answer, proposal) or (0.,)) >= 0.95):
        return proposal
    if len(safe) != len(original):
        return None
    # The previously approved version may have moved a fact across a
    # sentence boundary. Equal sentence counts do not prove alignment.
    # Keep that whole alternative if we cannot verify its parts.
    if fallback and any(a != s and not (b == s and score >= 0.95)
                        and (monotonic() >= deadline or _support(a, s) < 0.95)
                        for (a, b), score, s in zip(pairs, support, safe)):
        return fallback
    # Keep the safer version at a join if we cannot resolve a new reference.
    # Never use an earlier rejected sentence as the antecedent for "it".
    for i, ((a, b), score) in enumerate(zip(pairs, support)):
        if score < 0.95 or safe[i] == b or wording_only(a, b):
            continue
        if i and _references(a) != _references(b) and safe[i - 1] != suggested[i - 1]:
            if i not in rebuilt or safe[i - 1] != original[i - 1]:
                continue
        safe[i] = b
    return " ".join(safe)


def _references(text: str) -> list[str]:
    # A complementiser and a cleft subject do not need an antecedent.
    text = re.sub(r"\b(?:informed|told|said|heard|think|suspect|believe|announced|on condition) that "
                  r"(?=(?:i|we|they|you|she|he|a|the)\b)", "", text.lower())
    text = re.sub(r"\bit(?: is| was|['’]s) (?=(?:the|my|his|her|our|their|your) (?:\w+ ){1,3}who\b)", "", text)
    words = re.findall(r"\b(?:they|he|she|their|them|her|him|it|there|that|this|these|those)\b", text)
    return [word for word, _ in groupby(words)]
