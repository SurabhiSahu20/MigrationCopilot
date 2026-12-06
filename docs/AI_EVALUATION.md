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

## Human study

- Have two raters independently score the same 40 randomly selected, labelled findings. Record rubric clarity from 1 to 5 and whether the suggestion matches the ground truth. Use 1 for unusable guidance, 3 for understandable guidance that requires source lookup, and 5 for clear, actionable guidance.
- Have reviewers time 20 matched items with and without assistance. Counterbalance item order. Preserve both timings and log any decision overrides. A timing starts when the item is visible and ends when the reviewer commits a decision.
- Recruit three participants for a spreadsheet-versus-app comparison on the same dataset. Counterbalance workflow order and time mapping, VIN, duplicates, and reconciliation separately.
- Use anonymized participant and item IDs. Ratings CSV columns are `item,rater,clarity_1_to_5,suggestion_correct_0_or_1`. Timings CSV columns are `participant,task,item,condition,seconds`. Tasks are `mapping`, `vin`, `duplicates`, and `reconciliation`. Conditions are `spreadsheet`, `tool`, `with_assist`, and `without_assist`.

```sh
(cd backend && ../venv/bin/python -m scripts.score_study --ratings /path/to/ratings.csv --timings /path/to/timings.csv)
```

Report automation is measured as distinct Tier 1 auto-applied ledger records divided by staged rows. Human touches count explicit review decisions. Escalation precision measures how often a decided Tier 3 case produced an adjustment or exclusion. The app reports an estimate only after there are decisions to count.
