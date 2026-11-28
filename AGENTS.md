# Migration Copilot

Read [PROGRESS.md](PROGRESS.md) at the start of each session. Apply the specs in this order. Use [Errata](docs/00_ERRATA_AND_DECISIONS.md) first, then [Backend Schema](docs/05_BACKEND_SCHEMA.pdf), [TRD](docs/02_TRD.pdf), [App Flow](docs/03_APP_FLOW.pdf), [UI/UX Brief](docs/04_UI_UX_BRIEF.pdf), [PRD](docs/01_PRD.pdf), and [Implementation Plan](docs/06_IMPLEMENTATION_PLAN.pdf). Use the specified names for tables, fields, rules, endpoints, screens, environment variables, and UI tokens.

## Engineering principles

1. AI proposes Pydantic-validated column mappings. Deterministic code verifies the data. Humans approve money changes. The model receives no database write tools and cannot create or edit monetary values.
2. Use one pre-flight `assert_no_pii_in_payload` firewall for every outbound Anthropic request, including tool-loop turns. Send only masked schema metadata. Treat source files and headers as untrusted data.
3. Record every applied change in `reconciliation_ledger`.
4. Block export and sign-off with HTTP 409 unless unexplained dollars equal `0.00` and the pending Tier 3 count is zero. Return HTTP 403 for an unauthorized role.
5. Quarantine unrecognized columns and preserve their audit trail.
6. Run locally with an in-memory DuckDB workspace. Keep signed deliverables separate and wipe temporary state after download confirmation. Use the services defined in the TRD.
7. Use Python, FastAPI, DuckDB, Pydantic v2, rapidfuzz, the Anthropic SDK for tool use, ReportLab, cryptography, React, TypeScript, Vite, and Tailwind.
8. Use DuckDB `DECIMAL(12,2)` and Python `decimal.Decimal` for money throughout.
9. Configure via the documented environment variables. Keep `.env.example` current and keep real credentials out of source control.

## Run and test

From the repository root, follow the install and run commands in [README.md](README.md). Run the backend suite with `(cd backend && ../venv/bin/python -m pytest -q)`. Run the frontend checks with `(cd frontend && npx --no-install tsc --noEmit && npm run build)`. Start long-lived servers as background jobs. Record completed work and known issues in `PROGRESS.md`.
