"""A note can describe today's user evidence. Only the browser compares days."""

from __future__ import annotations

import re

from .coach_prompts import CONTEXTS
from .coach_schemas import Cue, NoteRequest, NoteResponse, Skill
from .feedback_explanation import repair_reason
from .feedback_guard import has_past_context, normalize_spoken_text_for_similarity, supported_pair
from .feedback_morphology import SIMPLE_PAST, regular_plural
from .natural_version import rewrite_guard_reason


_STORY_PROMPT = re.compile(
    r"\b(?:what (?:happened|came) (?:after\w*|next|then)|what did .{1,45}? (?:do|decide) (?:then|next|after|instead)|"
    r"(?:how|where) did .{1,48}? (?:end|turn out|work out|finish)|"
    r"did you (?:find|do|try) (?:something|anything) else|did you (?:manage to|end up|eventually)|"
    r"what (?:happened|did .{1,32}? do) in the end|what (?:was the result|did .{1,32}? end up)|"
    r"how did .{1,32}? (?:solve|resolve|handle|deal with|sort out)|"
    r"how (?:you|they|she|he) (?:dealt with|solved|resolved|handled|sorted out)|"
    r"what you did (?:next|afterwards|in the end)|how (?:it|that|things) (?:ended|turned out))\b", re.I,
)
_REASON_PROMPT = re.compile(
    r"\b(?:why\b(?! not (?:try|go|ask))|what (?:made|makes) you|what(?:'s| is) (?:the|your) reason|"
    r"what(?:['’]s| has)? changed your mind|"
    r"(?:can|could|would) you (?:give|share|tell) .{0,25}example|give me (?:an example|a reason))", re.I,
)
_AGREEMENT_HINT = re.compile(r"\b(?:what helps|(?:it|he|she) helps|use [“\"']?helps)\b", re.I)

# Keep the first transfer target narrow. "Swimming clears my head" works
# perfectly but does not test a previous pronoun or person agreement repair.
_BASES = set(SIMPLE_PAST) | set(
    "need love hate relax protect improve reduce save mean offer provide seem look sound clear fit matter calm".split()
)
_VERBS = {regular_plural(v): v for v in _BASES - {"go", "do"}} | {"goes": "go", "does": "do", "has": "have"}
_SUBJECT_VERB = re.compile(
    r"\b(?P<subject>it|he|she|(?:my|our|the) (?:brother|sister|mum|mother|dad|father|friend|teacher)) "
    r"(?:(?:often|usually|always|sometimes|really|never|also|still) )?(?P<verb>[a-z]+)\b", re.I,
)
_EXPLICIT_REASON = re.compile(
    r"\b(?:because|for example|for instance|one reason|that['’]s why|(?:since|as)(?= (?:i|you|we|it|they|he|she)\b))\b",
    re.I,
)
_REASON_LINK = re.compile(_EXPLICIT_REASON.pattern + r"|[.;:]\s+", re.I)
_TOPIC_REQUEST = re.compile(
    r"^(?:please[, ]+)?(?:(?:can|could|shall) we|let['’]s|i(?:['’]d| would) (?:like|prefer) to|i want to) "
    r"(?:talk|chat) about\b|^(?:我们|咱们|我想|能不能|可以)(?:换个话题|聊聊|谈谈)", re.I,
)
_STORY_LINK = re.compile(r"\b(?:so|then|but|finally|instead|eventually|in the end|ended up|afterwards)\b|[.;:]\s+", re.I)
_OUTCOME = re.compile(
    r"\b(?:so(?= (?:i|we|he|she|they|it|my|our|the)\b)|in the end|as a result|finally|eventually)\b", re.I,
)
_PAST = set(SIMPLE_PAST.values()) - {"read", "set"} | {"was", "were", "had"}
_REASON = re.compile(r"\b(?:because|for instance|for example)\b", re.I)
_PREFERENCE = re.compile(
    r"\b(?:i|we)(?:['’]d| (?:would|(?:sometimes |usually |often )?(?:choose|prefer|think|believe|like|pick)))\b",
    re.I,
)
_QUOTED = re.compile(r'''["“‘][^"”’]+["”’]|(?<!\w)'[^\n]+?'(?!\w)''')
_TIME = re.compile(r"\b(?:morning|afternoon|evening|night|weekday|weekend|daily|every day|"
                   r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b", re.I)
_UNVERIFIABLE = re.compile(
    r"\b(?:last (?:time|lesson|session)|previous(?:ly)?|yesterday you|as you did before|you used to|"
    r"you(?:'ve| have)? (?:improved|mastered|progressed)|on your own|without (?:help|a prompt|prompting)|"
    r"independently|by yourself|pronunciation|intonation|score|band\s*\d|native speaker|"
    r"you (?:always|often|keep|usually|never) (?:forget|make|struggle|need))\b|"
    r"release_focus|private aim|candidate_id|https?://|[{}<>]", re.I,
)


def direct_cue(reply: str) -> Cue | None:
    """Backstop a missing cue, especially direct questions about an ending."""
    if _STORY_PROMPT.search(reply):
        return "story"
    if _REASON_PROMPT.search(reply) and ("?" in reply or re.search("give me|tell me", reply, re.I)):
        return "reason"
    if _AGREEMENT_HINT.search(reply):
        return "agreement"
    return None


def _plain(value: object, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit or _UNVERIFIABLE.search(value):
        return ""
    return value.strip()


def _subject_pairs(text: str):
    for match in _SUBJECT_VERB.finditer(text):
        prefix = text[:match.start()].lower()
        if re.search(r"\b(?:does|did|can|could|will|would|should|might|let|make|made|"
                     r"(?:suggest|insist|recommend)(?:s|ed)?(?: that)?) $", prefix):
            continue
        yield match["subject"].lower(), match["verb"].lower()


def _agreement_fix(quote: str, replacement: str) -> bool:
    old, new = list(_subject_pairs(quote)), list(_subject_pairs(replacement))
    return any(s == t and _VERBS.get(after) == before for (s, before), (t, after) in zip(old, new))


def _local_agreement(text: str, quote: str, new: str) -> tuple[str, str] | None:
    """Keep a verified verb ending when a larger rewrite failed validation."""
    if has_past_context(text):
        return None
    repairs = {(s, _VERBS[v]): v for s, v in _subject_pairs(new) if v in _VERBS}
    for match in _SUBJECT_VERB.finditer(quote):
        verb = repairs.get((match["subject"].lower(), match["verb"].lower()))
        if not verb:
            continue
        before = match[0]
        after = before[:-len(match["verb"])] + verb
        if (supported_pair(text, before, after)
                and _agreement_fix(text, text.replace(before, after, 1))):
            return before, after
    return None


def _ambiguous_change(before: str, after: str) -> bool:
    # The user alone knows whether a referent is specific ("a train" vs
    # "the train"). "On time" and "in time" describe different situations.
    left, right = [normalize_spoken_text_for_similarity(text).split() for text in (before, after)]
    return len(left) == len(right) and any(
        (x == "the" and y in {"a", "an"}) or (y == "the" and x in {"a", "an"})
        or ({x, y} == {"on", "in"} and left[i+1:i+2] == ["time"])
        for i, (x, y) in enumerate(zip(left, right))
    )


def _suggestion(note: NoteResponse, raw: dict, text: str, typed: bool) -> None:
    quote = note.quote
    new = _plain(raw.get("suggestion"), 300)
    if (not new or text.count(quote) != 1 or re.search(r"[<>\n]", new)
            or normalize_spoken_text_for_similarity(quote) == normalize_spoken_text_for_similarity(new)):
        return
    why = _plain(raw.get("explanation"), 250)
    changed = text.replace(quote, new)
    if _agreement_fix(changed, text) or _ambiguous_change(text, changed):
        return
    if _agreement_fix(quote, new) and not _agreement_fix(text, changed):
        return  # "it help" is correct in "Does it help?".
    if raw.get("kind") == "fix":
        if not typed:
            return
        if not supported_pair(text, quote, new):
            repair = _local_agreement(text, quote, new)
            if not repair:
                return
            quote, new = repair
            note.quote = quote
            why = ""  # The model's explanation may cover the rejected changes.
        agreement = _agreement_fix(quote, new)
        if agreement and has_past_context(text):
            return
        note.kind, note.suggestion = "fix", new
        note.explanation = repair_reason(text, quote, new, why) or why
        if agreement:
            note.skill, note.result = "agreement", "needs_work"
    elif raw.get("kind") == "wording":
        # Reject a paraphrase that changes the learner's stance, scope or facts.
        if not rewrite_guard_reason(text, changed):
            note.kind, note.suggestion, note.explanation = "wording", new, why


def _linked(quote: str, link: re.Pattern) -> bool:
    return any(len(quote[:m.start()].split()) >= 2 and len(quote[m.end():].split()) >= 2
               for m in link.finditer(quote))


def _past_event(clause: str) -> bool:
    words = re.findall(r"[a-z]+", clause.lower())
    return any(w in _PAST or (len(w) > 4 and w.endswith("ed")) for w in words[1:])


def _story(quote: str, earlier: str) -> bool:
    """Require a concrete event and an outcome before inferring an unlabelled story."""
    if re.search(r"\?|\b(?:would|could|if|might)\b", quote, re.I):
        return False
    if any(_past_event(quote[:m.start()]) and _past_event(quote[m.end():])
           for m in _OUTCOME.finditer(quote)):
        return True
    return bool(_past_event(earlier) and _past_event(quote)
                and re.search(r"\b(?:ended up|in the end|as a result|eventually|finally)\b", quote, re.I))


def _evidence(body: NoteRequest, index: int, skill: Skill, quote: str) -> str:
    """A reply to a direct invitation is practice, never independent evidence."""
    before = body.messages[:index]
    past_ids = {m.id for m in body.messages[:index + 1]}
    assisted = any(h.before_id in past_ids and h.cue in {skill, "other", "none"} for h in body.helps)
    prompted = False
    spoken = normalize_spoken_text_for_similarity(quote)
    if not spoken:
        return "none"
    for message in before:
        if message.role != "assistant":
            continue
        asked = skill in (message.cue, direct_cue(message.text))
        prompted |= asked
        assisted |= (asked or message.cue == "other"
                     or f" {spoken} " in f" {normalize_spoken_text_for_similarity(message.text)} ")
    if skill == "agreement":
        pairs = {(s, v) for s, v in _subject_pairs(quote) if v in _VERBS}
        if not pairs:
            return "none"
        assisted |= any(
            m.role == "assistant" and not pairs.isdisjoint(_subject_pairs(m.text)) for m in before
        )
    else:
        if len(spoken.split()) < 3 or re.search(
            r"\b(?:do(?:n['’]t| not) know|no idea|not sure|change the subject)\b", quote, re.I
        ):
            return "none"
        # A prompted continuation can rely on the preceding learner message.
        # Without that set-up, the quote must contain both halves.
        linked = _linked(quote, _STORY_LINK if skill == "story" else _REASON_LINK)
        earlier = next((m.text for m in reversed(before) if m.role == "user"), "")
        if skill == "story":
            linked = _story(quote, earlier) or (linked and _past_event(quote))
        if not linked and not (prompted and earlier):
            return "none"
    return "supported" if assisted else "used"


def _story_ending(body: NoteRequest, index: int) -> int | None:
    """The model sometimes identifies the event but cites only its setup."""
    following = body.messages[index + 1:index + 3]
    if len(following) != 2 or [m.role for m in following] != ["assistant", "user"]:
        return None
    setup, (reply, ending) = body.messages[index], following
    # Only bridge immediately adjacent messages in a short, complete sample.
    # Longer chats may have skipped user turns between selected excerpts.
    if (sum(m.role == "user" for m in body.messages) > 3 or setup.source != ending.source
            or len(ending.text) > 240 or _QUOTED.search(ending.text)
            or re.search(r"\b(?:misheard|misquoted|transcribed|transcript|captions? said)\b", ending.text, re.I)
            or ("?" in reply.text and direct_cue(reply.text) != "story" and reply.cue != "story")):
        return None
    if (_past_event(setup.text) and _story(ending.text, setup.text)
            and re.search(r"\b(?:ended up|in the end|as a result|eventually|finally)\b", ending.text, re.I)):
        return index + 2
    return None


def _focused_observation(body: NoteRequest, index: int, note: NoteResponse) -> None:
    """Cross-check the actual words if a useful example received a different label."""
    skill = body.focus
    if skill is None:
        return
    quote = note.quote
    whole = body.messages[index].text.strip()
    if skill == "agreement":
        # The activity and its effect can be two sentences in the same reply.
        # Only extend a short, direct statement when the cited phrase lacks
        # the evidence. Do not scan for stray verbs in unrelated turns.
        if (not any(v in _VERBS for _, v in _subject_pairs(quote))
                and len(whole) <= 240 and not _QUOTED.search(whole)
                and not re.search(r"\?|\b(?:said|says|read that|wrote|repeating|quote|example)\b", whole, re.I)
                and len(re.split(r"[.!]+\s+", whole)) <= 2):
            quote = whole
    else:
        # An excerpt such as "we went home" is insufficient on its own. For
        # a short reply, retain the event or choice that came with it too.
        if len(whole) <= 240 and not _QUOTED.search(whole):
            quote = whole
        earlier = next((m.text for m in reversed(body.messages[:index]) if m.role == "user"), "")
        if skill == "story" and not _story(quote, earlier):
            ending = _story_ending(body, index)
            if ending is None:
                return
            index = ending
            quote = body.messages[index].text
        if skill == "reason" and not (_PREFERENCE.search(quote) and _linked(quote, _REASON)):
            return
    observed = _evidence(body, index, skill, quote)
    if observed != "none":
        note.turn_id = body.messages[index].id
        note.skill, note.result, note.quote = skill, observed, quote


def validate_note(body: NoteRequest, raw: dict) -> NoteResponse:
    number = raw.get("turn_id")
    if isinstance(number, str) and number.isdecimal() and len(number) < 4:
        number = int(number)
    summary = _plain(raw.get("summary"), 400)
    if not isinstance(raw.get("summary"), str):
        raise ValueError("Missing note.")
    # A question about the weekend does not establish that the learner's
    # example takes place then. Only learner messages can attest to timing.
    learner = " ".join(m.text for m in body.messages if m.role == "user")
    if set(_TIME.findall(summary.lower())) - set(_TIME.findall(learner.lower())):
        summary = ""
    empty = NoteResponse(summary="Thanks for chatting. I don't have a specific example to share this time.")
    quote = raw.get("quote")
    if not isinstance(quote, str) or not 1 <= len(quote.strip()) <= 240:
        return empty
    pattern = re.compile(rf"(?<!\w){re.escape(quote.strip())}(?!\w)", re.I)
    if body.conversation_only:
        # A conversation-only note contains just a sentence and an excerpt.
        # Locate one unambiguous speaker and never turn it into skill evidence.
        sources = [i for i, m in enumerate(body.messages, 1) if pattern.search(m.text)]
        number = sources[0] if len(sources) == 1 else None
    if type(number) is not int or not (1 <= number <= len(body.messages)):
        return empty
    turn = body.messages[number - 1]
    if turn.role != "user":
        return empty
    matches = list(pattern.finditer(turn.text))
    if len(matches) != 1:
        return empty
    span = matches[0]
    if (any(m.start() < span.end() and m.end() > span.start() for m in _QUOTED.finditer(turn.text))
            or re.search(r"\b(?:misheard|misquoted|transcribed|transcript|captions? said)\b", turn.text, re.I)):
        return empty
    context = raw.get("context")
    # "Can we talk about X? I do X more now" changes the subject. It does
    # not answer Clara's previous question or explain the learner's motive.
    redirect = _TOPIC_REQUEST.match(turn.text.strip()) and not _linked(turn.text, _EXPLICIT_REASON)
    if redirect:
        summary = ""
    note = NoteResponse(
        summary=summary or "Here’s one moment from our conversation today.",
        turn_id=turn.id, quote=span[0],
        context=context if isinstance(context, str) and context in CONTEXTS else "other",
    )
    if body.conversation_only:
        return note
    _suggestion(note, raw, turn.text, turn.source == "typed")
    if raw.get("kind") in {"fix", "wording"} and note.kind == "observation":
        # A discarded change cannot be smuggled back through the explanation.
        note.summary = "Here’s one moment from our conversation today."
    skill = raw.get("skill")
    if redirect and skill == "reason":
        return note
    if (body.focus and raw.get("kind") == "observation" and raw.get("result") in ("used", "none")
            and "skill" in raw):
        _focused_observation(body, number - 1, note)
        if note.skill:
            return note
    if (note.kind != "fix" and skill in ("agreement", "story", "reason")
            and raw.get("result") in ("used", "supported")):
        result = _evidence(body, number - 1, skill, note.quote)
        if result != "none" and (raw["result"] == "used" or result == "supported"):
            note.skill, note.result = skill, result
    return note
