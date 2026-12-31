# Practice corrections and spoken style, 31 December 2026

The [first experiment](PRACTICE_RESULTS.md) counted any complete rewrite, including ordinary grammar repairs. We now ask a second question. Once an answer is grammatically correct, would a tutor still teach the learner something useful about how to say it?

**Decision.** Keep the distinction between necessary corrections and optional wording. Retain the configured generator `gpt-6-luna`. The comparison with `gpt-6.1-terra` is diagnostic. Neither the synthetic examples nor the automated reviews can establish a general improvement for learners.

## What changed

- The [Practice prompt](../backend/feedback_prompts.py) asks for explicit repairs, then a separate check of spoken phrasing in the same completion. It allows plain repairs when the rest is already conversational. It no longer asks the model to write a second full copy of the answer.
- The [feedback payload](../backend/answer_feedback_service.py) reconstructs **Corrected** from supported edits that refer to the original. A rejected paraphrase can still leave the student with usable corrections. A correction can be incomplete. **Changes** distinguishes those marks from optional wording. **Natural** shows a distinct phrasing when available. The [view selection](../frontend/src/utils/feedbackView.js) also supports existing sessions.
- The [selector](../backend/natural_version.py) checks a proposed paraphrase against the repaired answer where appropriate. A safe improvement in one sentence can survive rejection of another when all repaired sentences remain intact. A reported quotation with an extra boundary word can be recovered for marking only when the proposal and an independent local rule confirm the same change. Such a match cannot authorise a full rewrite.
- The [benchmark](PRACTICE_BENCHMARK.md) separates mixed errors, awkward correct answers, repair-only answers and clean controls. The model receives no reference answer or expected edits. A plain fix, a cosmetic difference, a missing response or a disagreement receives zero spoken-style credit. A higher tab count carries no credit by itself.

## Reading the numbers

**Marks** count expected edits shown in Top Fix or inline. Each edit counts once even if shown twice. **Spoken gains** count only the mixed and polish cases where both raters preferred the final wording to the minimal grammatical correction, with the meaning intact. They include missing suggestions in the denominator. **Preserved** uses the full `natural_version` payload when present, including plain fixes sent for older clients. The number of alternatives actually shown under Natural can therefore be smaller. We check the separate Corrected view against minimal repair keys as well.

The two automated raters, `gpt-6.1-sol` and `gpt-6.2-sol`, received different instructions, shuffled synthetic texts and no run or model labels. Identical questions, inputs, minimal corrections and suggestions could reuse the exact same votes. Disputed votes stayed disputed. Raters from the same family may share biases. No human review or real student audio is implied.

All live comparisons rotated the arm order within each item and shuffled the questions. Successful durations cover Practice feedback including provider and local selection. They exclude transcription, audio, the recap and offline evaluation. The 95th percentile uses the nearest rank. The seed determines order only.

## Reserved questions and replication

Each of 24 synthetic questions ran once per arm, then once again in a different order. These included 16 style opportunities, 19 gold edits, eight answers requiring no correction and four long stories. The two rounds test repeatability on the same prompts. The second round used the exact final build. Both runs remain in the results.

| Arm | Available | Marks | Spoken gains | Preserved | Median / p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| First, before Luna | 24/24 | 17/19 | 1/16 | 12/13 | 5.17 / 10.40 s |
| First, new Luna | 24/24 | 17/19 | 3/16 | 12/12 | 5.43 / 8.31 s |
| First, new Terra | 24/24 | 17/19 | 4/16 | 13/13 | 4.70 / 7.61 s |
| Repeat, before Luna | 23/24 | 16/19 | 1/16 | 13/13 | 6.49 / 13.22 s |
| Repeat, final Luna | 24/24 | 16/19 | 1/16 | 12/13 | 6.40 / 8.29 s |
| Repeat, final Terra | 24/24 | 17/19 | 5/16 | 12/12 | 5.65 / 8.19 s |
| Both, before Luna | 47/48 | 33/38 | 2/32 | 25/26 | 6.03 / 13.05 s |
| Both, new Luna | 48/48 | 33/38 | 4/32 | 24/25 | 5.78 / 8.31 s |
| Both, new Terra | 48/48 | 34/38 | 9/32 | 25/25 | 5.09 / 8.19 s |

There were zero unexpected marks on 16 clean or polish answers per arm. The new default gained two successful rewrites across 32 opportunities, with no loss of a prior win. Resampling whole questions 4,000 times gave a descriptive 95% interval of 0 to +15.62 percentage points. The two added wins each occurred only once. One of 16 eligible questions improved on both attempts under each Luna version, versus three under Terra. Terra won six cases against new Luna and lost one (+15.62 points, interval +3.12 to +31.25). The sample is small, the raters are automated and no default switch was made.

The default generated 11 suggestions that both judges liked on eligible items, up from nine. Seven did not survive as qualifying improvements. On the first pass, the selector rejected two concise rephrasings and a shorter decision phrase with a tense change. The final display exposed seven distinct Natural alternatives over the two rounds. Six received both votes for preserving the meaning, and four met the stronger style criterion. For Terra the figures were 11, 11 and nine.

**Specific failures.** All three arms missed two past-tense marks in both rounds. The default model sometimes supplied these in the raw proposal but the local checks did not establish the tense. One second-round Luna response also treated a missing singular ending as already natural. One before-Luna request returned no feedback, so equal totals hide one correction gained and one lost. A Luna rewrite in the repeat shortened a phrase about deciding but retained a tense error. Both judges marked its style worse. The same deletion of *simply* from *simply by observing* occurred in an old and a new answer. One judge in each case saw a possible loss of emphasis. These two texts were identical and share the same disputed votes. The reserved results were not used to tune the code.

The formal series comprised 468 requests across six comparisons and returned 467 usable responses. All 468 attempted exactly one model call. The one unavailable response counts against quality and availability. It has no success latency. We separately ran 96 pilot generations on development data. Five earlier connection failures ended an exploratory run. A later TLS interruption during supplementary grading was retried from saved results. These incidents and grading calls are excluded from the formal timing table. We checked all 468 captured payloads and 160 additional replays through the frontend view functions for version separation, marked corrections, unavailable states and Mock suppression.

## Development and regression evidence

The first three paired Luna runs comprised 120 distinct synthetic answers to 72 questions. The later arms were taken at successive checkpoints. The development results include tuning exposure. The final replay uses the same completions as the new runs with the final parser and selector. It adds no timing evidence. The 24 reserved items in this table are the first round from the independent comparison above, not extra data.

| Luna on the first 120 answers | Marks | Spoken gains | Preserved | Unexpected marks on clean or polish cases | Median / p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Before, live | 78/88 | 13/72 | 57/58 | 0/52 | 5.49 / 10.40 s |
| During development, live | 82/88 | 25/72 | 62/62 | 0/52 | 6.13 / 11.35 s |
| Final logic on new captures | 86/88 | 30/72 | 68/68 | 0/52 | Replay |

The largest change occurred on the 44 answers combining a grammatical error and awkward wording. Seven earned a spoken gain before, 17 during development and 22 under the final replay. For the 28 correct but awkward answers the counts were 6, 8 and 8. The final logic exposed 67 Corrected views and 35 Natural views. Of the 67 corrections, 66 matched the minimal answer after normalisation. One retained a tense error. Showing a corrected answer is helpful even if the selector cannot establish that a paraphrase is safe.

| Split and generator | Marks | Spoken gains | Preserved | Live median / p95 |
| --- | ---: | ---: | ---: | ---: |
| 64 mixed controls, before Luna | 40/44 | 9/32 | 29/29 | 5.56 / 9.50 s |
| 64 mixed controls, new Luna | 44/44 | 14/32 | 36/36 | 6.67 / 11.05 s |
| Same new captures, final replay | 44/44 | 16/32 | 37/37 | — |
| 32 varied answers, before Luna | 21/25 | 3/24 | 16/16 | 5.99 / 10.71 s |
| 32 varied answers, new Luna | 21/25 | 8/24 | 14/14 | 6.61 / 11.96 s |
| Same new captures, final replay | 25/25 | 11/24 | 19/19 | — |
| 32 repeated, before Luna | 21/25 | 2/24 | 15/15 | 6.13 / 8.47 s |
| 32 repeated, new Luna | 24/25 | 7/24 | 17/17 | 5.98 / 9.29 s |
| 32 repeated, new Terra | 25/25 | 13/24 | 18/18 | 5.65 / 8.05 s |
| Repeated Luna captures, final replay | 25/25 | 9/24 | 19/19 | — |
| Repeated Terra captures, final replay | 25/25 | 14/24 | 19/19 | — |
| 12 targeted regressions, before Luna | 10/14 | 0/9 | 5/5 | 8.10 / 14.23 s |
| 12 targeted regressions, final Luna | 14/14 | 3/9 | 7/7 | 7.72 / 25.90 s |
| 12 targeted regressions, final Terra | 14/14 | 5/9 | 8/8 | 6.09 / 7.92 s |

The 12 targeted cases deliberately revisit development questions, including revised controls. Their p95 is the slowest single answer. The 25.903 s Part 2 response spent 25.789 s in the model request, with one call and no scheduling wait. Five interleaved warm offline passes over each Luna arm's own 24 reserved responses measured local median / p95 of 8.7 / 98.9 ms before and 10.8 / 107.2 ms after. This is a warm processing check under different generated replies. Neither it nor the small provider samples establish consistently faster responses.

## Checks on meaning

The revised [534-case suite](../backend/feedback_suite_test.py) includes 398 faithful proposals and 426 misleading ones for isolated selection. With local inference ready, 261 → 268 faithful proposals were returned exactly. None previously kept was lost. No misleading proposal was returned verbatim. In both builds 248 were withheld completely and 178 generated other text. The latter require separate review. Simulating unconditional semantic support kept 272 faithful proposals, and unavailable inference kept 246. Neither simulation passed a misleading proposal verbatim. In a comparison using only a bidirectional entailment threshold of 0.95, 323 faithful proposals passed along with 41 misleading ones. The threshold had no score on 58 faithful and 53 altered proposals. Those were withheld.

On the pinned [external probes](PRACTICE_BENCHMARK.md#external-checks), all 10,478 aligned direct decisions and outcome categories were unchanged. JFLEG retained 553/2,478 changed slots and at least one alternative on 285/705 eligible sources. PAWS retained 449/3,536 equivalent proposals and still accepted 8/4,464 non-equivalent proposals verbatim. Another nine negatives received rebuilds for which PAWS provides no label. These failures limit generalisation even though internal contrast tests passed.

Two blind model passes assessed the reconstructed texts with controls. All 178 alternatives to misleading inputs (174 distinct answer and suggestion pairs) in each build received two votes for preserved meaning. In the final build, at least one rater marked 25 of those alternatives worse than the minimal correction. Both did so on the same ten as before. These ten retained at least one grammar problem. In this probe the selector received no verified repair list. Its ability to avoid changing meaning alone does not guarantee a good lesson. On the positive side, all 55 different alternatives to faithful proposals in the final build received two votes for preserved meaning. Three received two votes for worse expression.

## What to read on screen

A real synthetic café example illustrates the two jobs. The required change was *go → went*. The spoken alternative separately shortened *for the purpose of showing* to *to show*. Another example replaced *made a phone call to* with *called*. We do not treat either long phrase as a grammar error.

On the final replay of the first 120 answers, 30 of the 35 visible Natural alternatives qualified on the predeclared style metric. Three were outside the intended style population and two did not win both votes. The two other answers without a clear gain included *as well → too*. This is why neither the presence nor absence of the tab should be interpreted as a grade.

There were 28 grammatical but awkward answers. The new generator classified 15 as already conversational and produced 13 candidates. The final selector withheld four of those candidates. Of nine visible alternatives, eight earned two votes for a real improvement. The corresponding group with both grammar and phrasing issues received 44 proposals and produced 23 visible alternatives, 22 of which earned credit.

## Reproducibility and limits

The [suite commands](PRACTICE_BENCHMARK.md#live-captures-and-paired-replay) run on the current synthetic fixtures. Private captures, prompts, raw responses, external data and review keys stay outside version control. Snapshot identifiers below are short hashes of sorted runtime file hashes with normalised line endings. They are local experiment identifiers, separate from Git commit IDs.

| Stage | Runtime hash prefix | Fixture hash prefix | Order seed |
| --- | --- | --- | ---: |
| Original Luna baseline | `91c3f35cab127a64` | Matched within each run | Same block |
| Mixed, first trial | `c4adae62bc8da33a` | `79d4a070` | 4123 |
| Varied, first trial | `5df88b82c22a0601` | `085d5f13` | 6149 |
| Varied, repeated | `4a41a55ff5ee2377` | `085d5f13` | 2605 |
| Reserved, first trial | `c441fc81b10e3472` | `578e2b4e` | 2737 |
| Targeted regression | `36ff7d14e752d572` | `75761ff5` | 2905 |
| Reserved, repeated | `36ff7d14e752d572` | `578e2b4e` | 4421 |

The combined offline revision starts with `a4a31f2b`. The first mixed and varied trials predate corrections to reference and contrast labels. Their current fixture hashes start with `3ed77584` and `78b71215`. Two original mixed inputs also changed. Preserve the original denominators and labels in those historical trials. Keep the different revisions apart when replaying. The additional misquotation recovery changed no structured feedback in either new arm of the first reserved run when all 48 captures were replayed on the final code.

Reviewers raised questions about several reference controls, including whether a night train preserved sleep duration or sleep quality, whether cheaper purchases were cheaper for this particular speaker, and whether carrying a camera always means the same thing as having it with you. These were separate from the generated answers. Results retain disagreements and do not imply that automated review is an infallible judge.

The full project check, frontend smoke test and production build passed. Scripted local browser checks covered narrow widths including 320, 375 and 393 pixels and desktop at 1440, earlier feedback, draft recovery and reduced motion. These used a fake backend. A stress sequence playing both variants and advancing immediately can reach the existing three-clip per minute default. We verified the individual playback actions in separate flows. No voice service, rate limit, Mock, Coach, deployment setting or default model was changed.
