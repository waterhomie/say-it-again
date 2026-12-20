# Checking feedback quality

Use the commands below from the repository root. The standard project checks are offline. They do not send recordings or issue paid requests.

## Offline checks

```sh
python -m backend.feedback_quality
python -m unittest backend.feedback_quality_test backend.quick_check_test backend.audio_reliability_test backend.recap_prompt_test
```

The [synthetic corpus](../backend/fixtures/feedback_quality.json) contains typed answers and simulated transcripts across Parts 1, 2 and 3. An audio fixture is text for testing coaching after transcription. It cannot measure microphone quality.

Each correction or polishing case has a suggested rewrite and a deliberately altered meaning. Check both directions. A guard that discards every rewrite would reject all the bad examples while helping nobody. Keep references and contrasts out of prompts.

## Optional live checks

These commands explicitly send synthetic questions and answers to the configured model and can incur charges. The short run exercises a grammar error, a style improvement and a clean control. Use the last command only for a full sweep.

```sh
python -m backend.feedback_benchmark --live --cases bakery-shift quiet-train camera-loan
python -m backend.feedback_benchmark --live --all
```

The benchmark uses the normal coaching services, standard Part 1 guidance and the structured review formatter. It skips question generation, recording, playback and reports. It writes a timestamped JSONL file to the ignored `tmp/` directory and stops at the first unavailable result. It does not read a personal practice history. Keep generated files local.

To review a saved run, replace the filename with the one printed by the benchmark.

```sh
python -m backend.feedback_quality tmp/feedback-EXAMPLE.jsonl
```

Rows require a fixture `id` and a `feedback` object. Optional `variant` labels separate experiments. A missing rewrite can mean the response was already fluent, the model gave no rewrite, or the proposed text failed a check. Read flagged cases before drawing conclusions. Compare the same examples, model and concurrency. Report local decisions separately when measuring remote latency. Review whether the original facts, speakers, uncertainty, quantities and time survived. A correct label alone cannot establish this.

## Streaming feedback

The Practice client requests NDJSON from `/api/answer`. With `FEEDBACK_STREAMING=true` (the default), the backend streams one model completion when there is no immediate local hint. A complete, grounded correction may appear while the rest arrives. Part 1 also waits for the answer classification. The model, prompt and final validation are identical in both modes. Only the final answer advances the session. Mock, ordinary JSON clients, transcription, speech and recaps keep their normal calls.

Set `FEEDBACK_STREAMING=false` and restart the backend to disable provider streaming. Local hints and Part 3 review events still work. An explicit unsupported-stream response before generation can fall back to an ordinary completion within the remaining time. A broken or truncated stream produces a retryable error. It never triggers an automatic second generation.

Run the offline transport checks or an optional paired comparison from the repository root.

```sh
python -m unittest backend.feedback_stream_test
python -m backend.feedback_benchmark --live --compare-stream --cases bakery-shift quiet-train camera-loan
```

The second command alternates which mode goes first and can incur two charges per example. It measures final coaching time, including parsing, without the app's local Quick check. The variant records the requested transport. A false `received_prefix` on a stream row can mean a local decision, an unsupported provider or a single final chunk. A received line alone does not qualify for display. Check actual application event timings separately and inspect both sets of rewrites for changes of meaning.

## Manual acceptance

- Submit an answer with a clear agreement error in Practice. A temporary Quick check may appear. Only the final answer can enter history. Mock must stay free of coaching.
- Interrupt the request after a provisional hint. Retry the same answer and confirm one committed turn. Check a refresh separately. A saved transcript can survive a reload. An untranscribed recording is held only in memory.
- Start a recap. Read or save the answers, return home, and resume in the same tab. There should be one pending request. A late result must not replace a new session.
- Test microphone permission, silence, pauses, background sounds and playback on real devices. A stuck local silence check must yield to ordinary transcription. A playback failure must leave the text available. Verify recovery after the speech service returns.
- Pending work is shared only within one server process. A client timeout cannot guarantee that an upstream call has stopped.
