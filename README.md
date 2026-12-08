# Migration Copilot

Migration Copilot is a local-first web application for migrating messy legacy automotive dealership CSV/XLSX exports into STAR-aligned tables. An LLM proposes column mappings from masked schema metadata only (never raw PII), deterministic Python and DuckDB rules check every row for VIN, odometer, repair-order, GL, and inventory errors, and human controllers approve any change that touches money. Once unexplained dollars equal `$0.00` and all Tier 3 blockers are cleared, the app exports an Ed25519-signed ZIP package with a reconciliation report.

## Quick Start

From the repository root, run the local demo launcher:

```sh
sh scripts/local-demo.sh
```

Or run the backend and frontend manually:

```sh
# 1. Backend
python3 -m venv venv
venv/bin/pip install -r backend/requirements.txt
cp .env.example .env  # fill in keys (or run scripts/local-demo.sh once to generate them)
(cd backend && ../venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000)

# 2. Frontend (separate terminal)
cd frontend
npm ci
VITE_API_BASE_URL=http://127.0.0.1:8000 npm run dev -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173`, sign in with one of the configured demo roles, and load the synthetic bundle or upload CSV/XLSX files.

## How the Pipeline Works

1. **Upload (`/upload`)**: Stage up to 8 CSV or XLSX files (or load the built-in 8-table synthetic bundle) into an in-memory DuckDB workspace.
2. **Domains (`/domains`)**: Review header-detected domain packs (`core`, `service`, `accounting`, `inventory`) and confirm active domains.
3. **Profile (`/profile`)**: Compute column types, null rates, and regex patterns in memory, and inspect the masked payload before any AI call.
4. **Mapping (`/mapping`)**: Map legacy headers to STAR targets using lexical matching and guarded AI tool-use; unrecognized columns are quarantined.
5. **Validation (`/validation`)**: Materialize approved mappings into canonical DuckDB tables and classify findings into Tier 1 (clean), Tier 2 (normalizable), and Tier 3 (blocking).
6. **Deduplication (`/dedup`)**: Block and score cross-department customer duplicates with `rapidfuzz` and Soundex while keeping conflicting phone/suffix identities separate.
7. **Review Queue & Report (`/review-queue`, `/report`)**: Controllers/Admins review Tier 2/3 exceptions with mandatory notes, sign off active domains, and export a Fernet-staged, Ed25519-signed release ZIP before wiping temporary workspace state.

## Repository Layout

```text
backend/
  app/
    auth.py             # Scrypt accounts, revocable sessions, RBAC, CSRF
    config.py           # Environment settings
    db/                 # In-memory DuckDB manager and STAR schema setup
    domains/            # Domain packs (core, service, accounting, inventory, cross_domain)
    models/             # Pydantic request/response and mapping contracts
    routers/            # FastAPI endpoints
    services/           # Ingestion, PII firewall, AI mapper, rule engine, dedup, reconciliation, PDF/ZIP export
    synthetic/          # Synthetic dealership data generator and benchmarks
  scripts/              # OpenAPI export, user provisioning, report verification, benchmarks
  tests/                # Pytest suite
frontend/
  src/
    api/                # Generated OpenAPI types and fetch client
    components/         # Shared layout, role switcher, investigator, modals
    pages/              # Route views for each pipeline step
demo/                   # Walkthrough guide and backup video
deploy/                 # Render Dockerfile and entrypoint
docs/                   # Product, design, data model, errata, and engineering notes
scripts/                # Local demo launcher
```

## Running Tests

```sh
# Backend unit and integration tests
(cd backend && ../venv/bin/python -m pytest -q)

# Frontend typecheck, production build, and unit tests
(cd frontend && npx --no-install tsc --noEmit && npm run build && npm test)
```

To regenerate API schema types after backend model changes:

```sh
(cd backend && ../venv/bin/python -m scripts.export_openapi > openapi.json)
npm --prefix frontend run generate:api
```

## Verifying a Signed Report

```sh
venv/bin/python backend/scripts/verify_report.py /path/to/migration_package.zip
```

The verifier checks the `star_package/*.csv` contents, `reconciliation_report.json`, and `reconciliation_report.pdf` against `REPORT_VERIFY_KEY` and rejects any modified file.

## Limitations

- Live Anthropic API calls are tested with mocked responses; end-to-end live Anthropic runs are unverified. Live Gemini (`gemini-3.5-flash-lite`) has been tested on synthetic metadata and falls back to deterministic mapping under rate limits (`429`/`503`).
- Local Docker image builds were not executed on the development machine because the Docker daemon was unavailable.
- The 100% accuracy and F1 benchmark numbers reflect cached-mode runs on the built-in seed-42 synthetic bundle.

See [docs/engineering-notes.md](docs/engineering-notes.md) for details.

## How This Was Built

Built by Team Underthinkers (Surabhi Sahu, Swara Mandale, Veerta Shrivastava) at NIT Raipur using Python, FastAPI, DuckDB, React, and TypeScript. AI coding assistants were used during development for scaffolding, documentation drafting, and code review; all schema rules, financial gates, and tests were verified locally.
