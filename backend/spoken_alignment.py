"""Compare a shortened reply with the learner's own words.

A shorter sentence can contain fewer time, quantity or speaker markers
without losing a fact. Resolve the specific repetition before comparing the
rest. Never remove those markers from the general fact checks.
"""

from __future__ import annotations

import re

from .feedback_morphology import IRREGULAR_ROOTS, SIMPLE_PAST, gerund_base, past_form


def _words(text: str) -> str:
    return " ".join(text.lower().replace("’", "'").strip(" .!").split())


def _initial(text: str) -> str:
    return text[:1].upper() + text[1:]


# These are *comparison* rules, not instructions to rewrite an answer on
# our own. Limit each one to its grammatical head. E.g. "short" and "brief"
# overlap for a conversation, but can describe different things in a story
# about a short man with a brief appearance.
_ON_FOOT = r"(there|home) (?:by walking|on foot)(?=$|[,.!;]| (?:when|if|after|before|and|but|because|with|every)\b)"
_TIME_NOUN = r"(?:amount|period|length) of time"
_LIGHT_FORMS = tuple((re.compile(rf"\b(?:{pattern})\b", re.I), forms) for pattern, *forms in (
    # Remove the wrapper, never the action, its timing or its modality.
    (r"the weather conditions(?=[,.!;]|$| (?:at|on|in|when|during)\b)", "the weather"),
    # A dative can also become the subject ("they didn't take long").
    # Leave alternative constructions to the independent actor checks.
    (r"(take|takes|took) a long time for (me|you|her|him|us|them) to (?=[a-z])",
     r"\1 \2 a long time to "),
    (r"((?:do|does|did)(?:n['’]t| not) take) a long time for (me|you|her|him|us|them) to (?=[a-z])",
     r"\1 \2 long to "),
))
# These reductions involve a degree, place, participant or another detail
# that could easily be lost. Only allow them with an exact surrounding match.
_REDUNDANT = tuple((re.compile(rf"\b(?:{pattern})\b", re.I), forms) for pattern, *forms in (
    (r"responsible for the task of (?=[a-z]+ing\b)", "responsible for "),
    (r"at a time when (?=(?:i|we|he|she|they|it|you) )", "when "),
    (r"^(this|that)(?: is|['’]s) something that (?=(?:can|could|might|may|will|would|should) )", r"\1 "),
    (r"((?:was|were|is|are|became|felt|looked) very) ([a-z]{3,}) and \2(?=[,.!;]|$)", r"\1 \2"),
    # Keep the named building. "Outside my office" can still mean
    # inside the building, so the reverse edit isn't generally sound.
    (r"indoors inside ((?:my|our|the|his|her|their) (?:apartment|flat|house|room|office|home|building))",
     r"inside \1"),
    # "Quite a while" expresses a long duration. A bare "a while"
    # leaves it unspecified. Keep degrees and comparisons otherwise.
    (r"quite a long (?:(?:amount|period|length) of )?time", "quite a while"),
    # The original subject, degree and the whole following activity stay
    # in place. "For a while" alone drops the degree.
    (r"(take|takes|took|taking|spend|spends|spent|spending|lasts?|lasted) a considerable amount of time"
     r"(?=[.,!;]|$| (?:[a-z]+ing|to|before|after|on|in|with)\b)", r"\1 quite a while"),
    # The price comparison must itself still identify a purchase.
    (r"(costs?(?: (?:me|you|us|them|him|her))? (?:more|less)) money "
     r"(?=than (?:buying|renting|hiring|paying|ordering|booking) )", r"\1 "),
    (r"a sufficient amount of (?=(?:time|money|space|room|food|water|sleep|energy|information)\b)", "enough "),
    (rf"a (long|short) {_TIME_NOUN}", r"a \1 while"),
    (rf"((?:long|short)(?:er)?) {_TIME_NOUN}", r"\1 time"),
    # In parallel durations the second "time" can be implicit. Carry
    # the entire first activity and the comparative into the check.
    (rf"((?:spend|spends|spent|spending) a (?:long|short)) {_TIME_NOUN} "
     rf"([a-z]+ing(?: [a-z]+){{0,12}},? (?:and|but)) a ((?:(?:much|far|slightly) )?longer) "
     rf"{_TIME_NOUN} (?=[a-z]+ing\b)", r"\1 time \2 \3 ", r"\1 time \2 a \3 time "),
    (r"(?:short,? brief|brief,? short) (?=(?:conversations?|talks?|discussions?|visits?|chats?|meetings?|calls?)\b)",
     "short ", "brief "),
    (r"(?:quick,? prompt|prompt,? quick) (?=(?:reply|replies|responses?|answers?|service)\b)", "quick ", "prompt "),
    (r"(?:simple and straightforward|straightforward and simple) (?=(?:tasks?|activities|activity|jobs?|steps?|"
     r"procedures?|instructions?|process(?:es)?)\b)", "simple ", "straightforward "),
    (r"(studying|working|living|travell?ing|walking|eating|sitting|reading) alone by "
     r"(myself|yourself|herself|himself|themselves|ourselves)", r"\1 by \2", r"\1 alone"),
    (r"made a collection of (?=(?:money|donations|funds)\b)", "collected "),
    (r"make(s?) a collection of (?=(?:money|donations|funds)\b)", r"collect\1 "),
    (r"(repeat(?:ed|s|ing)? the same (?:point|question|idea|thing|word|mistake|story|message)) again"
     r"(?=$|[,.!;]| (?:in|at|on|because|when|if|but)\b)", r"\1"),
    # Keep the original destination and the entire surrounding account.
    # "Followed" and "arrived at" would specify a path or an outcome.
    (r"proceed(s|ed|ing)? in the direction of ", r"head\1 toward ", r"head\1 towards "),
    (r"^in my (?:own )?personal (opinion|view), ", r"In my \1, ", "I think "),
    (r"the expenditure of (time and (?:money|resources|energy)) (?:needed|required) to ",
     r"the \1 required to ", r"the \1 needed to "),
    (r"(?:go|travel) " + _ON_FOOT, r"walk \1"),
    (r"(?:went|travelled|traveled) " + _ON_FOOT, r"walked \1"),
    # Two linked edits in a contrast between walking and public transport.
    # A regional get/take swap alone is not a more natural answer.
    (r"(go|travel) (home|there) on foot((?: with (?:[a-z]+ ){0,2}[a-z]+)?,? but (?:I|we|they|you) )"
     r"get (the (?:bus|train|tram|subway))(?=$|[.,!]| (?:if|when|unless|on|after|before)\b)",
     r"walk \2\3take \4"),
    (r"way of (?:transportation|transport)(?=[.,;!]|$| (?:and|but|because)\b)",
     "means of transport", "means of transportation", "way to get around"),
))


def _assigned_task(text: str, proposal: str) -> str | None:
    """An assignment is not proof of completion. Keep the duty even if the verb was shortened."""
    duty = re.fullmatch(r"I (am|was) responsible for the task of (\w+ing)( .+)", text, re.I)
    if duty and (verb := gerund_base(duty[2].lower())):
        past = duty[1].lower() == "was"
        result = f"My job {'was' if past else 'is'} to {verb}{duty[3]}"
        if proposal in {_words(result), _words(f"I {past_form(verb) if past else verb}{duty[3]}")}:
            return result
    return None


def _one_shortening(text: str, proposal: str) -> str | None:
    """Prove one local edit, keeping both sides and all other details verbatim."""
    for pattern, forms in _LIGHT_FORMS + _REDUNDANT:
        match = pattern.search(text)
        if not match:
            continue
        for form in forms:
            phrase = match.expand(form)
            if match[0][0].isupper():
                phrase = _initial(phrase)
            result = text[:match.start()] + phrase + text[match.end():]
            if result != text and _words(result) == proposal:
                return result
    return None


def _repeated_object(left: str, right: str) -> bool:
    """Only the second mention may become a pronoun, in the same slot.

    Keep the first noun and all its modifiers. A competing noun in the gap,
    a changed location or a genuine count rules out this interpretation.
    """
    old, new = left.split(), right.split()
    i = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), len(new))
    if i == len(new) or new[i] not in {"one", "it", "them"}:
        return False
    end = i + len(old) - len(new) + 1
    if not 2 <= end - i <= 7 or old[end:] != new[i + 1:]:
        return False
    phrase = " ".join(old[i:end])
    noun = re.fullmatch(r"(a|an|the) (?:(?!(?:and|but|or|not|of|with|for) )[a-z]+ ){0,2}([a-z]+)"
                        r"(?: (?:on|at|in|by) the [a-z]+)?", phrase)
    if not noun:
        return False
    plural = noun[2].endswith("s") and not noun[2].endswith(("ss", "us"))
    pronoun = "one" if noun[1] != "the" else "them" if plural else "it"
    if new[i] != pronoun or (plural and pronoun == "one"):
        return False
    prefix = " ".join(old[:i])
    start, found, gap = prefix.rpartition(" " + phrase + " ")
    return bool(found and start and re.fullmatch(
        r"(?:and|but|so) (?:that does not mean )?(?:if |when )?(?:i|we|they|you) "
        r"(?:(?:do not|always|usually|sometimes|often|rarely|never|still|also|am|are|not) )*"
        r"(?:like|see|use|need|buy|want|enjoy|read|watch|wear|keep|find|have|have time for|in the mood for)", gap))


def same_reference(left: str, right: str) -> bool:
    """Verify the complete claim before requesting strong two-way support."""
    if _repeated_object(left, right):
        return True
    # Light "have" before an activity, not possession of an object.
    activity = re.sub(r"\b(like|enjoy) having (?=a (?:snack|chat|meal|drink|rest|break)\b)", r"\1 ", right, count=1)
    if activity != right and _repeated_object(left, activity):
        return True
    # "In my building" can express residence. Do not infer ownership
    # from a workplace or move the person into someone else's home.
    home = re.search(r"\bin the (building|neighbou?rhood|block|town|village|city) where (i|we) live$", left)
    if home:
        owner = "my" if home[2] == "i" else "our"
        return right == f"{left[:home.start()]}in {owner} {home[1]}"
    return False


# Compare the *whole* sentence after a single change to a supporting
# verb. Never treat these verbs as interchangeable on their own. Making
# dinner and having dinner are two different events. Even a match here
# still needs independent, strong support in both directions.
_SPORT = r"(?:(?:table )?tennis|badminton|football|soccer|baseball|basketball|volleyball|golf|cricket|rugby|hockey)"
_PLAY = {"do": "play", "does": "plays", "did": "played", "doing": "playing", "done": "played"}
_SPORT_ACTION = re.compile(rf"\b(do|does|did|doing|done) ({_SPORT})(?=$| (?:with|on|in|at|after|before|for|"
                           r"every|once|twice|when|while|until|and|but|because|as|instead|last|this|during)\b)")
_DUTY = re.compile(r"\b(i|we|you|they|he|she) (?:was|were) required to (?=[a-z])")
# Single grammatical changes. Compare the entire rest of the claim, then
# require strong support both ways. Do not substitute words in isolation.
_SPOKEN_FORMS = tuple((re.compile(pattern), form) for pattern, form in (
    # Keep a noun object. "I made a phone call to book a table" has a
    # purpose clause instead and cannot become "I called book a table".
    (r"\bmade a phone call to (?=(?:the|my|our|your|her|his|their) [a-z])", "called "),
    (r"\bmake(s?) a phone call to (?=(?:the|my|our|your|her|his|their) [a-z])", r"call\1 "),
    (r"\bhad a discussion about (?=whether |how |why |when |where |what |which )", "discussed "),
    (r"\bto receive the news from (?=\w)", "to hear the news from "),
    (r"\bmake a reduction in (?=the (?:amount|number|level|size|length|cost|price) of )", "reduce "),
    (r"\bmade a reduction in (?=the (?:amount|number|level|size|length|cost|price) of )", "reduced "),
    (r"^(the (?:main )?reason) for my interest in (?=(?:[a-z]+ ){1,6}is that )", r"\1 i am interested in "),
    (r"\b(i|we|they|you|people) (now |still )have the ability to (?!.*\b(?:and|or|but) (?:\w+ )?to\b)",
     r"\1 can \2"),
    (r"\bexperienced a great sense of relief (?=when |after |because |that )", "felt greatly relieved "),
))
_REPORT = re.compile(r"\b(give|gives|gave|giving|given) (me|us|you|them|him|her) the information that ")
_ASSISTANCE = re.compile(r"\b(give|gives|gave) (me|us|him|her|them|you) (?:some )?assistance with (\w+ing)\b")
_PURCHASE = re.compile(r"\b(make|makes|made|making) a purchase of "
                       r"(?=(?:an?|the) (?!(?:amount|value|total|sum|hundred|thousand|million)\b)[a-z])")
_DIFFICULTY_IN = re.compile(r"\b((?:have|has|had|having) (?:some |no |a lot of )?difficulty) in (\w+ing)\b")
_METHOD = re.compile(r"\bby means of (\w+ing)\b")
_ONE_REASON = re.compile(r"^one of the reasons (?:why )?((?:[a-z]+ ){1,10})(is|was) because ")
_PHOTO = re.compile(r"\b(do|does|did|doing|done) ((?:a|another) (?:family |group |class )?photo(?:graph)?)"
                    r"(?=$| (?:with|of|before|after|at|by|on|near|in|every|each|and|but)\b)")
_TAKE = {"do": "take", "does": "takes", "did": "took", "doing": "taking", "done": "taken"}
_HABIT = re.compile(r"\b(i|we|they|you) (?:(?:am|are) in the habit of|make a (?:habit|practice) of) (\w+ing)\b")
_SCHEDULE = re.compile(r"\beach (?=(?:day|morning|evening|night|week|month|year|monday|tuesday|wednesday|"
                       r"thursday|friday|saturday|sunday)$)")
_POSSESSION = re.compile(r"\b(?:a|an) (good|great|useful|handy|valuable|important) "
                         r"(?:skill|ability|quality|trait|asset|tool|item|device|pet) to possess$")
_REPEATED_ACTIVITY = re.compile(
    r"\bfor (([a-z]+ing) the ([a-z]+)) and \1 is something (i|we|they|you) do\b")
_SEQUENCE = re.compile(r"\b(and (?:then )?(?:i|we|they|he|she|you) )proceeded to ([a-z]+) ")
_PURPOSE = re.compile(r"\b(sitting|walking|working|studying|playing) (place|spot|area|space)"
                      r"(?=$| (?:for|and|but|at|in|near|by|after|before)\b)")
_CARE = re.compile(r"\b(perform|performed|performs) (its|their) (feeding|cleaning|repair|maintenance)"
                   r"(?=$| (?:at|before|after|on|every|in|when|while|once|twice|because|and|but)\b)")
_EAT = {"consume": "eat", "consumes": "eats", "consumed": "ate", "consuming": "eating"}
_FOOD = re.compile(r"\b(consume[sd]?|consuming) ((?:(?:a|an|the|my|our|some|their|his|her) )?"
                   r"(?:breakfast|lunch|dinner|supper|meal|snack|sandwich|pizza|rice|bread|toast|"
                   r"noodles|pasta|fish|meat|vegetables|fruit|ice cream|cake|chocolate|apple|banana))"
                   r"(?=$| (?:at|by|on|in|for|before|after|every|once|twice|and|but|with|when|while)\b)")


def action_alignment(left: str, right: str) -> bool | None:
    """Check one idiom, returning None only if no such expression changed.

    A second change can disguise an object swap as a longer paraphrase.
    Do not fall through to a general semantic score in that case.
    """
    def changed(pattern):
        m = pattern.search(left)
        return m if m and right.count(m[0]) < left.count(m[0]) else None

    def matches(m, replacement):
        return left[:m.start()] + replacement + left[m.end():] == right

    for pattern, replacement in _SPOKEN_FORMS:
        match = changed(pattern)
        if match:
            return matches(match, match.expand(replacement))
    report = changed(_REPORT)
    if report:
        # "She told us (that) the train was late" can omit the linker.
        # Require an intact reported clause, not a relative like "that we needed".
        if not re.match(r"(?:i|you|he|she|we|they|it|(?:the|my|his|her|our|their) (?:\w+ ){0,2}\w+) "
                        r"(?:(?:would|will|could|might|may) be|is|are|was|were|am) \w+", left[report.end():]):
            return False
        tell = {"give": "tell", "gives": "tells", "gave": "told", "giving": "telling", "given": "told"}
        intro = f"{tell[report[1]]} {report[2]} "
        return matches(report, intro) or matches(report, intro + "that ")
    aid = changed(_ASSISTANCE)
    if aid:
        verb = gerund_base(aid[3])
        help_verb = {"give": "help", "gives": "helps", "gave": "helped"}[aid[1]]
        return bool(verb) and matches(aid, f"{help_verb} {aid[2]} {verb}")
    purchase = changed(_PURCHASE)
    if purchase:
        buy = {"make": "buy", "makes": "buys", "made": "bought", "making": "buying"}
        return matches(purchase, buy[purchase[1]] + " ")
    difficulty = changed(_DIFFICULTY_IN)
    if difficulty:
        # Only the preposition can disappear. Keep the same activity.
        return bool(gerund_base(difficulty[2])) and matches(difficulty, f"{difficulty[1]} {difficulty[2]}")
    method = changed(_METHOD)
    if method:
        # "By listening to music" names the same method. A noun like
        # "a recording" may require another preposition.
        return bool(gerund_base(method[1])) and matches(method, f"by {method[1]}")
    reason = changed(_ONE_REASON)
    if reason:
        return any(matches(reason, f"{lead} {reason[1]}{reason[2]} that ")
                   for lead in ("one reason", "one of the reasons"))
    duty = changed(_DUTY)
    if duty:
        return matches(duty, duty[1] + " had to ")
    sequence = changed(_SEQUENCE)
    if sequence:
        # Require the very same next action in the past tense.
        # "Proceeded to the exit" names a destination, not an action.
        verb = sequence[2]
        return ((verb in SIMPLE_PAST or verb == "follow")
                and matches(sequence, sequence[1] + past_form(verb) + " "))
    # Only the second, identical activity can be implicit. Match the
    # complete sentence so the person and frequency stay in their slots.
    repeat = changed(_REPEATED_ACTIVITY)
    if repeat:
        activity, gerund, noun, actor = repeat.groups()
        verb = gerund_base(gerund)
        if not verb:
            return False
        prefix = f"for {activity} and {actor} "
        return (matches(repeat, f"for {activity} which {actor} do") or
                matches(repeat, prefix + "do that") or
                (not noun.endswith("s") and matches(repeat, prefix + verb + " it")))
    habit = changed(_HABIT)
    if habit:
        verb = gerund_base(habit[2])
        if not verb:
            return False
        routine = left[:habit.start()] + f"{habit[1]} usually {verb}" + left[habit.end():]
        # Only a calendar interval in this routine, never "each child"
        # or "every other day".
        return right == routine or right == _SCHEDULE.sub("every ", routine)
    possession = changed(_POSSESSION)
    if possession:
        # An evaluated noun is the object, not the agent of "possess".
        return matches(possession, possession[0].removesuffix("possess") + "have")
    sport = changed(_SPORT_ACTION)
    if sport:
        return matches(sport, _PLAY[sport[1]] + " " + sport[2])
    photo = changed(_PHOTO)
    if photo:
        return matches(photo, _TAKE[photo[1]] + " " + photo[2])
    food = changed(_FOOD)
    if food:
        return matches(food, _EAT[food[1]] + " " + food[2])
    purpose = changed(_PURPOSE)
    if purpose:
        activity, place = purpose.groups()
        verb = gerund_base(activity)
        places = ("place", "spot") if place in {"spot", "place"} else (place,)
        if not verb:
            return False
        goal = re.match(r" for (\w+ing)\b", left[purpose.end():])
        if goal and (action := gerund_base(goal[1])):
            tail = left[purpose.end() + goal.end():]
            if any(left[:purpose.start()] + f"{p} to {verb} and {action}" + tail == right for p in places):
                return True
        return any(matches(purpose, f"{p} to {verb}") for p in places)
    care = changed(_CARE)
    if care:
        # The patient moves after the verb. This must not apply to
        # agent nouns like "their teaching" or "its singing".
        base = {"feeding": "feed", "cleaning": "clean", "repair": "repair", "maintenance": "maintain"}[care[3]]
        past = "fed" if base == "feed" else past_form(base)
        verb = {"perform": base, "performs": base + "s", "performed": past}[care[1]]
        return matches(care, verb + (" it" if care[2] == "its" else " them"))
    return None


def _preference(text: str, proposal: str, previous: str) -> str | None:
    # Do not turn an unspecified choice into the speaker's own action.
    # Require the same preference and object in the preceding sentence.
    choice = re.fullmatch(r"The reason for choosing (that|the) ([a-z]+) is that (I|we) (.+)", text)
    if not choice:
        return None
    det, item, actor, reason = choice.groups()
    person = actor.lower()
    if not re.fullmatch(rf"{person} (?:have (?:a bit of )?a preference for|prefer) (?:the|that) "
                        rf"{item}(?: [a-z]+){{0,9}}", _words(previous)):
        return None
    if re.search(r"\b(?:and|or|but|not|if|unless|over|rather)\b", previous, re.I):
        return None
    concise = f"{_initial(actor)} choose {det} {item} because {actor} {reason}"
    if proposal in {_words(concise), _words(f"{actor} choose it because {actor} {reason}"),
                    _words(f"{actor} like it because {actor} {reason}")}:
        return concise
    return None


def _degree(text: str, proposal: str) -> str | None:
    # Shorten a degree clause without losing willingness. "Good enough
    # for me to do it" alone could describe ability rather than attitude.
    match = re.fullmatch(
        r"(.{1,180}\b(?:was|were|is|are) )(good|nice|bad|cheap|interesting|easy|safe|comfortable) "
        r"to the point where (I|we)(['’]d| would) be (happy|willing|ready|prepared) to (.+)", text)
    if not match:
        return None
    start, adj, who, modal, stance, action = match.groups()
    obj = "me" if who == "I" else "us"
    concise = re.sub(r"^stand in a queue (?=for |that |this )", "queue ", action)
    for act in {action, concise, re.sub(r"^wait for (?=\w+ (?:hours|minutes)\b)", "wait ", action)}:
        # Compare variants. Retain the speaker's explicit count in the result.
        key = re.sub(r"\ba second time(?=[.!]?$)", "again", act)
        for ending in (act, key):
            if proposal == _words(f"{start}{adj} enough for {obj} to {ending.replace('for that long', 'that long')}"):
                return f"{start}so {adj} that {who}{modal} be {stance} to {concise}"
    return None


_REASON = re.compile(
    r"(?P<start>^|(?<=[.!?])\s+)the (?P<degree>(?:main|primary|biggest|most important) )?"
    r"reason (?:why )?(?P<action>(?:i|we|they|you|he|she) (?P<verb>[a-z]+)(?: [\w'’-]+){0,10}?) "
    r"(?P<link>is|was) (?:that|because) (?=\w)", re.I,
)


def direct_reasons(text: str) -> str:
    """Expose the action and its cause for both ordered comparison and reconstruction."""
    def direct(match: re.Match) -> str:
        action, verb = match["action"], match["verb"].lower()
        # A demonstrative can head a direct object ("we chose that route").
        # Don't treat an embedded claim ("we thought that ...") as an object.
        if re.search(r"\bthat\b", action, re.I) and not re.fullmatch(
                r"\w+ (?:chose|picked|bought|used|took|visited|left|choose|pick|buy|use|take|visit|leave) "
                r"that (?!i$|we$|you$|she$|he$|it$|they$)[a-z]+", action, re.I):
            return match[0]
        if re.search(r"\b(?:and|but|or|unless|if|when|because|not)\b|n['’]t\b", action, re.I):
            return match[0]
        # Removing the copula must not silently relocate a justification in time.
        past = ((verb.endswith("ed") and not verb.endswith("eed"))
                or verb in IRREGULAR_ROOTS or verb in {"had", "was", "were", "did"})
        if (match["link"].lower() == "was") != past:
            return match[0]
        link = " mainly because " if match["degree"] else " because "
        return match["start"] + _initial(action) + link

    return _REASON.sub(direct, text)


def _reason(text: str, proposal: str) -> str | None:
    direct = direct_reasons(text)
    if direct == text or " mainly because " in direct:
        return None
    action, _, explanation = direct.partition(" because ")
    # "Pleased that ..." can refer to the cause. Retain the explicit
    # causal connector from the source when the two clauses match.
    if (re.search(r"\b(?:am|is|are|was|were) (?:so |really |very )?(?:pleased|glad|happy|sad|upset)$", action)
            and proposal == _words(f"{action} that {explanation}")):
        return direct
    # A model can omit what the speaker wanted to learn. Keep that
    # complement from the original, even with an implied prior referent.
    short = action.removesuffix(" how to do it") if action.endswith("learn how to do it") else action
    cause = explanation.rstrip(".!")
    if (any(proposal == _words(f"{a} because {explanation}") for a in (action, short))
            or proposal == _words(f"{cause}, so {action}")):
        return direct
    return None


_COMPARISON = re.compile(
    r"(.*\b[Tt]he ([a-z]+) of (?:the |an? )?(?:[a-z]+ ){1,4}(?:was|is)(?:n['’]t| not)? "
    r"(?:nearly |quite )?as [a-z]+ as )the \2 (I was|we were) expecting it to have([.!]?)")
_OPINION = re.compile(
    r"(?:What|The thing) (I|we) ((?:particularly |especially |really )?)"
    r"(like|love|enjoy|appreciate|dislike|hate) about ((?:my|our|the|this) [a-z]+) is "
    r"(how (?:(?:very|really|quite|much|incredibly) )?[a-z]+) it ((?:is|feels|looks|sounds|seems|gets)\b.*)")
_PROCESS = re.compile(
    r"\b(I|we|they) (find|found) the process of ([a-z]+ing) "
    r"(?:(?!(?:and|but|or|that|was|is|are|were|has|had|when|if) )[a-z]+ ){1,10}"
    r"(?:slow|fast|easy|difficult|hard|satisfying|enjoyable|rewarding|relaxing|boring|tiring|"
    r"frustrating|stressful)(?=[,.!]|$)")


_PURPOSE_FRAME = re.compile(r"\bfor the purpose of ([a-z]+ing)\b(?= ([a-z]+)\b)", re.I)


def shorten_purpose(text: str, proposal: str) -> str:
    """Take the verb form from the suggestion, keeping all its arguments from the source."""
    purpose = _PURPOSE_FRAME.search(text)
    if not purpose or re.match(r"[^.!?;]*\b(?:and|or) \w+ing\b", text[purpose.end():], re.I):
        return text
    actions = [v for v in re.findall(rf"\bto ([a-z]+) {purpose[2].lower()}\b", proposal.lower())
               if purpose[1].lower() in {v + "ing", v.removesuffix("e") + "ing", v + v[-1] + "ing"}]
    if len(actions) != 1:
        return text
    link = "To " if purpose[0][0].isupper() else "to "
    return text[:purpose.start()] + link + actions[0] + text[purpose.end():]


def conflicting_shortening(text: str, proposal: str) -> bool:
    """A recognised reduction cannot justify a second change elsewhere.

    A two-way score for the entire sentence can remain high after replacing
    a single fact. For a known frame the surrounding words are the evidence.
    """
    if _PURPOSE_FRAME.search(text) and not _PURPOSE_FRAME.search(proposal):
        # A fluent infinitive can mask a change of object later in the phrase.
        return _words(shorten_purpose(text, proposal)) != _words(proposal)
    if _REASON.match(text) and not _REASON.match(proposal):
        # Keep both the action and the explanation. A high score on the
        # surviving half is not evidence for the missing half.
        proposed = _words(proposal)
        return proposed != _words(direct_reasons(text)) and not _reason(text, proposed)
    if _COMPARISON.fullmatch(text):
        return not _comparison(text, _words(proposal))
    if _OPINION.fullmatch(text) and not _OPINION.fullmatch(proposal):
        return not _viewpoint(text, _words(proposal))
    if _PROCESS.search(text) and not _PROCESS.search(proposal):
        # A partial reconstruction may be valid. Only the exact result
        # of that reconstruction is supported as a whole sentence.
        return _viewpoint(text, _words(proposal)) != proposal
    if any(pattern.search(text) and not pattern.search(proposal) for pattern, _ in _REDUNDANT):
        return not _one_shortening(text, _words(proposal))
    return False


def _comparison(text: str, proposal: str) -> str | None:
    # Keep the property, degree, polarity and speaker. "As I expected"
    # can omit a property that the same comparison already named.
    match = _COMPARISON.fullmatch(text)
    if match:
        first, prop, actor, end = match.groups()
        # A property can be implicit in a comparison. Keep it explicitly
        # even if the model omitted it ("the smell of the soup" vs "the soup").
        subject = re.sub(rf"^[Tt]he {prop} of ", "", first)
        for start in (first, subject):
            if proposal in {_words(start + actor.split()[0] + " expected"), _words(start + actor + " expecting")}:
                # "Spicy" already describes taste. In contrast, "strong"
                # alone need not refer to the smell of the soup.
                if prop in {"taste", "flavour", "flavor"} and re.search(
                        r" as (?:spicy|salty|sweet|bitter|sour) as $", first):
                    first = _initial(start)
                return first + actor + " expecting" + end
    return None


def _earlier_object(text: str, proposal: str, previous: str) -> str | None:
    """A nearby explicit possessor can make a relative clause redundant."""
    item = re.fullmatch(r"(.+ (?:look at|check|read|see|use|carry|open|take)) the ([a-z]+) "
                        r"(?:that |which )?(he|she|they) had with (him|her|them)([.!]?)", text)
    if not item or not previous:
        return None
    action, noun, actor, obj, stop = item.groups()
    pronoun, owner = {"he": ("him", "his"), "she": ("her", "her"), "they": ("them", "their")}[actor]
    if (obj != pronoun or not re.match(rf"^{actor} had an? {noun} with {obj}\b", _words(previous))
            or len(re.findall(rf"\b{noun}\b", previous, re.I)) != 1):
        return None
    # Carrying something need not imply ownership. Keep the noun, even
    # when the proposal says "it" or "his".
    short = action.removesuffix("have a look at") + "check" if action.endswith("have a look at") else action
    if any(proposal == _words(f"{a} {n}") for a in (action, short) for n in ("it", f"the {noun}", f"{owner} {noun}")):
        return f"{action} the {noun}{stop}"
    return None


def _earlier_activity(text: str, proposal: str, previous: str) -> str | None:
    """Resolve an action only when the previous sentence states that one action."""
    phrase = re.fullmatch(r"([A-Za-z]+ing)((?: [a-z]+){1,6}) "
                          r"((?:helps|lets|allows|makes|gives|keeps|takes|means|stops) .+)", text)
    if not phrase or proposal not in {"it " + _words(phrase[3]), "that " + _words(phrase[3])}:
        return None
    action = gerund_base(phrase[1].lower())
    if not action or re.search(r"\b(?:and|or|but|if|when|not|never|without|instead)\b", phrase[2]):
        return None
    routine = (r"(?:i|we) (?:(?:usually|often|sometimes|always) )?" + action + re.escape(phrase[2])
               + r"(?: (?:after|before) (?:work|school|breakfast|lunch|dinner)| every (?:day|week|morning|evening))?")
    # "Doing that" keeps the action as subject even if the last word
    # of the previous sentence names an object ("I play the piano").
    if re.fullmatch(routine, _words(previous)):
        return "Doing that " + phrase[3]
    return None


def _viewpoint(text: str, proposal: str) -> str | None:
    """Keep an evaluation personal, including the speaker's original hedge."""
    # Move the topic into the clause, instead of treating the changed
    # word order as a change of subject. Even when a model uses "it",
    # retain the explicit topic, degree and the full qualification.
    opinion = _OPINION.fullmatch(text)
    if opinion:
        who, strength, verb, topic, how, rest = opinion.groups()
        degrees = ("especially ", "particularly ") if strength in ("especially ", "particularly ") else (strength,)
        if any(proposal == _words(f"{who} {adverb}{verb} {how} {noun} {rest}")
               for adverb in degrees for noun in (topic, "it")):
            return _initial(f"{who} {strength}{verb} {how} {topic} {rest}")
    # Prefer the original activity and all its arguments over guessing
    # which item a generated pronoun refers to. Remove only the wrapper
    # around the gerund, keeping the speaker's explicit judgement.
    process = _PROCESS.search(text)
    if process and gerund_base(process[3]):
        intro, verb, activity = process.groups()
        if re.search(rf"\b{activity} ", proposal) and "the process of " not in proposal:
            return text[:process.start()] + f"{intro} {verb} " + text[process.start(3):]
    # A model can turn "I find X to be quite Y" into a claim about X.
    # Only remove the optional infinitive. Keep X, the degree and the rest.
    judgement = re.fullmatch(
        r"((?:I|We) (?:find|found) ((?:the|my|our|this|that) [\w'’ -]{1,100})) to be "
        r"((?:(?:very|quite|really|particularly|rather|fairly) )?"
        r"(interesting|impressive|difficult|easy|useful|helpful|confusing|enjoyable|relaxing|boring))([,.!].*)?", text)
    if judgement and not re.search(r"\b(?:and|but|for|or|not|something|someone|want|need)\b", judgement[2]):
        if re.search(rf"\b{judgement[4]}\b", proposal) and not re.search(r"\bto be\b", proposal):
            return f"{judgement[1]} {judgement[3]}{judgement[5] or ''}"
    # The focus can move from "the person ... is myself" to the object
    # of the same predicate. Don't turn a tentative impression into a fact.
    focus = re.fullmatch(
        r"The person I (don['’]t (?:seem to )?have) (?:a great deal of|much) patience with "
        r"when it comes to ([a-z]+ing .+) is myself([.!]?)", text)
    if focus:
        tail = "with myself when I'm " + focus[2]
        if re.fullmatch(r"(?:but )?i(?:'m not| don't (?:seem to )?be) very patient " + re.escape(_words(tail)), proposal):
            return f"I {focus[1]} much patience {tail}{focus[3]}"
    return None


def _part_and_whole(text: str, proposal: str) -> str | None:
    """Keep the whole item explicit when 'it' refers first to part of it."""
    trial = re.fullmatch(
        r"((?:Well, |Usually, )?(I|We|we) (?:read|watch|try|listen to|look at) )"
        r"(the (?:first|last|opening) [a-z]+ of (the|a|an) ([a-z]+))"
        r"(,? and if (?i:\2) (?:like|enjoy|love) )\3(,? (?i:\2) (?:buy|borrow|order|rent) )it([.!]?)", text)
    if not trial:
        return None
    start, _, part, det, whole, cond, action, stop = trial.groups()
    head = part.removesuffix(f" of {det} {whole}")
    # An episode can itself be rented. Only resolve a purchase for
    # an excerpt of a book, never for independently available parts.
    if whole not in {"novel", "book", "magazine"} or head.split()[-1] not in {"page", "chapter", "paragraph"}:
        return None
    result = f"{start}{part}{cond}it{action}the {whole}{stop}"
    if any(proposal == _words(f"{start}{head} of {d} {whole}{cond}{ref}{action}{obj}")
           for d in (det, "a", "the") for ref in ("it", head) for obj in ("it", f"the {whole}")):
        return result
    return None


def _habit(text: str, proposal: str) -> str | None:
    # A bare present tense can lose the habit. Restore it explicitly,
    # keeping the original quantity, object and location. No adjustment
    # when a second action or another frequency could change the scope.
    routine = re.fullmatch(r"((?:Yes, |Well, )?)(I am|We are|They are) in the habit of "
                           r"([a-z]+ing) ((?:[a-z]+ ){0,11}[a-z]+[.!]?)", text)
    if routine and (verb := gerund_base(routine[3])) and not re.search(
            r"\b(?:and|but|or|if|not|never|whenever|when|every|each|before|after|until|once|twice|"
            r"often|sometimes|always|usually|[a-z]+ly)\b", routine[4]):
        subject = routine[1] + routine[2].split()[0]
        rest = f"{verb} {routine[4]}"
        short = _words(f"{subject} {rest}")
        if proposal in {short, short.replace(" a small amount of ", " a little ", 1)}:
            return f"{subject} regularly {rest}"
    # In a list of past habits the model may drop both instances of
    # "used to". Share one only when both actions, objects and actor match.
    match = re.fullmatch(r"(.*\b)(I|we|they|he|she) used to ([a-z]+) ([^,.!?;]+),? and \2 "
                         r"(?:also )?used to ([a-z]+) (.+)", text)
    if not match or re.search(r"\b(?:and|or|but|if|unless|not|when|always|only|never)\b", match[4]):
        return None
    start, who, first, a, second, b = match.groups()
    concise = f"{start}{who} used to {first} {a} and {second} {b}"
    past = f"{start}{who} {past_form(first)} {a} and {past_form(second)} {b}"
    return concise if proposal in {_words(concise), _words(past)} else None


def _repeated_event(text: str, proposal: str) -> str | None:
    """'Beforehand' and 'it' together can hide both mentions of the event."""
    event = re.fullmatch(
        r"(.+ )before the (talk|speech|presentation|performance|concert|show|match|race|interview|exam)"
        r"( that (?:I|we|they|he|she) (?:almost |nearly )?(?:decided |wanted |chose |tried )?(?:not )?to )"
        r"(give|deliver|do|attend|play|run|take) the \2([.!]?)", text)
    if not event:
        return None
    intro, name, link, verb, stop = event.groups()
    concise = f"{intro}before the {name}{link}{verb} it{stop}"
    if proposal == _words(concise) or any(
            proposal == _words(f"{intro}beforehand{link}{action} it")
            for action in (verb, "go ahead with", "go through with")):
        return concise
    return None


def _retain_head(text: str, proposed: str) -> str | None:
    """Take just the shorter modifier when the proposal also drops or replaces its head."""
    original = _words(text)
    # A useful skill is more specific than something useful. Remove the
    # redundant infinitive only. Preserve the actual noun and its property.
    item = _POSSESSION.search(original)
    if item and original[:item.start()].endswith((" is ", " was ", "'s ")):
        if proposed in {original.removesuffix(" to possess"), original[:item.start()] + item[1]}:
            return re.sub(r" to possess(?=[.!]?$)", "", text, flags=re.I)
    # Spending time somewhere need not mean waiting. The original verb
    # stays, even when both versions agree on the duration and activity.
    duration = re.fullmatch(
        rf"((?:I|We|You|They|She|He) )(spent|spend|spends) quite a long {_TIME_NOUN} ([a-z]+ing .+)", text)
    if duration:
        who, verb, action = duration.groups()
        wait = {"spent": "waited", "spend": "wait", "spends": "waits"}[verb]
        if proposed == _words(f"{who}{wait} quite a while {action}"):
            return f"{who}{verb} quite a while {action}"
    return None


def shorten_from_source(text: str, suggestion: str, previous: str = "", *, source: str = "text") -> str | None:
    """Rebuild an unambiguous shortening. No model-supplied facts are copied."""
    if not suggestion or len(text) > 900 or "?" in text:
        return None
    proposed = _words(suggestion)
    shorter = _one_shortening(text, proposed) or _assigned_task(text, proposed) or _retain_head(text, proposed)
    if shorter:
        return shorter
    purpose = shorten_purpose(text, suggestion)
    if purpose != text and _words(purpose) == proposed:
        return purpose
    # The purpose clause can be shorter without losing the attempt.
    # Rebuild only when the remainder is unchanged, including negation.
    for effort in ("try", "attempt"):
        clause = f" in order to {effort} to "
        if clause in text and proposed == _words(text.replace(clause, " to ", 1)):
            return text.replace(clause, f" to {effort} to ", 1)
    # A restarted time expression can narrow the time window. Preserve
    # the complete second phrase, including the weekday and time of day.
    if source == "audio":
        restart = re.fullmatch(r"((?:Each|Every|Last|Next|This) (?:Monday|Tuesday|Wednesday|Thursday|Friday|"
                               r"Saturday|Sunday)), (\1 (?:morning|afternoon|evening|night)[, ].+)", text, re.I)
        if restart and _words(restart[2]) == proposed:
            return _initial(restart[2])
    # A single, explicit schedule already expresses the routine. Do not
    # erase "habit" if the frequency could refer to a second activity.
    regular = re.fullmatch(
        r"(I|We|They) make a (?:habit|practice) of (\w+ing)"
        r"((?: (?!if |but |and |or |when |while |before |after |unless |that |because |to \w+ing )"
        r"[a-z]+){0,7} (?:once|twice|(?:a few|two|three|four|five) times) a (?:day|week|month|year)[.!]?)", text)
    if regular and (verb := gerund_base(regular[2])):
        concise = f"{regular[1]} {verb}{regular[3]}"
        if _words(concise) == proposed:
            return concise
    # A speaker may restart an adverb just before a clause. The comma,
    # exact repetition, connector and unchanged surroundings all matter.
    # "Twice, twice as fast" refers to two quantities.
    if source == "audio":
        restart = re.sub(r"\b(once|twice|sometimes|usually|often|rarely), \1 (?=because |when |if |but )",
                         r"\1 ", text, count=1)
        if restart != text and proposed == _words(restart):
            return restart
    # "Next" marks order, not a quantity. If the model left it implicit,
    # retain that transition rather than silently ignoring the time check.
    sequence = re.fullmatch(r"What happened next was that (.+)", text)
    if sequence and proposed in {_words(sequence[1]), _words("Then " + sequence[1])}:
        return "Then " + sequence[1]
    # Keep person, tense and the complete surrounding sentence. This
    # reduction does not cover arriving at a named place or "arrive to".
    if " at home" in text:
        arrival = re.sub(r"\b(I|we|they|you) arrive at home(?=[,.!]| (?:so|at|on|in|from|after|before|late|early)\b|$)",
                         r"\1 get home", text)
        if arrival != text and _words(arrival) == proposed:
            return arrival
    # When the model loses both opinion markers, reinstate one. Only
    # shorten a literal repetition, never turn a guess into a fact.
    opinion = text.removeprefix("In my opinion, I think ")
    if opinion != text and proposed == _words(opinion):
        return "I think " + opinion
    # An answer can endorse an action without assigning it to the speaker
    # or to an actor from the question. Only borrow the word "support".
    stance = re.fullmatch(r"((?:I|We)(?: would|['’]d| might| could)) be in favou?r of (\w+ing .+)", text)
    if stance and proposed.startswith(_words(stance[1]) + " support "):
        if set(re.findall(r"\b[a-z]{5,}\b", _words(stance[2]))) & set(proposed.split()):
            return f"{stance[1]} support {stance[2]}"
    if text.startswith(("The reason ", "the reason ")):
        return _reason(text, proposed) or _preference(text, proposed, previous)
    if " to the point where " in text:
        return _degree(text, proposed)
    if " expecting it to have" in text:
        return _comparison(text, proposed)
    if " before the " in text and " it" in proposed:
        event = _repeated_event(text, proposed)
        if event:
            return event
    if text.count(" used to ") == 2 or " in the habit of " in text:
        habitual = _habit(text, proposed)
        if habitual:
            return habitual
    # "Then, after that" describes one transition. Preserve the explicit
    # actor even if the suggestion reduced a coordinated verb phrase.
    sequence = re.fullmatch(r"(.+ and )then,? after that,? (I|we|they|he|she) (.+)", text)
    if sequence:
        start, actor, event = sequence.groups()
        if proposed in {_words(f"{start}then {event}"), _words(f"{start}then {actor} {event}"),
                        _words(f"{start}after that, {actor} {event}")}:
            return f"{start}then {actor} {event}"
    now = re.fullmatch(r"At the present (?:moment(?: in time)?|time),? ((?:I|we|they|you|he|she) .+?)([.!]?)", text)
    if now and proposed in {_words(now[1]), f"{_words(now[1])} now", f"now, {_words(now[1])}",
                              f"now {_words(now[1])}", f"at the moment, {_words(now[1])}"}:
        return f"Now, {now[1]}{now[2]}"
    option = re.fullmatch(
        r"((?:Well, )?(?:I think )?)[Oo]ne (?:of the things|thing) (I|we|you|they|[a-z]+s) "
        r"(could|might|can) (possibly )?do (?:would be|is) (?:to )?(.+)", text)
    if option and not re.search(r"\b(?:or|and|but) to\b", option[5]):
        intro, subject, modal, hedge, action = option.groups()
        opening = f"{subject} {modal} "
        # Only shorten the introduction. Leave the details of the proposed
        # action in the learner's own words, including dates and recipients.
        variants = {_words(action), re.sub(r"\bin the (?=holidays|summer|winter|spring|autumn)", "during the ",
                                           _words(action))}
        for adverb in (hedge or "", ""):
            for prefix in (f"{intro}{opening}{adverb}", f"{intro}one thing {opening}{adverb}do is "):
                if proposed.startswith(prefix.lower()) and proposed[len(prefix):] in variants:
                    return _initial(f"{intro}{opening}{hedge or ''}{action}")
    if " and if " in text:
        choice = _part_and_whole(text, proposed)
        if choice:
            return choice
    if previous and " had with " in text:
        return _earlier_object(text, proposed, previous)
    if previous and proposed.startswith(("it ", "that ")):
        return _earlier_activity(text, proposed, previous)
    return _viewpoint(text, proposed)


def collapsed_repeat(answer: str, suggestion: str) -> str | None:
    """Only join claims that demonstrably repeat the same action."""
    # A second sentence may state the reason for an action in the first.
    # The complete action must be repeated, including its object and time.
    action, _, rest = answer.partition(". ")
    if rest.startswith("The reason "):
        joined = _reason(rest, _words(suggestion))
        if joined and joined.partition(" because ")[0] == action:
            return joined
    first = re.fullmatch(r"The first person (I|we) (told|showed|sent) (the [a-z]+) to was "
                         r"((?:my|our) (?:[a-z]+ )?[a-z]+)\. (?i:\1) \2 \4 before (?i:\1) \2 anyone else\.", answer)
    if not first:
        return None
    subject, verb, item, person = first.groups()
    concise = f"{_initial(subject)} {verb} {person} {item} first."
    who = subject.lower()
    if _words(suggestion) in {
        _words(concise), _words(answer.split(". ")[0]), f"the first person {who} {verb} was {person}",
        f"{who} {verb} {person} first", f"{who} {verb} {person} {item} before {who} {verb} anyone else",
    }:
        return concise
    return None
