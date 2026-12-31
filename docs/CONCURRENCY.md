# Say It Again concurrency checks

These limits apply to one backend process. Each additional worker has its own budget, queue, rate counters, voice cache, answer retry window and speech recovery state. Check the provider account's capacity before scaling out.

## Retrying an interrupted answer

For each new submission the browser generates a random 32-byte key. It sends the key as 64 hex characters in `X-Submission-Id` on `POST /api/answer` and keeps it with the pending answer so a retry after refresh can reuse it. A deliberate new submission gets a fresh key even if the wording matches. Keep this header out of logs, URLs and support reports.

The [delivery window](../backend/core/answer_retry.py) matches the key and the full validated request, including the original session. A matching retry can join running work or recover the final JSON or NDJSON result for up to 90 seconds. Only the digest and encrypted result remain in process memory after delivery. The worker holds at most 32 packets, skips responses over 128 KiB, rejects expired entries on access and periodically clears expired data. A restart, another worker, eviction or expiration may require fresh processing. Failures and unavailable coaching cannot be recovered from the window. Clients without the header retain the earlier in-flight behaviour. Rate and payload limits still apply.

## Reading the timings

When `ADMIN_TOKEN` is configured, request `GET /api/telemetry/summary` with the `X-Admin-Token` header. The summary covers the latest 500 events per worker by default. It keeps numeric measurements and known categories in memory. It excludes answer text, audio, conversations, submission keys and raw exceptions. Transport logs have a separate configuration.

- `by_event.answer-server` counts actual processing, including results completed after a browser disconnect. `queue_ms` is accumulated scheduler wait. `llm_duration_ms` sums model calls inside the worker. A timeout can end the request before the call finishes. Use `model_calls` and the failure category alongside the duration.
- Browser `answer` and `answer-error` count submission attempts. `total_duration_ms` runs through response handling. `first_feedback_ms` and `complete_feedback_ms` measure the first useful review and full review committed by React, which can happen after response handling. A Mock answer has no per-question review. `natural_display=available` means a version was present, with no inference about whether the learner opened it.
- `transcription` measures time from stopping a recording or retrying through recognition. Check `recognition` for browser, local or remote results. For a server result, `queue_ms` includes scheduler and local decoder waits. Failures before a recognizer responds can have no source. Report, retake, Coach and speech events have their own groups.
- Read `counts` for outcomes, errors and replays. Each stage in `timings` includes its own sample count, mean, median and nearest-rank p95 for successful, fresh attempts. A joined retry may wait for the original answer even though its own model call count is zero. Top-level durations include all attempts for compatibility. Browser and server counts overlap and should be inspected separately.

Run `python -m unittest backend.practice_diagnostics_test` for isolated timing, retry, expiry and privacy checks. The browser checks in `scripts/check_ui_motion.cjs` exercise actual telemetry delivery against a local test server.

## How a request is handled

- [Admission](../backend/core/overload.py) bounds concurrent POST listeners before reading uploads. With defaults there are 28 slots, with a maximum of six transcription uploads. Session creation and telemetry bypass this gate. Health checks stay on the event loop.
- [Scheduling](../backend/core/scheduler.py) counts provider calls after matching pending requests have been joined. One Part 3 turn can make two calls. Coach replies, help, transcription and requested playback take priority, followed by Practice, then recaps and Coach notes. Older requests gain priority over newer work. At most three background jobs run together, also bounded by half the capacity rounded down with a minimum of one. Speculative speech never waits for a provider slot.
- Model HTTP 429, 503 or timeout reduces the model limit by half, rounded up, once per burst. On 429 or 503, model requests receive a retry delay of 1–60 seconds, defaulting to 2 seconds. After the delay and at least ten seconds without another failure, a successful group the size of the reduced limit adds one slot. This repeats up to the configured ceiling. Already running calls keep their slots. Speech is subject to the global limit and has independent recovery.
- LLM, remote transcription and OpenAI-compatible speech use the shared pool. Other speech providers have a separate synthesis limit. Cached and matching pending clips cost no extra session synthesis allowance. Prefetch leaves the last synthesis allowance and last speech slot for playback. An intentionally skipped prefetch returns HTTP 204. Only that signal allows a waiting player to replace the same prefetch immediately.
- [SDK clients](../backend/ai_provider.py) reuse up to the configured maximum number of connections per channel. Idle connections expire after 60 seconds, and no keepalive requests are sent. Upstream servers can close connections sooner.
- With a local English [Whisper model](../backend/local_transcription.py) installed, the default path skips the shared remote channel. Only an unavailable installation can trigger a shared API attempt. Local silence, invalid input and a busy decoder never trigger uploads in this path.
- A dedicated STT pair or an explicit remote-first configuration uses one cold request to check remote speech while other recordings use the local model. A first or recovery probe has 3 seconds for uploads up to 256,000 bytes. Larger uploads and healthy channels get 10 seconds. A remote-only installation gets 35 seconds.
- After an outage, local recognition covers 120, 240, 480 and then 900 seconds between probes. Only a successful probe resets the delay. Invalid input and local contention do not reopen a failed channel. Each local decoder uses four CPU threads, with up to eight seconds to acquire a decoder. Startup loads installed resources without downloads or paid requests.
- Each operation has an end-to-end provider budget. Waiting consumes at most half of it. A timed-out SDK request keeps its slot until it actually finishes. Slow work cannot silently grow the number of active calls.
- Full queues and exhausted deadlines return HTTP 503 with `Retry-After`. Per-client or per-session rate limits use HTTP 429. A busy NDJSON stream ends with `error=busy` and `retry_after` because the HTTP headers were already sent. Only a final answer advances Practice. The learner can manually retry. No automatic LLM resubmission on overload.

| Environment variable | Default | Meaning |
| --- | ---: | --- |
| `AI_MAX_CONCURRENCY` | 10 | Hard ceiling for concurrent shared provider calls |
| `AI_MAX_QUEUED` | 12 | Waiting calls. Set to 0 for immediate rejection when full |
| `AI_INTERACTIVE_RESERVE` | 1 | Slots held for live interactions, capped below the total |
| `AI_QUEUE_TIMEOUT_SECONDS` | 12 | Maximum waiting time, also capped at half of each operation's budget |
| `LOCAL_WHISPER_DIR` | unset | Directory of an installed model. Requires faster-whisper and its local dependencies |
| `STT_REMOTE_FIRST` | false | Try the shared API first even with a local model. A dedicated STT pair always has priority |
| `LOCAL_WHISPER_WORKERS` | automatic | 2 for at least 12 visible CPUs, otherwise 1. Explicit values are limited to 1–2 |
| `STT_BASE_URL`, `STT_API_KEY` | both unset | Optional speech-only endpoint and its own key. HTTPS or loopback HTTP only. Use `TRANSCRIPTION_MODEL` for the speech model |

With both STT overrides unset, remote recognition uses the original provider. If either override is set, both must be valid. A mistaken speech endpoint cannot receive the general API key. An incomplete override disables remote recognition and leaves local recognition available when installed. These settings have no effect on the endpoint or key used for chat and speech playback.

## Repeat the checks

From the repository root, use the backend Python environment. The regular project checks run offline tests only.

```powershell
python -m unittest backend.concurrency_test backend.audio_reliability_test backend.quick_check_test
```

[Live trials](../backend/concurrency_benchmark.py) require explicit `--live` and incur provider charges. Use the same environment as the app. Tests create synthetic sessions and generate short synthetic audio in memory. They use no learner data. Output is JSON lines containing timing, status, feature presence and counts only.

```powershell
python -m backend.concurrency_benchmark --live --loopback --profile ten --rounds 2 --group 5
python -m backend.concurrency_benchmark --live --loopback --profile practice
python -m backend.concurrency_benchmark --live --loopback --profile coach --rounds 2 --pause-seconds 9
python -m backend.concurrency_benchmark --live --loopback --profile voice --rounds 2
```

`--loopback` starts a temporary Uvicorn server on a random loopback port. All clients share one IP. Without the flag, distinct simulated client addresses exercise the same app in-process. Both paths call the configured providers. An existing app instance is left alone. Audio setup calls are billable and excluded from latency results. The voice profile needs PyAV with Opus support.

| Profile | Concurrent work per round |
| --- | --- |
| mixed | One each of Practice, Coach, Recap, playback and transcription |
| ten | Two of each of those five tasks |
| text | Three recaps, three answers and two Coach replies |
| practice or coach | Ten distinct Part 1 answers or ten Coach replies |
| voice | Five different short WebM/Opus recordings |

The second Coach round continues each successful conversation with a new message and a new request ID. The optional wait between rounds simulates a pause for typing. Other profiles may repeat inputs between trials. Repeated content can produce faster provider responses.

- `ms` measures through the final response. For Practice, `first_fix_ms` measures through the first anchored correction, including provisional hints. Use loopback to time streaming because in-process ASGI testing buffers the body.
- Check `ok` even for HTTP 200. A failed stream, a duplicate recorded answer, a stats-only recap or a transcript missing test keywords fails validation. Every typed fixture contains a deliberate error. `review_complete` checks for an anchored correction and a nonempty Natural Version on a delivered answer. It cannot judge fluency or semantic accuracy.
- `health_ms` measures one concurrent health request per round. `queue_ms` is the sum across admitted calls in the round. `peak_so_far` is cumulative for the process. `model_limit` reports the current adaptive ceiling. Check `diagnostics` to distinguish local recognition from remote success.

## Follow-up measurements on 2026-12-30

These small local trials used synthetic learners, real provider calls and a temporary HTTP listener. The numbers include local service time and the upstream network. They exclude typing, microphone capture, rendering and audio playback. The machine reported 16 CPUs. Results vary by account and provider load.

### Ten simultaneous text sessions

Two bursts of ten per setting used matched tasks with different vocabulary. These were run before changing idle connection lifetime. One slot stayed reserved for live traffic. Each Practice burst admitted nine immediately, then the tenth as a slot opened.

| Metric | Original six slots | Ten slots with adaptive limits |
| --- | ---: | ---: |
| Practice requests queued | 10 of 20 | 2 of 20 |
| Practice first anchored fix, median | 3.93 s | 0.064 s |
| Practice first anchored fix in under 1 s | 8 of 20 | 13 of 20 |
| Practice final, median / slowest | 8.45 / 14.13 s | 6.70 / 9.82 s |
| Coach requests queued | 8 of 20 | 0 of 20 |
| Coach first turn, median / slowest | 4.82 / 8.96 s | 4.79 / 7.18 s |

All 40 Practice results had the expected anchored repair, a Natural Version and a retained key detail. The 40 Coach replies passed topic keyword and request-boundary checks. These checks do not establish fluency or a human rating. First-fix latency is sensitive to the proportion of typed answers with clear local hints. The remaining answers still wait for provider evidence. No local hint replaces the final review.

### Returning to a Coach conversation

Ten synthetic learners sent three messages apiece through the app. The first round opened both pools. Each subsequent round sent five requests through each pool at the same time. After pauses of 9 and 14 seconds each learner used both policies in opposite order across groups. All 30 replies arrived. Across the 20 follow-ups, 5-second idle expiry required ten fresh connections, with median / slowest response times of 5.27 / 7.37 s. With 60-second expiry no fresh connection was needed, and times were 3.31 / 4.52 s. Only connection reuse is directly attributable to the setting. Reply content and upstream time varied.

### Spoken answers and feedback quality

Five simultaneous short WebM turns followed the same upload → Practice → next-question audio path as the initial baseline. All five completed, each with its own session ID and one recorded answer. A remote HTTP 503 triggered local recognition. All five transcripts contained the test keywords.

| Cumulative time from upload | Initial median | Updated median | Updated slowest |
| --- | ---: | ---: | ---: |
| Transcript | 6.15 s | 2.19 s | 2.87 s |
| Final Practice review | 12.21 s | 11.01 s | 14.00 s |
| Next audio available | 13.07 s | 11.89 s | 15.18 s |

Both MP3 and WebM probes returned HTTP 503 from the current remote speech channel. The cause at the provider remains unverified. These voice results depend on the installed model. A remote-only installation cannot rely on them. A separate two-round WebM recognition test completed all ten recordings locally.

Two mixed bursts uncovered two filtered corrections despite successful delivery. Both were rejected by a predicate check. Narrow repairs now recognise a completed calendar year attached to the action and a counted walk with the same preposition. Repeating those bursts delivered all 20 responses, including all four anchored repairs with a Natural Version. A separate ten-session check on new examples found the expected correction and key detail in all seven deliberate errors, and no correction on three correct controls. Each turn advanced once. Its median final time was 7.50 s and its slowest was 10.13 s.

### Retest with the local model first

The shared transcription API still returned HTTP 503 on a fresh WebM probe. With `base.en` installed and no dedicated STT credentials, two rounds of five simultaneous recordings ran locally with **zero remote transcription requests**. All ten contained the expected keywords. The median took 2.10 s and the slowest took 2.92 s. Health probes took 6 and 8 ms.

In a separate burst of five independent sessions, each recording produced one answer, a complete Practice review and audio for the next question. Review and synthesis used the configured live services.

| Cumulative time from upload | Median | Slowest |
| --- | ---: | ---: |
| Transcript | 2.33 s | 3.11 s |
| Final Practice review | 7.55 s | 10.67 s |
| Next audio available | 8.55 s | 11.67 s |

These runs verify routing and delivery on one machine. The prompts, upstream response times and local CPU load can vary. The difference in review time cannot be attributed to the routing change alone. Short synthetic recordings do not establish accuracy for a real learner's microphone or a full Part 2 answer.

## Initial local baseline on 2026-12-30

Four live HTTP bursts on one machine, with the original six-slot limit. Health probes took 3 ms each.

| Load | Usable | Median | Slowest |
| --- | ---: | ---: | ---: |
| 10 mixed sessions, two rounds | 20/20 | 4.97 s | 16.51 s |
| 10 simultaneous Practice answers | 10/10 | 8.63 s | 14.21 s |
| 10 simultaneous Coach replies | 10/10 | 5.53 s | 7.29 s |

All 14 Practice results included a correction and Natural Version. Five of ten simultaneous Practice calls queued for a mean of 6.53 s among those five. Four of ten Coach calls queued for a mean of 3.76 s among those four. No capacity rejection occurred in these four bursts. The four mixed transcription results depended on local Whisper after remote HTTP 503.

A separate five-recording WebM test reduced failed remote attempts in the first burst from five to one. All ten local transcripts contained the expected keywords. Slowest times were 6.78 s cold and 3.83 s warm. Real microphones, accents, long answers and production networks were outside this test.

Five more simultaneous HTTP sessions ran a complete short spoken turn. Each uploaded a different synthetic WebM clip, submitted its own transcript for Practice feedback, checked the session ID and single recorded answer, and prefetched the next question. All five succeeded. Measured from upload, median time to transcript was 6.15 s, to final feedback 12.21 s and to playable audio bytes 13.07 s. The slowest audio was ready at 19.03 s. One remote HTTP 503 triggered local transcription for all five. These times exclude recording, device playback and reading the review.

The earlier matched, in-process trial went from 40/41 usable responses to 41/41. Reversing the order of two other trial groups showed that repeated recap inputs ran much faster under either limit. That comparison cannot establish a speedup. A six-second queue cutoff also expired one new answer. The twelve-second cutoff completed 28/28 further mixed and text requests on separate samples.

The offline 40-request test deliberately blocks the upstream. Six calls run, twelve wait and twenty-two receive a retryable refusal before generating a paid request. Releasing the upstream completes all eighteen accepted calls. A refused request then succeeds on retry. This verifies overload handling. Sustained production capacity still requires a deployment-specific test.
