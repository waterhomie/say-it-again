"""Local UI demo backend with a deterministic fake provider.

LOCAL ONLY. Never deploy this. It does not read any API key and makes no
network calls. Use it to try Practice, Mock and Coach in the browser
without real LLM / STT / TTS credentials.

    python scripts/run_fake_backend.py            # http://127.0.0.1:8010
    FAKE_BACKEND_PORT=8020 python scripts/run_fake_backend.py

The real FastAPI routes, exam flow and feedback guards run with local
replacements for model calls, transcription and speech synthesis.
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["API_KEY"] = ""
os.environ.setdefault("APP_ENV", "local-fake")

from backend import ai_provider, exam_flow_service, feedback_service, part3_service, report_service, retake_service  # noqa: E402
from backend.audio_services import TTSResult  # noqa: E402
from backend.routes import audio as audio_routes  # noqa: E402

FAKE_FIXES = [
    ("I very like", "I really like"),
    ("I am work", "I work"),
    ("more better", "much better"),
    ("go there yesterday", "went there yesterday"),
    ("people is", "people are"),
]

FAKE_REPORT = """## Overall band estimate
Around 6.0 (practice estimate) based on short but relevant answers.

## Skill breakdown
- **Fluency and Coherence:** answers are relevant but often stop after one sentence.
- **Lexical Resource:** everyday words are used correctly; a few broad words repeat.
- **Grammar:** mostly accurate simple sentences; some verb-form slips.

## Three recurring spoken-language problems
1. Short answers with no reason or example.
2. Repeating broad words such as "good" and "nice".
3. Verb forms after "I" (for example "I very like").

## Corrected examples
> Original: I very like music.
> Better: I really like music.

## Next-session practice tasks
1. Add one reason and one example to every Part 1 answer.
2. Replace "good" with a more exact adjective.
3. Record one Part 2 answer for a full two minutes.
"""


def fake_call_model(messages, *_args, **_kwargs) -> str:
    operation = _kwargs.get("operation")
    if operation == "coach_turn":
        opening = json.loads(messages[-1]["content"]).get("intent") == "start"
        reply = ("Tell me about a time your plans changed at the last minute." if opening
                 else "Thanks for sharing that. What do you remember most about it?")
        return json.dumps({"reply": reply, "cue": "none", "candidate": not opening})
    if operation == "coach_help":
        return json.dumps({"hint": "You could start with ‘We ended up…’", "cue": "other"})
    if operation == "coach_note":
        turns = json.loads(messages[-1]["content"])["messages"]
        turn = next(item for item in reversed(turns) if item["role"] == "user")
        return json.dumps({"summary": "Here’s one moment from our conversation.", "kind": "observation",
                           "turn_id": turn["turn_id"], "quote": turn["text"][:240]})
    if operation == "retake":
        latest = json.loads(messages[-1]["content"])["latest_answer"]
        return json.dumps({"change": "similar", "coverage": "direct", "focus": "unclear",
                           "evidence": latest[:150], "observation": "Compare this detail with your first attempt."})
    joined = "\n".join(item.get("content", "") for item in messages)
    answer_match = re.search(r'"answer":\s*"((?:[^"\\]|\\.)*)"', joined)
    if operation == "feedback" and "ANSWER_KIND" in joined and answer_match:
        answer = answer_match.group(1)
        if answer == "My sister take me climbing last spring. After that I made the decision to join her club.":
            return (
                'COVERAGE: direct\nCORRECTION: Change "my sister take me" to "my sister took me"\n'
                'ERROR_PAIRS: [["my sister take me","my sister took me"]]\nANSWER_KIND: relevant\n'
                "WHY: Last spring puts the trip in the past.\nEXPRESSION_TIP: NONE\n"
                "UPGRADED_ANSWER: My sister took me climbing last spring. After that, I decided to join her club.\n"
                "MINIMAL_REWRITE: NONE\nGROUNDED: YES"
            )
        for quote, replacement in FAKE_FIXES:
            if quote.lower() in answer.lower():
                original = re.search(re.escape(quote), answer, re.I).group(0)
                return (
                    f'CORRECTION: Say "{replacement}" instead of "{original}".\n'
                    f"CORRECTION_QUOTE: {original}\nCORRECTION_REPLACEMENT: {replacement}\n"
                    "EXPRESSION_TIP: NONE\nUPGRADED_ANSWER: NONE\nANSWER_KIND: relevant\nGROUNDED: YES\n"
                    "SUPPORT: balanced\nREASON: clear_language\nEVIDENCE: NONE"
                )
        return (
            "CORRECTION: NONE\nCORRECTION_QUOTE: NONE\nCORRECTION_REPLACEMENT: NONE\n"
            "EXPRESSION_TIP: Add one reason that is true for you.\nUPGRADED_ANSWER: NONE\n"
            "ANSWER_KIND: relevant\nGROUNDED: YES\nSUPPORT: unknown\nREASON: none\nEVIDENCE: NONE"
        )
    # Part 2 and Part 3 use different prompts. Match the operation so a
    # wording change cannot turn their feedback into a follow-up question.
    if operation == "feedback":
        return "CORRECTION: NONE\nEXPRESSION_TIP: Give one example from your own life.\nUPGRADED_ANSWER: NONE"
    if operation == "report":
        return FAKE_REPORT
    if operation == "question_rephrase":
        return "Could you say that in a simpler way?"
    return "How might this change in the future?"


def silent_wav(seconds: float = 0.4) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buffer.getvalue()


def fake_synthesize(_text: str, *, prefetch: bool = False) -> TTSResult:
    return TTSResult(audio=silent_wav(), content_type="audio/wav", provider="fake")


def fake_transcribe(*_args, **_kwargs):
    return "Um I very like pop music because it helps me relax after work."


for module in (ai_provider, exam_flow_service, feedback_service, part3_service, report_service, retake_service):
    module.call_model = fake_call_model
audio_routes.synthesize_speech = fake_synthesize
audio_routes.transcribe_audio = fake_transcribe

if __name__ == "__main__":
    import uvicorn

    from backend.app import app

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("FAKE_BACKEND_PORT", "8010")), log_level="warning")
