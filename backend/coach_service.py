"""One model call per deliberate Coach action, no provider-managed history."""

from __future__ import annotations

import json
import re

from . import ai_provider, coach_prompts
from .coach_evidence import direct_cue, validate_note
from .coach_schemas import (
    CoachRequest, Cue, HelpRequest, HelpResponse, NoteRequest, NoteResponse, TurnRequest, TurnResponse,
)

_MOVE_ON = re.compile(
    r"\b(?:(?:change|switch) (?:the )?(?:topic|subject)s?|(?:let['’]s|can we|could we) move on|"
    r"(?:rather not|don['’]t want to|do not want to) (?:discuss|talk about|go into|get into|share)|"
    r"(?:talk|chat) about (?:something else|.{1,60} instead))\b|"
    r"换(?:一?个)?(?:别的)?话题|不想(?:再)?(?:聊|讨论|说这个)", re.I,
)
_EMPHASIS = re.compile(r"(\*{2,3}|__|`{1,3})([^\n]+?)\1")
_ITALICS = re.compile(r"(?<![a-z0-9])([*_])(?=\S)([^\n]+?)(?<!\s)\1(?![a-z0-9])", re.I)


def _complete(operation: str, policy: str, body: CoachRequest, **fields) -> dict:
    # Use one-based positions for citations. Browser/session identifiers never
    # leave this service. No messages from the browser become system instructions.
    messages = [
        {"turn_id": i, "role": msg.role, "text": msg.text}
        for i, msg in enumerate(body.messages, 1)
    ]
    raw = ai_provider.call_model([
        {"role": "system", "content": policy},
        {"role": "user", "content": json.dumps({"messages": messages, **fields}, ensure_ascii=False)},
    ], operation=operation)
    result = json.loads(raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip())
    if not isinstance(result, dict):
        raise ValueError("Incomplete Coach output.")
    return result


def _visible(result: dict, key: str) -> str:
    text = result.get(key)
    if (not isinstance(text, str) or not text.strip() or len(text) > 800
            or re.search(r'[{}<>]|\b(?:release_focus|candidate_id|private aim)\b|https?://', text, re.I)):
        raise ValueError("No usable response.")
    # Both the chat and the speech reader consume plain text. The learner's
    # own writing and exact quotations in notes must never be reformatted.
    plain = _EMPHASIS.sub(lambda m: m[2].strip(), text.strip())
    return _ITALICS.sub(r"\2", plain)


def _cue(result: dict) -> Cue:
    # Missing metadata cannot establish that the learner had no help.
    cue = result.get("cue")
    return cue if cue in ("none", "agreement", "story", "reason") else "other"


def _opening(body: TurnRequest) -> TurnResponse:
    policy, fallback = coach_prompts.opening_policy(body.focus, body.session_id)
    result = _complete("coach_turn", policy, body, intent="start")
    reply = _visible(result, "reply")
    subject = result.get("topic")
    topic = coach_prompts.CONTEXTS.get(subject, "") if isinstance(subject, str) else ""
    # This check is only for "Let Clara start", never a free-form user turn.
    compound = re.search(r"\b(?:and|also)\s+(?:how|what|where|why|when|who|which|did|do|would)\b", reply, re.I)
    miss = (
        body.focus == "story" and not re.search(
            r"\b(?:a time|last time|once|ever|surpris\w*|unexpected\w*|suddenly|didn.t go|chang\w*)\b", reply, re.I)
        or body.focus == "reason" and not re.search(r"\bor\b", reply, re.I)
        or body.focus == "agreement" and re.search(r"\bhelps\b", reply, re.I)
    )
    if (miss or compound or reply.count("?") > 1 or direct_cue(reply)
            or result.get("cue") not in ("none", None)):
        return TurnResponse(reply=fallback, cue="none", release_focus=bool(body.focus), opener_fallback=True)
    return TurnResponse(reply=reply, cue="none", topic=topic, release_focus=bool(body.focus))


def respond(body: TurnRequest) -> TurnResponse:
    if body.intent == "start":
        return _opening(body)
    latest = body.messages[-1].text
    move_on = bool(_MOVE_ON.search(latest))
    asked = [bool(re.search(r"[?？]", m.text)) for m in body.messages if m.role == "assistant"]
    # Leave space after a substantial reply or two questions in a row. This
    # changes the instruction, without cutting off a relevant generated answer.
    pause = bool(asked and asked[-1] and (len(latest.split()) >= 7 or asked[-2:] == [True, True]))
    policy = coach_prompts.turn_policy(
        body.focus, move_on=move_on, pause_questions=pause, direct_question=latest.endswith(("?", "？")),
    )
    result = _complete("coach_turn", policy, body, intent=body.intent)
    reply = _visible(result, "reply")
    if len(re.findall(r"[?？]", reply)) > 1:
        reply = re.split(r"(?<=[?？])\s+", reply, maxsplit=1)[0]
    cue = direct_cue(reply) or _cue(result)
    subject = result.get("topic")
    return TurnResponse(
        reply=reply,
        cue=cue,
        topic=coach_prompts.CONTEXTS.get(subject, "") if isinstance(subject, str) else "",
        candidate_id=body.messages[-1].id if result.get("candidate") is True else None,
        release_focus=bool(body.focus and (move_on or cue != "none" or result.get("release_focus") is not False)),
    )


def help_with_expression(body: HelpRequest) -> HelpResponse:
    result = _complete("coach_help", coach_prompts.HELP, body, question=body.question)
    cue = _cue(result)
    return HelpResponse(hint=_visible(result, "hint"), cue=cue if cue != "none" else "other")


def write_note(body: NoteRequest) -> NoteResponse:
    if body.conversation_only:
        result = _complete("coach_note", coach_prompts.CONVERSATION_NOTE, body)
        return validate_note(body, {
            "quote": result.get("quote"), "summary": "Here’s one moment from our conversation today.",
        })
    help_for = {event.before_id for event in body.helps}
    assisted = [i for i, message in enumerate(body.messages, 1) if message.id in help_for]
    spoken = [i for i, message in enumerate(body.messages, 1)
              if message.role == "user" and message.source != "typed"]
    result = _complete("coach_note", coach_prompts.NOTE, body, focus=body.focus,
                       turns_after_help=assisted, transcripts=spoken)
    return validate_note(body, result)
