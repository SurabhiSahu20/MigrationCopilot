# AI evaluation

The app supports Anthropic and Gemini. Set `AI_PROVIDER` to `anthropic` or `gemini` and put the selected key in the ignored local `.env`. The selected provider is the only one called. `AI_MODE=live` uses the selected model, `recorded` replays exact synthetic responses by request hash, `fuzzy` runs the lexical baseline, and `cached` preserves the old fixture lookup for offline demos. The browser labels each source. Configure usage limits with the provider before running the full live matrix.

Only masked schema or typed evidence reaches the provider. The privacy inspector captures the complete outgoing request body without authentication headers. Mapping telemetry is available through the profile API and in benchmark output. The duplicate and reviewer features are opt-in with `AI_ADJUDICATION_ENABLED` and `AI_REVIEW_ASSIST_ENABLED`. Duplicate advice leaves routing and approvals unchanged. Reviewer amounts are independently calculated in DuckDB and joined to guidance locally. The report narrative uses the same numeric check.

## Benchmarks

Run from the repository root.

```sh
(cd backend && ../venv/bin/python -m scripts.evaluate_ai mapping --seeds 42 43 44)
(cd backend && ../venv/bin/python -m scripts.evaluate_ai dedup)
(cd backend && ../venv/bin/python -m scripts.evaluate_scale 1000)
(cd backend && ../venv/bin/python -m scripts.evaluate_scale 10000)
(cd backend && ../venv/bin/python -m scripts.evaluate_scale 100000)
```

The mapping matrix separates S0 lexical matching with a dealership abbreviation and synonym dictionary, S1 provider mapping with zero revisions, S2 with revisions, and S3 with local sample type checks. The CLI defaults to S0 and five runs per fixture. Dialect C includes an instruction-like header, decoys, and an extra labelled fault. Outputs include per-type results, money and quarantine metrics, confidence bins, revision and convergence rates, exact transform metrics, downstream validator recall, documented provider usage, and run-to-run agreement. The observed threshold for 99% precision is exploratory. Mapping approval still requires a reviewer.

To run and save a limited live smoke test, then replay it locally:

```sh
(cd backend && ../venv/bin/python -m scripts.evaluate_ai mapping --systems S3 --dialects seed42 --mode live --repeats 1 --record)
(cd backend && ../venv/bin/python -m scripts.evaluate_ai mapping --systems S3 --dialects seed42 --mode recorded --repeats 1)
```

Add `--systems S1 S2 S3 --dialects seed42 A B C --repeats 5` for the complete provider matrix. A run that mixes provider output and fallback is labelled mixed and excluded from provider accuracy. Recordings contain firewall-checked synthetic response blocks and are stored under the ignored `AI_REPLAY_DIR`. Pass provider-specific USD rates with `--input-price` and `--output-price` to estimate cost from recorded token totals. The scale command measures ingestion through routing in a fresh process using resampled fixtures. It uses zero provider calls and stops before human decisions and sign-off.

The duplicate benchmark compares the weighted scorer with optional provider advice on the same uncertain pairs. The default set has 360 labelled matches and 360 hard negatives. The Febrl 4 adapter evaluates 5,000 published links and 5,000 sampled nonmatches. Report F1 and false-merge rate separately for each dataset. The earlier seed-42 result is a small fixture regression. [Febrl data documentation](https://recordlinkage.readthedocs.io/en/stable/ref-datasets.html#recordlinkage.datasets.load_febrl4)

Gemini stays synthetic-only unless an operator explicitly enables non-synthetic masked requests after confirming eligible billing and data-use terms. Google’s unpaid terms generally permit using submissions and responses to improve products. Paid terms differ and still allow limited logging. Google documents `gemini-3.5-flash-lite` as a model identifier. [Gemini terms](https://ai.google.dev/gemini-api/terms) [Gemini model reference](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite)

## S4 hybrid mapper

`AI_MAPPING_VARIANT` adds an opt-in `S4` hybrid mode while keeping `S3` as the default. Switch between them in `.env` or environment variables:

```sh
AI_MAPPING_VARIANT=S4
LEXICAL_CONFIDENT_THRESHOLD=0.85
```

In `S4`, each staged table first runs `lexical_match_table`:

- Headers meeting `LEXICAL_CONFIDENT_THRESHOLD` (strict positive score margin over the runner-up and locally compatible transform hints) are accepted locally with `source="lexical"`, and their claimed canonical targets are passed to the AI in both the system prompt and `get_masked_table_profile` tool reply (`already_claimed_targets`) so duplicate targets are rejected.
- Only unresolved columns' masked profiles are sent to the `S3` AI loop; if every column resolves lexically, the AI call is skipped completely (`skipped_ai_call=true`, 0 tokens).
- Money guard & prompt-injection defense: lexical money matches below `LEXICAL_CONFIDENT_THRESHOLD` go to the AI, AI-proposed money targets initialize as `needs_review` and are excluded from bulk `confirm-all` (requiring explicit human confirmation), and Dialect C's instruction-like header is quarantined by both lexical/fallback and AI paths.
- Per-column provenance (`lexical`, `ai`, `fallback`) is persisted on `mapping_proposals.source`, and S4 telemetry (`lexical_resolved_count`, `ai_resolved_count`, `columns_sent_to_ai`, `skipped_ai_call`) is recorded in `mapping_runs`.

### Measured offline S4 metrics (zero AI calls)

Measured offline via `(cd backend && ../venv/bin/python -m app.synthetic.mapping_benchmark --variant S4)` across dialects `seed42`, `A`, `B`, and `C` for seeds `42`, `43`, and `44` at `LEXICAL_CONFIDENT_THRESHOLD=0.85`:

| Dataset (seeds 42–44) | Lexical resolved / total | Lexical coverage | Confident-match precision | Columns sent to AI |
| --- | ---: | ---: | ---: | ---: |
| `seed42` (per seed) | 45 / 66 | 68.18% | 100.00% (45 / 45) | 21 |
| Dialect `A` (per seed) | 44 / 66 | 66.67% | 100.00% (44 / 44) | 22 |
| Dialect `B` (per seed) | 45 / 66 | 68.18% | 100.00% (45 / 45) | 21 |
| Dialect `C` (per seed) | 0 / 69 | 0.00% | N/A (0 / 0) | 69 |
| **Overall (12 runs)** | **402 / 801** | **50.19%** | **100.00% (402 / 402)** | **399** |

What is **not** measured: live S4 end-to-end provider accuracy and live token/cost savings are not measured because live provider API calls were disabled during verification.

## Human study

- Have two raters independently score the same 40 randomly selected, labelled findings. Record rubric clarity from 1 to 5 and whether the suggestion matches the ground truth. Use 1 for unusable guidance, 3 for understandable guidance that requires source lookup, and 5 for clear, actionable guidance.
- Have reviewers time 20 matched items with and without assistance. Counterbalance item order. Preserve both timings and log any decision overrides. A timing starts when the item is visible and ends when the reviewer commits a decision.
- Recruit three participants for a spreadsheet-versus-app comparison on the same dataset. Counterbalance workflow order and time mapping, VIN, duplicates, and reconciliation separately.
- Use anonymized participant and item IDs. Ratings CSV columns are `item,rater,clarity_1_to_5,suggestion_correct_0_or_1`. Timings CSV columns are `participant,task,item,condition,seconds`. Tasks are `mapping`, `vin`, `duplicates`, and `reconciliation`. Conditions are `spreadsheet`, `tool`, `with_assist`, and `without_assist`.

```sh
(cd backend && ../venv/bin/python -m scripts.score_study --ratings /path/to/ratings.csv --timings /path/to/timings.csv)
```

Report automation is measured as distinct Tier 1 auto-applied ledger records divided by staged rows. Human touches count explicit review decisions. Escalation precision measures how often a decided Tier 3 case produced an adjustment or exclusion. The app reports an estimate only after there are decisions to count.
