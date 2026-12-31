"""Bounded, stateless Coach requests. No exam state, profile or earlier lessons."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Identifier = Annotated[str, Field(min_length=1, max_length=96, pattern=r"^[a-zA-Z0-9_:.~-]+$")]
Skill = Literal["agreement", "story", "reason"]
Cue = Literal["none", "other", "agreement", "story", "reason"]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Message(_Input):
    id: Identifier
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=4000)
    source: Literal["typed", "speech", "edited"] = "typed"
    cue: Cue = "none"


class CoachRequest(_Input):
    session_id: Identifier
    request_id: Identifier
    messages: list[Message] = Field(default_factory=list, max_length=14)

    @model_validator(mode="after")
    def distinct_ids(self):
        if len({m.id for m in self.messages}) != len(self.messages):
            raise ValueError("Duplicate message ID.")
        return self


class TurnRequest(CoachRequest):
    intent: Literal["start", "reply"]
    focus: Skill | None = None

    @model_validator(mode="after")
    def check_turn(self):
        if self.intent == "start" and self.messages:
            raise ValueError("Starting a new conversation requires an empty history.")
        if self.intent == "reply" and (not self.messages or self.messages[-1].role != "user"):
            raise ValueError("A reply needs a current message from the learner.")
        return self


class HelpRequest(CoachRequest):
    question: str = Field(min_length=1, max_length=1000)


class HelpEvent(_Input):
    before_id: Identifier
    cue: Cue


class NoteRequest(CoachRequest):
    messages: list[Message] = Field(min_length=1, max_length=18)
    focus: Skill | None = None
    conversation_only: bool = False
    helps: list[HelpEvent] = Field(default_factory=list, max_length=18)

    @model_validator(mode="after")
    def check_references(self):
        ids = {m.id for m in self.messages if m.role == "user"}
        if not ids or any(event.before_id not in ids for event in self.helps):
            raise ValueError("A note needs identifiable messages from the learner.")
        return self


class TurnResponse(BaseModel):
    reply: str
    cue: Cue
    topic: str = ""
    opener_fallback: bool = False
    candidate_id: str | None = None
    release_focus: bool = False


class HelpResponse(BaseModel):
    hint: str
    cue: Cue


class NoteResponse(BaseModel):
    summary: str
    turn_id: str | None = None
    quote: str = ""
    kind: Literal["fix", "wording", "observation"] = "observation"
    suggestion: str = ""
    explanation: str = ""
    skill: Skill | None = None
    result: Literal["needs_work", "supported", "used", "none"] = "none"
    context: str = "other"
