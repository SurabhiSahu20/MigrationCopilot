# Migration Copilot

Team Underthinkers, NIT Raipur. A local dealership data-migration prototype that maps legacy schemas, verifies records with deterministic rules, and routes exceptions for human review.

## Install

Use Python 3.10+ and Node.js with npm. Run from the repository root.

```sh
python3 -m venv venv && venv/bin/python -m pip install -r backend/requirements.txt && npm --prefix frontend ci
```

## Run locally

This command initializes `.env` if needed, prepares the seed-42 CSVs if missing, and starts both servers in the background.

```sh
(test -f .env || cp .env.example .env) &&
  (cd backend && { test -f synthetic_exports/ground_truth_manifest.json || ../venv/bin/python -m app.synthetic.generator; }) &&
  {
    (cd backend && exec ../venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --env-file ../.env) >/tmp/migration-copilot-api.log 2>&1 &
    npm --prefix frontend run dev -- --host 127.0.0.1 --strictPort >/tmp/migration-copilot-ui.log 2>&1 &
  }
```

Open `http://127.0.0.1:5173`, sign in as a specialist, and use **Load Synthetic Bundle** to ingest the seeded fixtures into your active migration. The API runs on port 8000. Use `fg` and Ctrl-C for each background job when finished. With Docker available, `docker compose up --build` starts both services on the same localhost ports. See [PROGRESS.md](PROGRESS.md) for verification status.

### Demo accounts

| Role | Default demo password |
| --- | --- |
| Specialist | `specialist123` |
| Controller | `controller123` |
| Admin | `admin123` |
| Viewer | `viewer123` |

### Environment

Copy [.env.example](.env.example) to `.env` for local backend settings. The run command loads that file explicitly. Vite reads frontend variables from the shell or `frontend/.env.local`.

| Variables | Purpose |
| --- | --- |
| `APP_ENV`, `FRONTEND_ORIGIN`, `VITE_API_BASE_URL` | Runtime environment, allowed frontend origin, and API base URL |
| `AI_MODE`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `MAX_AI_RETRIES` | Cached or live mapping, live credentials, model selection, and retry limit. The default mode is `cached` and the default model is `claude-sonnet-5-5`. |
| `SESSION_SECRET_KEY`, `DEMO_MODE`, `DEMO_CONTROLLER_PASSWORD`, `DEMO_SPECIALIST_PASSWORD` | Session signing and demo settings. An empty session key generates a private per-process key. |
| `REPORT_SIGNING_KEY`, `TEMP_WORKSPACE_DIR`, `EXPORT_DIR` | Private signing key, encrypted staging root, and separate signed archive root. |

### Checks and demo

```sh
(cd backend && ../venv/bin/python -m pytest -q)
(cd frontend && npx --no-install tsc --noEmit && npm run build)
```

The [demo guide](demo/README.md) follows §9 of the [PRD](docs/01_PRD.pdf) and the [errata](docs/00_ERRATA_AND_DECISIONS.md). Use the [five-minute backup video](demo/migration-copilot-backup.mp4) when a live walkthrough is unavailable.

### Signed export and workspace wipe

Set a private `REPORT_SIGNING_KEY` in the local `.env` before starting the API. Generate a key with `venv/bin/python -c 'import secrets; print(secrets.token_hex(32))'` and keep it available for verification. The report uses six Decimal control totals and requires zero unexplained dollars and zero pending Tier 3 items before controller or admin sign-off.

Downloads include six STAR CSVs, a PDF report, and its JSON audit data. Temporary uploads and DuckDB processing stay in RAM. Fernet protects temporary export staging. The final ZIP is a readable import artifact under `EXPORT_DIR/<migration_id>/`. Use the report's download confirmation before clearing the workspace. The signed bundle remains available after wipe.

From the root, verify the downloaded ZIP with the same signing key.

```sh
venv/bin/python backend/scripts/verify_report.py /path/to/migration_package.zip
```

The manifest hashes each UTF-8 CSV basename, one newline, and the exact CSV bytes in basename order. It appends the UTF-8 JSON for sections 1–3 with sorted keys, compact separators, and no trailing newline. HMAC-SHA256 signs the lowercase manifest digest. A second, domain-separated HMAC authenticates the PDF bytes against that manifest.

### Synthetic evaluation

After loading the built-in synthetic bundle, run mapping, validation, and deduplication. Open **Evaluation Metrics** in the sidebar to view the scores and targets. The read-only API is `GET /api/evaluate/{migration_id}`.

Mapping accuracy uses the original proposals and quarantine outcomes, including target tables and columns. Fault precision and recall use distinct rule, entity, and record combinations. Dedup F1 uses proposed source-record pairs from merge lineage. The modal shows mapping provenance so cached results are labeled.
