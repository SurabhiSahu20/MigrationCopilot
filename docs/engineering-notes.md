# Engineering Notes

## Core Design Principles

1. **AI proposes, deterministic code verifies, humans approve money.** The AI mapper proposes Pydantic-validated column mappings from masked schema metadata only. Deterministic rules and DuckDB projections verify all data. No LLM has database write tools or permission to create or edit monetary values.
2. **PII firewall on every outbound call.** Every outbound provider request passes through `assert_no_pii_in_payload`, including multi-turn tool-loop payloads. Source files and headers are treated as untrusted data.
3. **Audit trail and release gates.** Every applied money or record decision is written to `reconciliation_ledger`. Export and final sign-off are blocked with HTTP `409` unless unexplained dollars equal `0.00`, pending Tier 3 blockers are zero, and all active domains are signed off. Unauthorized roles receive HTTP `403`.
4. **Exact decimal arithmetic.** Monetary values use `DECIMAL(12,2)` in DuckDB and `decimal.Decimal` (serialized as decimal strings at the API boundary) in Python. Invalid or negative balances remain blockers until resolved.
5. **Quarantine and ephemeral workspace.** Unrecognized columns are quarantined with their audit metadata; custom mappings survive mapper reruns. Processing runs in an in-memory DuckDB workspace; signed deliverables are stored separately and temporary workspace state is wiped after download confirmation.

## Run and Test

```sh
(cd backend && ../venv/bin/python -m pytest -q)
(cd frontend && npx --no-install tsc --noEmit && npm run build)
(cd frontend && npm test)
```

## Known Limitations

- **Live Anthropic verification:** Live Anthropic API traffic has been exercised with mocked provider responses in tests; end-to-end runs against a live Anthropic key are unverified in this repo. Live Gemini (`gemini-3.5-flash-lite`) has been tested on synthetic metadata, where free-tier rate limits (`429`/`503`) can trigger deterministic fallback on some tables.
- **Docker build and runtime:** Local Docker image builds (`deploy/Dockerfile.render`) were not executed on this machine because the Docker daemon was unavailable; the frontend build and backend test suite were verified directly against the local Node and Python environments.
- **Cached-mode benchmarks:** The 100% accuracy, precision, recall, and deduplication F1 figures reported on the seed-42 synthetic bundle reflect cached-mode runs on the built-in fixture. Live provider accuracy varies by dialect and falls back when rate-limited, and human-rater timing studies have not yet been conducted.
