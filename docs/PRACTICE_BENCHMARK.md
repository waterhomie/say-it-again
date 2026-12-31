# Practice feedback benchmark

Use this benchmark to decide whether a change helps learners express their own ideas more naturally. It measures the final structured Practice feedback after transcription. Recognition quality, UI rendering, IELTS bands and learning over time require separate evidence.

[Read the first comparison](PRACTICE_RESULTS.md) and [the follow-up on corrections and spoken style](PRACTICE_SPOKEN_RESULTS.md). A larger number of displayed rewrites alone is insufficient evidence of improvement.

## A first run without API charges

From the repository root in the backend environment, run

```powershell
python -m unittest backend.feedback_suite_test backend.feedback_evaluation_test backend.feedback_quality_test backend.meaning_check_test
python -m backend.feedback_suite all --selector actual --review-rebuilt
python -m backend.feedback_suite all --baselines
```

The selector prints the local meaning model status and the path to a JSON snapshot in the ignored `tmp/feedback-eval/` folder. Save the baseline before editing the selector. After the edit, pass the printed path in place of the example below.

```powershell
python -m backend.feedback_suite all --selector actual --against tmp/feedback-eval/before.selector.json
python -m backend.feedback_suite all --selector unavailable
python -m backend.feedback_suite all --selector agree
```

The comparison rejects different case digests, local model states or selector settings. A leaked contrast or a lost exact reference produces a nonzero exit code. It lists changed rebuilds for review. Passing these checks never certifies a rebuilt sentence. Check the status is `ready` when comparing with a model-enabled run. The other two modes simulate a missing model and a model that agrees with every pair.

## What is in revision 2

| Split | Sources | Purpose |
| --- | ---: | --- |
| development | 226 | Original regression set with 152 paired controls |
| regression | 12 | Prior live holdout, now available for diagnosis |
| levels | 40 | Eight prompts, each with five needs, from insufficient evidence to a fluent answer |
| transfer | 24 | First new questions after the initial selector freeze |
| confirmation | 24 | Additional questions, including unclear transcripts and clarification requests |
| range | 24 | Longer spoken answers and two acceptable references for each of 20 rewrite cases |
| boundaries | 16 | Eight targeted pairs that separate repairs from plausible false corrections |
| reserve | 24 | One example per phase, input type and need (repair, polish, fluent). Six long answers with at least 120 words |
| mixed | 64 | Sixteen situations, each with the same facts expressed in four ways. Vary grammatical errors and wordiness independently |
| spontaneous | 32 | Thirty-two separate situations. Includes eight longer stories, informal answers and hedges |
| field | 24 | Additional synthetic situations written after freezing the language changes. Includes four 120+ word stories and four already fluent answers |
| risks | 24 | One faithful and three altered proposals per source across 23 risk types, offline only |

The eleven generation splits contain **510 unique synthetic answers**. The additional risk sources bring the total to 534. The 378 sources with reference material yield 398 intended faithful proposals and 426 misleading ones. Audio inputs simulate transcripts. References are evaluation examples and never go to the generator. In isolated selector probes, exact retention measures the fate of a particular proposal. In live evaluations, judge any other faithful phrasing on its merits.

For `mixed`, `spontaneous` and `field`, the `corrected` field gives the same answer with only necessary repairs. It is an evaluation key, independent of the corrections the app actually found. Compare meaning with the original and spoken style with this corrected baseline. Score style opportunities on the `mixed` and `polish` rows, including absent rewrites. Use `repair` and `clean` to detect needless editing. Keep all four variants of a situation together when resampling. The 64 rows of `mixed` represent 16 independent questions.

The Practice review exposes `corrected_version` from independently verified patches. When `correction_only` is true, older clients still receive the full sentence under `natural_version`. The current UI shows it once under Corrected. The historical `shown` count measures full responses, including plain repairs. Use `corrected_view` and `natural_view` to estimate which tabs are available. Only the blinded style evaluation can establish whether a wording change helped. Review the count of opportunities even when a tab is absent.

After the first two runs we revised the night-train reference to preserve the amount of sleep, retained the speaker in a price comparison and fixed the grammar of two negative controls. Treat those earlier splits as different revisions. The comparison tool rejects a changed digest. Never transplant scores or a reference from another revision.

The [manifest and checks](../backend/feedback_suite_test.py) pin all splits by content, detect repeated source text and questions across splits, and verify the labelled repairs. All splits have now been seen. Use them for regression. For the next independent evaluation, freeze the model, code, settings, metrics and promotion rules first. Author new questions separately, screen for overlap, lock the keys before opening outputs, then report the whole run, including failures. Never tune on a result and continue to describe it as unseen.

## What to measure

1. **Fidelity.** Inspect actor, ownership, quantity, timing, units, polarity, conditions, scope, causal direction, stance and certainty in both directions. A missing claim is a failure even if everything left is true. Compare the direct guard, the actual displayed text and fallbacks separately. A rebuilt response to a deliberately altered proposal always needs review. Check disagreement cases even when both totals are unchanged.
2. **Correction.** Count each expected edit once across Top Fix and inline marks. A natural version alone earns no correction credit. Inspect each loss, extra correction, incomplete repair and explanation. Correct informal speech and stylistic preferences belong outside grammar marks. Do not invent an answer to an off-topic or insufficient response. Missing feedback counts as a miss.
3. **Naturalness.** Report fluent improvements, necessary repairs alone, equally good alternatives, worse rewrites and disputes separately. Split correct but awkward answers from answers with grammar mistakes. Count already-natural verdicts, copies and filtered proposals separately when nothing is displayed.
4. **Cost and wait.** Include request failures in availability. Report the median and nearest-rank p95 of successful provider-backed feedback. Exclude local shortcuts, replays, ASR, playback and reports. Audit provider calls and measure local overhead with repeated, interleaved warm replays. Investigate new requests, failures or more than 100 ms additional local p95. Independent live batches include provider variability.

For a release, investigate any newly lost repair, false correction, lost reference or unresolved contrast. A confirmed changed claim blocks approval. Require evidence of useful faithful improvements on fresh inputs before making a general quality claim. An inconclusive fresh result stays inconclusive even when regression scores improved.

## Live captures and paired replay

Only the command with `--live` sends synthetic examples to the configured provider and incurs charges. Use an authorised local test profile. Never put keys in command arguments. The combined corpus and risk probes are offline only. Use single splits for live runs. Alternate revisions and repeat with a different seed. The seed controls order, not model randomness.

```powershell
python -m backend.feedback_suite levels --live --seed 1291
python -m backend.feedback_suite levels --score tmp/feedback-eval/a.live.jsonl
```

Use actual printed paths. Process **each capture on both revisions** with the same evaluation harness. Keep the two sources separate. Capture A yields A-before and A-after. Repeat on capture B. A replay verifies the original prompt hashes and whether the model was called. It evaluates final feedback only. It cannot measure network speed or validate streaming previews.

```powershell
python -m backend.feedback_suite levels --replay tmp/feedback-eval/a.live.jsonl
python -m backend.feedback_suite levels --compare a-before.jsonl a-after.jsonl --compare b-before.jsonl b-after.jsonl
python -m backend.feedback_suite levels --blind a-before.jsonl a-after.jsonl b-before.jsonl b-after.jsonl
```

Matching rejects changed prompts or completions, duplicated batches, incomplete IDs, different provider models and mixed local model states. The paired report shows gains and losses. Its descriptive 95% intervals use 4,000 bootstrap samples of whole questions, keeping variants, repeated responses and correction targets together. There is no interval for one question or no discordant cases. Correlated samples and tuning exposure limit interpretation. For a changed prompt, use separate live requests for each revision and compare the resulting runs with `--blind`. A reprocessed response to a different prompt cannot establish how the new prompt performs.

## Blind review

Give each reviewer the shuffled review file and a blank form. Withhold the matching `.key.jsonl` file until both forms are complete. Sources, control labels and model identities stay hidden. Each pair has a digest and one number. Duplicates within a case share a single entry.

```powershell
python -m backend.feedback_ratings review.jsonl --template a.jsonl
python -m backend.feedback_ratings review.jsonl --template b.jsonl
python -m backend.feedback_ratings review.jsonl --ratings a.jsonl b.jsonl
```

To report all opportunities, including missing suggestions, supply exactly the same runs and order used to generate that review. For example, after capturing two runs on `mixed`, run

```powershell
python -m backend.feedback_suite mixed --blind old.jsonl new.jsonl
python -m backend.feedback_ratings review.jsonl --ratings a.jsonl b.jsonl --suite mixed --runs old.jsonl new.jsonl
```

Use the newly printed review path and forms filled for that packet. The report verifies displayed text, checks the source answers and keeps grammar controls separate. A suggestion identical to the minimal correction cannot earn style credit even when two raters mark it improved. `preserved` requires both raters to agree on meaning. Either rater flagging a changed claim puts it in `possible_drift` for inspection. These are overlapping diagnostics and must not be added together.

Use `changed` for any invented or omitted claim and `unclear` when preservation is uncertain. Only for preserved meaning use `improved` for more idiomatic speech beyond necessary repairs, `repair` for grammar alone, `equal` for interchangeable phrasing, or `worse` for poorer speech. Grade against the learner's answer. Read the flagged controls and adjudicate disputes. The scoring tool checks item identities and completeness, reports agreement and Cohen's kappa separately for meaning and style, and lists disagreements. Two prompts sent to the same model are a diagnostic. Independent human reviewers and consented learner data are needed before generalising.

## External checks

The design takes inspiration from [CheckList behavioural testing](https://aclanthology.org/2020.acl-main.442/). The external probes run locally on pinned files. They bypass the provider and have no question, learner audio or verified grammar marks. They measure transfer of a *selector* and do not produce official corpus task scores.

- [JFLEG](https://aclanthology.org/E17-2037/) offers multiple fluency references. Supply the five raw test files from the [pinned revision](https://github.com/keisks/jfleg/tree/ee06ff806a208aba815ac45313f4e750a48330a5/test). Respect its noncommercial licence. Count both changed slots and distinct references after separating unchanged and formatting-only rows.
- [PAWS](https://arxiv.org/abs/1904.01130) tests paraphrases with high lexical overlap. Supply the [pinned PAWS-Wiki labelled test parquet](https://huggingface.co/datasets/google-research-datasets/paws/tree/161ece9501cf0a11f3e48bd356eaa82de46d6a09/labeled_final) and install DuckDB in an evaluation environment only (tested with 1.4.4). A different rebuilt sentence has no PAWS label.
- [Cambridge Speak & Improve](https://researchdatasets.cambridge.org/datasets/speak-and-improve-corpus-2025) is a candidate for a future learner-speech evaluation subject to its terms. It was not used in this comparison.

```powershell
python -m backend.feedback_external --jfleg path/to/test --paws path/to/test.parquet
```

Keep external files, synthetic captures, review forms and keys local. No actual learner transcripts, recordings, credentials or provider responses belong in the committed test corpus.
