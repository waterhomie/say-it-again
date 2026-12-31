"""Opt-in, small real-provider trials against the local app. Synthetic data only."""

import argparse
import asyncio
from collections import Counter
from contextlib import asynccontextmanager
from io import BytesIO
import json
import logging
import socket
from time import perf_counter

import httpx

from .app import app
from .ai_provider import get_client
from .answer_history import save_answer_stats
from .core.scheduler import provider_jobs
from .schemas import ExamSession


# Keep the samples and order fixed between runs. Every request is a separate learner.
SAMPLES = (
    ("How do you get to work?", "I takes the train because it is a lot faster than the bus."),
    ("What did you do last weekend?", "I visit my friends last Saturday and we played tennis."),
    ("Do you enjoy cooking?", "Yes, my sister teach me how to make soup last year."),
    ("Do you read often?", "I read two book last month because I had more time off."),
    ("Where do you shop for groceries?", "I buys most of my vegetables from a market near my flat."),
    ("What was your first job?", "I work in a small bakery during the summer of 2019."),
    ("Do you like the rain?", "I like it when it rain because the streets are quieter."),
    ("Do you spend much time outdoors?", "I went for two long walk in the park this weekend."),
    ("Do you have a hobby?", "My cousin and I goes rock climbing every other Friday."),
    ("What did you do yesterday?", "I meet a friend for lunch yesterday and we shared a pizza."),
    ("How do you relax?", "My brother always play the guitar for me after a long day."),
    ("Do you travel often?", "I visited three different city last autumn with my sister."),
    ("Do you ever take photographs?", "I took a few photo of a pair of ducks by the river last week."),
    ("What do you grow at home?", "My neighbour give me a tomato plant two weeks ago."),
    ("What board games do you like?", "My uncle usually bring his chess set when he comes to visit."),
    ("Tell me about your neighbourhood.", "There is three small shops right across from my building."),
    ("When did you last go to a museum?", "I go to a toy museum with my niece last Sunday."),
    ("How do you stay in touch with your family?", "My dad send me a picture of his dog every morning."),
    ("Which room do you like best?", "I like the kitchen because there are a large window."),
    ("What do you listen to on your way home?", "I listened to two podcast on my way home yesterday."),
    ("Where do you go to relax?", "I usually goes to a quiet garden near my office after work."),
    ("Do you like swimming?", "Yes, my aunt teach me to swim when I was nine."),
    ("How do you spend your lunch break?", "I often take a walk with two colleague after lunch."),
    ("How often do you visit your grandparents?", "My brother drive us there every Sunday afternoon."),
)
GROUP_SIZE = 4
BURST_SAMPLES = (
    ("Do you play sports?", "I plays badminton with my flatmate on Wednesday evenings."),
    ("What do you usually have for breakfast?", "I usually have two egg and a cup of tea before work."),
    ("Do you enjoy going to concerts?", "I seen a jazz band at a small venue last Friday."),
    ("Do you like your local park?", "Yes, it have a long path where I can ride my bike."),
    ("Do you enjoy learning languages?", "I started learning Spanish three year ago to talk to my neighbours."),
    ("Why did you move to this area?", "I move here last June because it was closer to my job."),
    ("Do you often go to the library?", "The library close early on Sundays so I usually go on Saturdays."),
    ("What do you do with old clothes?", "I gave three jacket to my younger cousin last winter."),
    ("Do you like writing by hand?", "Yes, I always writes down my plans on a paper calendar."),
    ("What was your last holiday like?", "I spend a week in a little village by the sea last summer."),
)
GROUP_COUNT = len(SAMPLES) // GROUP_SIZE
BURST_START = len(SAMPLES)
SAMPLES += BURST_SAMPLES
# Second turns in the same order as BURST_SAMPLES. Only the live synthetic
# reply is kept between rounds. Neither messages nor replies are logged.
COACH_FOLLOWUPS = (
    "I used to play in the school team, but now it's just for fun.",
    "At weekends I sometimes make pancakes for my family instead.",
    "I especially liked the saxophone solo at the end.",
    "My favourite part of that path goes right past a little pond.",
    "I'm still shy about trying Spanish in the lift.",
    "The shorter journey means I can walk home for lunch.",
    "On Saturdays I try to get the seat by the big window.",
    "He still wears the green one when we meet.",
    "Crossing things off with a pen is quite satisfying.",
    "I remember waking up to the sound of the waves.",
)
PROFILES = {
    "mixed": ("report", "coach", "answer", "tts", "stt"),
    "ten": ("report", "coach", "answer", "tts", "stt") * 2,
    "text": ("report", "report", "report", "answer", "answer", "answer", "coach", "coach"),
    "voice": ("stt",) * 5,
    "practice": ("answer",) * len(BURST_SAMPLES),
    "coach": ("coach",) * len(BURST_SAMPLES),
}
CLIP = "I usually take the train to work on Monday mornings."
VOICE_SAMPLES = (
    CLIP,
    "On Monday I take the early train to work because the roads are busy.",
    "I normally walk to work, but last Monday I took the train because it was raining.",
    "My train was late on Monday, so I had to phone my manager at work.",
    "I enjoy the train ride to work on Monday because I get to read my book.",
)


def webm(data):
    """Optional browser-format test using the decoder installed with local speech."""
    import av

    output = BytesIO()
    with av.open(BytesIO(data)) as source, av.open(output, mode="w", format="webm") as target:
        track = target.add_stream("libopus", rate=48000)
        track.layout = "mono"
        for frame in source.decode(audio=0):
            frame.pts = None
            for packet in track.encode(frame):
                target.mux(packet)
        for packet in track.encode(None):
            target.mux(packet)
    return output.getvalue(), "audio/webm"


class TrialCounts(logging.Handler):
    """Observe fallback without recording an audio clip, transcript or exception."""

    def __init__(self):
        super().__init__()
        self.totals = Counter()

    def emit(self, record):
        if str(record.msg).startswith("STT using local model") and record.args:
            self.totals["fallback " + str(record.args[0])] += 1
        for name in ("remote completed", "local completed", "remote failure"):
            if str(record.msg).startswith("STT " + name):
                self.totals[name] += 1
                if name == "remote failure" and record.args:
                    status = record.args[0]
                    cause = record.args[1]
                    self.totals[f"remote HTTP {status}" if isinstance(status, int) else f"remote {cause}"] += 1
        if str(record.msg).startswith("LLM call failed") and record.args:
            self.totals["LLM " + str(record.args[2])] += 1


def session_for(sid, index, recap=False):
    question, _ = SAMPLES[index]
    session = ExamSession(session_id=sid, phase="part1", current_question=question,
                          practice_type="part1", part1_queue=["How often do you do that?"])
    if recap:
        group_start = index - index % GROUP_SIZE
        for i in (index, group_start + (index + 1) % GROUP_SIZE):
            session.current_question, answer = SAMPLES[i]
            save_answer_stats(session, answer, "text", None, "part1")
    return session.model_dump(mode="json")


def payload(kind, sid, index, clip):
    question, answer = SAMPLES[index]
    if kind == "stt":
        name = "sample.webm" if clip[1] == "audio/webm" else "sample.mp3"
        return "/api/transcribe", {"files": {"file": (name, *clip)}}
    if kind == "tts":
        return "/api/tts", {"json": {"text": question, "session_id": sid}}
    if kind == "coach":
        return "/api/coach/turn", {"json": {
            "intent": "reply", "session_id": sid, "request_id": sid,
            "messages": [{"id": "q", "role": "assistant", "text": question},
                         {"id": "a", "role": "user", "text": answer}],
        }}
    if kind == "answer":
        return "/api/answer", {"headers": {"Accept": "application/x-ndjson"},
                               "json": {"session": session_for(sid, index), "answer": answer}}
    return "/api/report", {"json": {"session": session_for(sid, index, recap=True)}}


def check_answer(last, sid):
    review = last.get("feedback") or {}
    session = last.get("session") or {}
    received = bool(review.get("available") and session.get("session_id") == sid
                    and len(session.get("candidate_answers") or []) == 1)
    fix = review.get("correction") or {}
    natural = bool((review.get("natural_version") or "").strip())
    anchored = bool(fix.get("quote_in_answer") and fix.get("quote") and fix.get("replacement"))
    # Every typed benchmark answer contains a deliberate error. Successful
    # delivery alone cannot establish whether the feedback was useful.
    return {"ok": received, "fix": bool(fix), "natural": natural,
            "review_complete": received and anchored and natural}


def check_response(kind, response, sid):
    if response.status_code != 200:
        return {"ok": False}
    if kind == "tts":
        return {"ok": len(response.content) > 1024 and response.headers.get("content-type", "").startswith("audio/")}
    if kind == "answer":
        last = json.loads(response.text.strip().splitlines()[-1]).get("answer") or {}
        return check_answer(last, sid)
    data = response.json()
    if kind == "coach":
        return {"ok": bool(data.get("reply", "").strip()) and not data.get("opener_fallback")}
    if kind == "stt":
        text = data.get("text", "").lower()
        return {"ok": all(word in text for word in ("train", "work", "monday"))}
    return {"ok": "## Skill breakdown" in data.get("report", "")}


@asynccontextmanager
async def loopback_server():
    """A fresh, private server in the same process, on an unused loopback port."""
    import uvicorn

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False, proxy_headers=False))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            deadline = perf_counter() + 15
            while not server.started:
                if task.done() or perf_counter() >= deadline:
                    raise RuntimeError("Local HTTP server did not start")
                await asyncio.sleep(.01)
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            await task


def trial_client(origin, user=0):
    transport = None if origin else httpx.ASGITransport(app=app, client=(f"192.0.2.{user + 1}", 1500))
    return httpx.AsyncClient(transport=transport, base_url=origin or "http://local", trust_env=False, timeout=95)


async def check_health(origin):
    # Measure a small, unrelated request while the paid calls are in flight.
    await asyncio.sleep(.25)
    async with trial_client(origin) as client:
        start = perf_counter()
        try:
            response = await client.get("/api/health", timeout=3)
            if response.status_code == 200 and response.json().get("status") == "ok":
                return round((perf_counter() - start) * 1000)
        except (httpx.HTTPError, ValueError):
            pass
        return None


async def streamed_sample(client, path, options, sid, started):
    first = None
    last = {}
    async with client.stream("POST", path, **options) as response:
        if response.status_code == 200:
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                event = json.loads(line)
                last = event.get("answer") or {}
                review = event.get("review") or last.get("feedback") or {}
                correction = review.get("correction") or {}
                if first is None and correction.get("quote_in_answer") and correction.get("replacement"):
                    first = round((perf_counter() - started) * 1000)
    return dict(task="answer", ms=round((perf_counter() - started) * 1000), http=response.status_code,
                first_fix_ms=first, **check_answer(last, sid))


async def sample(kind, user, index, trial, clip, origin=None, conversation=None):
    sid = f"chat-{user}" if conversation is not None else f"trial-{trial}-{user}"
    async with trial_client(origin, user) as client:
        path, options = payload(kind, sid, index, clip)
        if conversation is not None:
            if trial and not conversation:
                return dict(task=kind, ok=False, skipped=True)
            if trial:
                options["json"]["messages"] = [
                    *conversation, {"id": "followup", "role": "user", "text": COACH_FOLLOWUPS[user]},
                ]
            options["json"]["request_id"] = f"{sid}-{trial}"
        started = perf_counter()
        try:
            if kind == "answer":
                return await streamed_sample(client, path, options, sid, started)
            response = await client.post(path, **options)
            elapsed = round((perf_counter() - started) * 1000)
            result = check_response(kind, response, sid)
            if conversation is not None and trial == 0 and result["ok"]:
                conversation.extend(options["json"]["messages"])
                conversation.append({"id": "reply", "role": "assistant", "text": response.json()["reply"]})
            return dict(task=kind, ms=elapsed, http=response.status_code, **result)
        except Exception as exc:
            return dict(task=kind, ms=round((perf_counter() - started) * 1000),
                        ok=False, error=type(exc).__name__)


async def run(profile, rounds, group, origin=None, pause=0):
    get_client()  # Same local warm-up as backend.app. No provider call.
    tasks = PROFILES[profile]
    clips = []
    if "stt" in tasks:
        # Same-IP clients must send distinct recordings to avoid retry deduplication.
        count = tasks.count("stt") if origin or profile == "voice" else 1
        async with trial_client(origin) as client:
            for i, text in enumerate(VOICE_SAMPLES[:count]):
                response = await client.post("/api/tts", json={"session_id": f"setup-{i}", "text": text})
                if not check_response("tts", response, "")["ok"]:
                    raise SystemExit(f"Could not prepare synthetic speech (HTTP {response.status_code}).")
                if profile == "voice":
                    clips.append(webm(response.content))
                else:
                    clips.append((response.content, response.headers["content-type"]))
    observer = TrialCounts()
    logger = logging.getLogger("uvicorn.error")
    logger.addHandler(observer)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    chats = [[] for _ in tasks] if profile == "coach" and rounds == 2 else None
    for trial in range(rounds):
        if trial and pause:
            await asyncio.sleep(pause)
        observer.totals.clear()
        before = provider_jobs.snapshot()
        seen = Counter()
        batch = []
        for user, kind in enumerate(tasks):
            if profile in {"practice", "coach"}:
                index = BURST_START + user
            else:
                index = group * GROUP_SIZE + (trial * tasks.count(kind) + seen[kind]) % GROUP_SIZE
            clip = clips[seen[kind] % len(clips)] if kind == "stt" else None
            seen[kind] += 1
            batch.append(sample(kind, user, index, trial, clip, origin, chats[user] if chats else None))
        health_ms, *rows = await asyncio.gather(check_health(origin), *batch)
        after = provider_jobs.snapshot()
        counters = ("started", "queued", "queue_ms", "rejected", "expired", "timed_out", "paused")
        work = {k: after[k] - before.get(k, 0) for k in counters
                if after.get(k, 0) != before.get(k, 0)}
        work["peak_so_far"] = after.get("peak", 0)
        work["model_limit"] = after["model_limit"]
        print(json.dumps(dict(profile=profile, group=group, trial=trial + 1, rows=rows, health_ms=health_ms,
                              pause_seconds=pause if trial else 0,
                              transport="loopback" if origin else "asgi",
                              diagnostics=observer.totals, scheduler=work)), flush=True)
        if (any(row.get("http") == 429 for row in rows) or observer.totals["LLM RateLimitError"]
                or observer.totals["remote HTTP 429"] or not any(row["ok"] for row in rows)):
            raise SystemExit("Stopped on rate limit or failed batch.")


async def main(args):
    if args.loopback:
        async with loopback_server() as origin:
            return await run(args.profile, args.rounds, args.group, origin, args.pause_seconds)
    return await run(args.profile, args.rounds, args.group, pause=args.pause_seconds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True, help="Allow paid provider calls.")
    parser.add_argument("--loopback", action="store_true", help="Run through a temporary local HTTP server.")
    parser.add_argument("--profile", choices=PROFILES, default="mixed")
    parser.add_argument("--rounds", type=int, choices=(1, 2), default=1)
    parser.add_argument("--pause-seconds", type=int, default=0, help="Think time between two rounds, 0 to 60.")
    parser.add_argument("--group", type=int, choices=range(GROUP_COUNT), default=0,
                        help="Synthetic sample set for mixed, ten and text.")
    args = parser.parse_args()
    if not 0 <= args.pause_seconds <= 60 or (args.pause_seconds and args.rounds != 2):
        parser.error("--pause-seconds requires two rounds and must be between 0 and 60.")
    if args.group and args.profile in {"practice", "coach", "voice"}:
        parser.error("This profile uses a fixed sample set. Omit --group.")
    logging.basicConfig(level=logging.CRITICAL)
    try:
        asyncio.run(main(args))
    except Exception as problem:
        raise SystemExit(f"Trial failed ({type(problem).__name__}).") from None
