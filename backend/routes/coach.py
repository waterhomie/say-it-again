"""Three stateless Coach operations. Only identical, in-flight calls may be shared."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from .. import coach_service
from ..coach_schemas import (
    CoachRequest, HelpRequest, HelpResponse, NoteRequest, NoteResponse, TurnRequest, TurnResponse,
)
from ..core import config
from ..core.inflight import share_pending
from ..core.rate_limit import client_key, enforce_rate_limit
from ..core.scheduler import Busy


class _CoachRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def private_response(request: Request):
            # FastAPI validation errors normally include the rejected input.
            try:
                response = await handler(request)
            except RequestValidationError:
                raise HTTPException(422, "Please check your message and try again.") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return private_response


router = APIRouter(prefix="/api/coach", tags=["coach"], route_class=_CoachRoute)
T = TypeVar("T")


def _process(request: Request, body: CoachRequest, work: Callable[[], T]) -> T:
    enforce_rate_limit(request)
    texts = [m.text for m in body.messages]
    if isinstance(body, HelpRequest):
        texts.append(body.question)
    if (len(body.messages) > config.MAX_SESSION_MESSAGES
            or any(len(text) > config.MAX_ANSWER_CHARS for text in texts)
            or sum(map(len, texts)) > 20_000):
        raise HTTPException(413, "Please shorten the messages before trying again.")
    try:
        return share_pending(body, work, scope=client_key(request))
    except Busy:
        raise
    except Exception:
        # Provider / parser errors can contain complete private messages.
        raise HTTPException(503, "Clara couldn't finish that. Please try again.") from None


@router.post("/turn", response_model=TurnResponse)
def turn(body: TurnRequest, request: Request) -> TurnResponse:
    return _process(request, body, lambda: coach_service.respond(body))


@router.post("/help", response_model=HelpResponse)
def help_with_expression(body: HelpRequest, request: Request) -> HelpResponse:
    return _process(request, body, lambda: coach_service.help_with_expression(body))


@router.post("/note", response_model=NoteResponse)
def note(body: NoteRequest, request: Request) -> NoteResponse:
    return _process(request, body, lambda: coach_service.write_note(body))
