# Checking feedback quality

Use the commands below from the repository root. The standard project checks are offline. They do not send recordings or issue paid requests.

## Offline checks

```sh
python -m backend.feedback_quality
python -m unittest backend.feedback_quality_test backend.quick_check_test backend.audio_reliability_test backend.recap_prompt_test
python -m unittest backend.coaching_quality_test backend.feedback_corrections_test backend.natural_version_test backend.meaning_check_test
```

The [original 100 cases](../backend/fixtures/feedback_quality.json) and [126 additional cases](../backend/fixtures/feedback_challenges.json) contain typed answers and simulated transcripts across Parts 1, 2 and 3. An audio fixture is text for testing coaching after transcription. It cannot measure microphone quality. The examples and reference labels are synthetic and have not been certified by IELTS examiners.

Each correction or polishing case has a suggested rewrite and a deliberately altered meaning. Check both directions. A guard that discards every rewrite would reject all the bad examples while helping nobody. Keep references and contrasts out of prompts.

The guard report checks the candidate against the original in isolation. A live response can also provide independently checked corrections and a conservative alternative. The final review can therefore differ from this isolated check.

## Optional local meaning check

Use the backend's Python environment and run these commands once in the checkout that serves the app.

```sh
python -m pip install -r backend/requirements-meaning.txt
python -m scripts.prepare_meaning
python -m scripts.prepare_meaning --check
```

Setup verifies the pinned [quantized English entailment model](https://huggingface.co/MoritzLaurer/DeBERTa-v3-xsmall-mnli-fever-anli-ling-binary) and tokenizer against both checksums. The default installation is shared across checkouts at `~/.cache/say-it-again/meaning/<revision>`. Set `LOCAL_MEANING_DIR` to choose a specific directory. If neither an override nor the shared directory exists, the runtime can use a complete legacy `tmp/meaning/deberta-xsmall` installation. To migrate offline, run `python -m scripts.prepare_meaning --from-dir <existing-dir>` with a directory containing the tokenizer and `onnx/` files. The `--check` command tests local entailment in both directions on two synthetic pairs. Restart the backend after setup and check the loaded model state under **System check**. Neither setup nor the check sends learner data.

## Repeatable comparisons

Use the [Practice benchmark](PRACTICE_BENCHMARK.md) for same-question comparisons, controlled meaning changes, frozen transfer cases and exact completion replay. The twelve examples below have already informed development. Treat them as regression cases.

The [previous holdout](../backend/fixtures/feedback_holdout.json) remains separate from the default benchmark. The first command checks references and altered controls offline. The second sends the synthetic questions and answers to the configured provider and incurs charges. After it completes, the last two commands score the latest review run offline.

```powershell
python -m backend.feedback_quality --holdout
python -m backend.feedback_benchmark --live --holdout --stream --review
$latest = Get-ChildItem tmp -Filter 'feedback-*.review.jsonl' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
python -m backend.feedback_quality --holdout ($latest.FullName.Replace('.review.jsonl', '.jsonl'))
```

Open the shuffled `.review.jsonl` file first. Judge meaning against the original, checking who did what, timing, numbers, negation, conditions and certainty. Mark ambiguous cases separately. Only then compare spoken naturalness for pairs that preserve meaning. Consult `.key.jsonl` last. Identical drafts and final versions share an entry. Controls stay out of generation prompts. The CLI captures pre-filter drafts only for synthetic holdout review. Keep the files in the ignored `tmp/` directory.

The aggregate report separates proposals, selection paths, guard reasons, response versions and corrections visible in the returned feedback. An initial guard rejection can still end in a successful recovery. Count the final outcome before calling it a lost rewrite. Check actual rendering through browser diagnostics. Independent human review is needed to assess learning quality. Retire any example used to tune a rule from future independent evaluations.

## How the selector checks meaning

Practice still requests a single coaching completion. If the literal check rejects a paraphrase, the selector checks concrete details such as who did what, numbers, time, stance, conditions and exceptions. Some straightforward changes can be verified locally by rule. Less literal alternatives require model support in both directions. A high score cannot override a conflicting detail. Comparing a proposal with the original in only one direction can miss an omitted fact or an invented one.

For a style suggestion, keep only independently supported sentences. For a known grammar error, require the entire proposed version to agree with the verified repairs. Optional wording alone can never establish a correction. The selector may still withhold a valid rewrite when the speaker, clause boundaries or context are unclear.

When a shorter sentence uses a pronoun, compare what it refers to. For example, “one” can stand for a previously mentioned snack. A second snack, a different location or an intervening person can change that reading. Resolve a repeated expression only when the original identifies its referent. Check earlier sentences against the text the learner will actually see. A discarded suggestion cannot supply context.

Check the speaker's intent separately from the action. “Some drivers choose to avoid busy roads” says that the drivers make a choice. In reported speech, “giving us the information that the train would be late” can become “telling us that the train would be late” only if the recipient and the statement agree. The same substitution would break “the information that we needed”.

When a speaker describes a route, keep the direction and destination. “We headed toward the bridge” does not imply that we reached or crossed it. In a transcript, “Every Tuesday, every Tuesday evening” can be a restart. Keep the more precise second phrase. Repetition can also be deliberate, as in “I kept waiting and waiting”.

For a recorded answer, an immediate restart such as “I called twice, twice because the line was busy” can become “I called twice because the line was busy” when the suggestion keeps the rest of the sentence intact. Keep both counts in “I called twice, twice as often as him”. This rule affects the optional version only. The original transcript remains visible.

Check an idiom in its sentence. “We were required to leave at six” and “We had to leave at six” preserve the obligation and the deadline. “We could leave at six” changes the obligation. “We had to arrive at six” changes the action. A supported change of phrasing must leave the other facts intact and pass the local check in both directions. The same rule applies when the model quotes a verb and its object as a correction. For example, a suggestion to say “playing tennis” cannot justify switching to a different sport or a different partner.

Check linked edits together. “I spent a short time planning and much longer practising” still says which activity took more time and by how much in relative terms. Dropping “much” weakens that claim. “Get the bus” and “take the bus” are both ordinary English. Switching between them alone adds little. If the suggestion also shortens “go there on foot” to “walk there”, verify the full sentence before offering it as optional wording.

For some repeated constructions the selector can rebuild a shorter sentence from the learner's own words. Keep markers such as “used to”, “possibly” and “would be willing to”. If the model labels the same stylistic edit twice as an error, require an unambiguous original span and independent evidence for the edit. A descriptive paraphrase needs support both in isolation and in its sentence. The result can still appear as optional wording without creating a Top Fix.

Test shortening and factual accuracy together. For example, “We spent quite a long period of time washing cars” can become “We spent quite a while washing cars”. Dropping “quite” leaves the duration unclear. Changing “washing” to “renting” changes the activity. A high score for the whole sentence cannot justify either change. Run each example with its original input type, since a transcript can include hesitation sounds that the speaker would omit when practising the new version.

Keep the strength of an opinion attached to the right detail. Changing “a bit noisy” to “slightly noisy” can preserve the speaker's view. Removing “a bit” or moving it to “cold” changes that view. When removing “the process of” in “I found the process of taking photos with my phone quite difficult”, keep the activity, the phone and the speaker's assessment in the result.

To investigate a missing version, first check whether the model provided a distinct proposal. For a well-supported proposal, replay the same synthetic reply and check three steps. Was the suggestion eligible for a style review? Could the checker align the action, participants and qualifiers? Did the local model support the change in both directions? In an offline test, mocking a perfect score can isolate the last step. Pair that test with altered facts, and verify that the altered version is still rejected.

The backend never downloads a model during practice. The first disputed rewrite can take longer while the CPU model loads. The backend caches the model in memory, without caching answers or their scores. Missing files, busy inference, runtime errors and overlong model inputs leave conservative checks in effect. These checks also work on installations without the optional dependencies.

## What the learner sees

Practice uses a single coaching completion. Clara can mark up to six distinct issues and explain one Top Fix. A verified correction can still appear when the model leaves out the rewrite or the whole rewrite fails a meaning check. The Changes tab distinguishes corrections from optional wording. Mock does not show coaching.

The [rewrite instruction](../backend/feedback_prompts.py) separates grammar from conversational style. With no errors, Clara still looks for a roundabout phrase, needless repetition or an awkward word combination. The preferred edit changes that part and keeps the rest of the speaker's reply. A new synonym or contraction alone is not a coaching goal. A clear, brief reply can stay as it is.

The prompt asks for the complete changed answer when the model finds a fix or a clear improvement. It requests `ALREADY_NATURAL` for an error-free, conversational reply and `NONE` when the model is unsure. When a proposal mixes grammar and style, `MINIMAL_REWRITE` supplies a second version with just the fixes in the same request. For example, if a proposed rewrite turns “sometimes” into “always”, the grammar correction can still survive without changing the frequency.

Shortening “He gave me the information that the train was early” to “He told me the train was early” requires the same speaker, listener and reported fact, plus strong support in both directions. Check duration fixes in context too. “For two nights” counts nights, while “for two night shifts” counts shifts. “On Tuesday afternoons” describes a routine. Changing it to “on Tuesday afternoon” can turn it into a single event.

For prompt comparisons, track exact copies, explicit verdicts and changed proposals separately. Review the wording that actually reached the learner against the original answer. Replacing a copy with a status word reduces copies without teaching a new expression. Include already fluent answers to catch needless changes and check known grammar errors independently.

Check the learner's claim when removing repetitive framing. For example, reducing “In my opinion, I think it might help” to “I think it might help” keeps both the speaker and the uncertainty. “It will help” loses both. “I might consider going” leaves the decision open, and “I did mention it” stresses the action. Preserve those distinctions even when the shorter versions score highly for similarity. Likewise, asking for permission does not mean the speaker received it. A correction after “didn't” can restore the base verb while keeping the action negative and in the past.

For a long answer, the selector can combine independently checked sentences from a spoken proposal and a verified alternative. If two proposals conflict at a known error, an independently validated alternative can replace the unsafe one.

When the model explicitly accepts a clean answer, the app may offer a shorter alternative for multiple wordy constructions or a redundant frame that costs at least three words. The alternative must save at least three words in total, pass the same checks and stay optional. An interrupted request or a missing proposal alone never triggers this shortcut.

## How to read the results

- Each key in `fixes` identifies a unique original span. Its list contains accepted substitutions. The evaluator compares the changed words at their original positions. A matching quote with the wrong new verb earns no credit.
- `repairs.covered / repairs.expected` counts fixes visible in either Top Fix or the inline corrections, once per labelled repair. `multi_error.fully_marked` counts answers where every labelled issue was covered. Optional wording earns no correction credit. Inspect unlisted alternatives manually.
- Review clean and polishing answers for false positives. Report this rate over control answers with a genuine review. Count unavailable responses separately.
- The Natural tab appears for a checked rewrite. `already_natural` requires an explicit, consistent verdict. `not_provided` includes an absent proposal, an echo of the original, or an inconsistent verdict with no usable proposal. `withheld` means the checks did not yield a usable version. `unavailable` means feedback failed. A missing status can belong to a previous release, a locally handled response or a non-coaching turn. Keep these cases separate.
- For a prompt experiment, first review the original answers without seeing any suggestions. Separate clear opportunities from borderline cases and replies that already sound natural. On synthetic data only, compare the model's explicit verdict, unchanged replies, actual proposals and the final checked text. Count an improvement only if the learner can see it and the meaning is intact. A lower count of `ALREADY_NATURAL` alone can hide more echoes or rejected suggestions.
- For a blind review, randomise the order and hide versions, timings and reference text. Give reviewers the question, answer and candidate. Ask them to check facts and intent first, residual errors second and conversational wording last. Report both availability and the fraction of required answers with a usable rewrite. A polished rewrite that changes a fact fails. Cases marked `rewrite_optional` may reasonably stay unchanged.
- For a selector change, replay each synthetic completion through both versions and compare the displayed text, protected facts, correction coverage and edit labels. Separately time fresh paired calls with the same prompt, alternating which version goes first. Record incomplete requests separately. Report warm local processing time separately from the wait for the full coaching response. Keep repeated trials distinct from unique exercises and keep development cases separate from new ones. Never record learner responses or credentials for this comparison.
- Review each explanation against its own correction. It should name a clue in the answer and tell the learner when to use the corrected form. Do not transfer an explanation if the selected error changes.
- For comparisons, use the same synthetic inputs and alternate request order. Count missing results in the quality denominator. Compute median and 90th-percentile times on pairs where both versions received a usable response. List failed requests separately. Keep examples used for tuning separate from unseen evaluation cases.

## Optional live checks

These commands explicitly send synthetic questions and answers to the configured model and can incur charges. The short run exercises a grammar error, a style improvement and a clean control. Use the last command only for a full sweep.

```sh
python -m backend.feedback_benchmark --live --cases bakery-shift quiet-train camera-loan
python -m backend.feedback_benchmark --live --cases keys-by-door train-choice paper-lantern borrowed-car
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
