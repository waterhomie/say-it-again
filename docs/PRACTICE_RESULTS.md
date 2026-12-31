# Practice feedback evaluation, 31 December 2026

This report records the first experiment. For the later prompt, display changes and held-out comparison, see [Corrections and spoken style](PRACTICE_SPOKEN_RESULTS.md).

**Decision.** Retain the tested correction and meaning checks for regression. Broad improvement in spoken naturalness is unproven. A fresh set showed a tie. The external probes showed a small decline in retention and unresolved meaning errors. These results do not justify a general release claim.

See [the protocol and reproduction commands](PRACTICE_BENCHMARK.md). All primary inputs were synthetic. Provider-backed runs used the configured `gpt-6-luna` with the local meaning model ready. There were no changes to model prompts, scoring, speech services, the UI or Coach in this experiment.

## Evidence and exposure

- The baseline was the existing local P1 working tree based on `e6c0dbb`. It included uncommitted work. It cannot be reconstructed from that commit alone. The before and final local backend snapshots have source fingerprints `43bbb94e95176d38` and `91c3f35cab127a64`. These are 16-character SHA-256 prefixes over a sorted JSON map of paths to LF-normalised file hashes for 57 backend Python files excluding tests and evaluation tools. They are not Git IDs.
- The first 124 answers were sampled twice over several revisions. The 16 boundary exercises target observed failure categories. These 140 examples may overstate generalisation. The final 24 reserve answers were written separately after freezing the main changes. Their results did not inform tuning. They remain synthetic and were not independently authored by human raters.
- Each answer produced two evaluation rows. Two shortcuts avoided the provider, leaving **326 real generation calls**. Both samples returned identical raw text for 67 of 163 provider-backed cases. Every completion and no-call case was replayed through **both** selectors. Prompts and responses were held fixed. Each of the 328 feedback results per selector was available. Rater calls and the separate final verification below are excluded.
- After a separate code audit, irregular verbs and definite object counts received additional protection. All 328 final payloads and all 632 isolated decisions under each of three model settings remained identical to the last pre-audit replay. The final comparison uses these last replays. The live captures include earlier revisions and are not a single final-build speed test.

## Paired results

Counts are events, not unique people. Multiple errors can occur in one answer. A labelled correction counts once if supported in either Top Fix or the inline edits. Wording counts exclude unchanged text. Eligible answers need correction or polishing. The final column counts cases where a clean or polish-only response was marked as erroneous.

| Split | Answers | Marked targets, before → after | Changed wording, before → after | Unexpected corrections |
| --- | ---: | ---: | ---: | ---: |
| Regression | 12 | 12 → 14 / 14 | 14 → 18 / 20 | 0 → 0 / 14 |
| Same prompt, five needs | 40 | 25 → 27 / 28 | 22 → 28 / 32 | 0 → 0 / 32 |
| Transfer | 24 | 14 → 18 / 20 | 18 → 24 / 40 | 0 → 0 / 32 |
| Confirmation | 24 | 16 → 20 / 20 | 16 → 22 / 32 | 0 → 0 / 24 |
| Longer answers and multiple references | 24 | 18 → 22 / 24 | 17 → 19 / 40 | 0 → 0 / 32 |
| Targeted boundaries | 16 | 4 → 18 / 18 | 2 → 16 / 16 | 0 → 0 / 16 |
| Fresh reserve | 24 | 16 → 16 / 16 | 20 → 20 / 32 | 1 → 1 / 32 |
| **Total** | **164** | **105 → 135 / 140** | **109 → 147 / 212** | **1 → 1 / 182** |

No previously marked target or previously displayed text was lost in these replays. By question-cluster bootstrap the descriptive differences were +21.43 percentage points for marks (95% interval +12.12 to +31.82) and +17.92 for changed wording (+11.21 to +25.24). Tuning exposure limits both estimates. Fourteen additional marks came from the targeted boundaries alone. Before the final grammar work, double replay of the 24 longer-answer examples had tied at 18/24 marks and 17/40 changes. Their later gains are regression results.

| Slice | Marked targets | Changed wording |
| --- | ---: | ---: |
| Typed | 54 → 70 / 74 | 61 → 80 / 114 |
| Simulated transcript | 51 → 65 / 66 | 48 → 67 / 98 |
| Part 1 | 38 → 42 / 42 | 39 → 48 / 62 |
| Part 2 long answer | 17 → 25 / 28 | 20 → 32 / 46 |
| Part 2 follow-up | 16 → 34 / 36 | 19 → 36 / 56 |
| Part 3 | 34 → 34 / 34 | 31 → 31 / 48 |

Both selectors matched 321/328 expected answer types and avoided rewrites on 116/116 cases where no rewrite was requested. The unchanged error in the reserve was a correction of the idiomatic “I like it quiet” to “I like it to be quiet” in one sample. No application change was fitted to this example. Five missed targets remain across `level-volunteer-fix`, `trial-lantern-walk` and `range-tent`.

## Why natural wording is still missing

Of 212 eligible events, the generator proposed changed wording in 167, called 44 already natural and copied once. The final selector still surfaced a supported alternative in five of those 44 cases. The **65 remaining omissions** consisted of 39 already-natural decisions, one copy and 25 withheld proposals. The latter were attributed to predicate checks (14), content differences (7) and qualifiers (4). Eleven of those 25 proposals received two favourable fluency ratings and warrant independent review. Blind agreement alone is insufficient to accept them.

| Final text as seen by a learner | Before | After |
| --- | ---: | ---: |
| Both reviews found an idiomatic improvement beyond repair | 27 | 31 |
| Both saw a necessary correction only | 74 | 100 |
| Both considered meaning preserved but disagreed on style | 8 | 14 |
| Disagreement on preservation | 0 | 2 |
| **Displayed** | **109** | **147** |

The 38 new displays therefore comprise 26 repairs, four agreed improvements and eight disputes. The two fidelity disputes concern the same singular-to-plural repair with “both” and “they” as evidence. Correct-but-wordy answers received 45/106 changes, up from 35/106. Answers needing repair received 102/106, up from 74/106. On the fresh reserve, both systems received only three agreed idiomatic improvements from the same 32 eligible events.

Two rubric prompts on the **same provider model** judged shuffled final texts, model drafts and controls. There were 597 pairs across batches, 531 distinct by case and text. On first ratings per distinct pair, agreement on meaning was 511/531 (κ 0.921). Style agreement on mutually preserved pairs was 259/313 (κ 0.692). Seven interrupted rating batches were retried only for missing records. Some reasonable reference answers were disputed. In the multi-reference split the two prompts both accepted only 27/40 intended faithful controls. These diagnostics cannot replace trained human raters.

## Attacking the selector independently of generation

The synthetic corpus has 282 source answers with reference material. Each proposal was supplied individually. A retained reference is counted only when that exact option reached the result. A valid different rewrite can still be useful. The direct guard rejected all 330 altered proposals in both versions.

| Selector or baseline | Faithful proposals retained / 302 | Altered proposals reproduced / 330 |
| --- | ---: | ---: |
| Always show | 302 | 330 |
| Never show | 0 | 0 |
| Local bidirectional entailment alone, threshold 0.95 | 256 | 27 |
| Original full selector | 198 | 0 |
| Revised full selector | 217 | 0 |
| Revised with no local model | 205 | 0 |
| Original with unconditional model agreement | 202 | 9 |
| Revised with unconditional model agreement | 221 | 0 |

The entailment baseline abstained on 35 faithful and 30 altered proposals without a score. The direct guard retained 177 → 202 faithful proposals. With the revised full selector, 57 faithful proposals were withheld and 28 returned other wording. Of 330 altered inputs, 210 produced no text and 120 produced different text, including 40 exact references and 80 other outputs. These 120 are review cases. Zero exact leaks does not establish safety. Fourteen rebuilt outputs differed from the baseline and were inspected separately. The known altered detail was not carried through those changes. Some rebuilds still repaired only part of an answer.

The checks protect the subject, objects, certainty, order, time, numbers and omitted clauses even when word forms change. A corrected baseline and an optional suggestion have separate checks. Time reductions keep units and approximations. Shortening a discussion of whether to do something must retain uncertainty.

## Wider transfer and response time

- [JFLEG](https://aclanthology.org/E17-2037/) had 2,988 reference slots on 747 sources. Excluding unchanged and formatting-only variants left 2,478 changed proposals. Exact retention fell from 575 to 553. Sources with at least one retained option fell from 292 to 285 of 705. The more conservative checks can discard valid spelling or inflection repairs that resemble a content substitution.
- On [PAWS-Wiki](https://arxiv.org/abs/1904.01130) the selector retained 455 → 449 of 3,536 equivalents. It still returned eight of 4,464 non-equivalents unchanged in each version, seven through the direct guard. Nine additional negative inputs received unlabelled rebuilds per version. These are out-of-domain probes, not official task scores.
- Real generation samples collected across the iteration had medians of 5.553 and 5.691 seconds and p95 of 9.521 and 11.029 seconds. The fresh reserve alone had 6.050 → 5.532 seconds median and 9.922 → 13.697 seconds p95 with 24 requests per arm. These small samples are sensitive to provider variation.
- Four warm, interleaved passes gave 1,312 local observations per revision. Median feedback processing was 4.1 → 4.1 ms. Local p95 was 42.9 → 45.3 ms. No extra generator request was added. There is no evidence here that end-to-end feedback became faster.

## Final check on the exact local build

After the safety audit, reran the complete 12-case regression split once per version with the same configured API. All 24 feedback requests succeeded. The old build marked 6/7 targets and displayed 6/10 changes, the final build marked 7/7 and displayed 8/10. Live median moved from 6.479 to 5.942 seconds, p95 from 8.789 to 10.161 seconds. With 12 requests per arm, nearest-rank p95 is the maximum. Replaying these 24 new generations on both versions yielded 12 → 14 of 14 targets and 11 → 17 of 20 displays. This repeat is separate from the main comparison and blind ratings.

A useful example on a known exercise was shortening “the reason I stopped baking bread was that…” to “I stopped baking bread because…”. The proposed text kept both the broken oven and the fact it still had not been fixed. This is the kind of gain to test on new speakers.

## Next evidence needed

Audit the 25 withheld proposals and the 39 already-natural omissions separately, using teachers who do not know the system variant. Inspect valid informal structures that the model calls errors. Include realistic typed answers, ASR transcripts, paraphrases that reorder clauses and small factual changes. Before running another trial, freeze a new independent split and set a tolerable meaning-error rate. Include a range of learners and use paired ratings on the same answer. Evidence of progress over time would require a separate learning study.
