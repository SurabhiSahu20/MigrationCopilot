# Migration Copilot

Team Underthinkers, NIT Raipur. A local dealership data-migration prototype that maps legacy schemas, verifies records with deterministic rules, and routes exceptions for human review.

## Install and run locally

Use Python 3.10+ and Node.js 20+ with npm. From the repository root, run:

```sh
sh scripts/local-demo.sh
```

The launcher installs Python and Node dependencies, creates a private `.env` with independent signing keys on first run, and starts both services. It prints the log directory and stops both services on Ctrl-C. For an existing `.env`, set independent private values for `SESSION_SECRET_KEY` and `REPORT_SIGNING_KEY` before starting. Generate a different value for each with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`.

Open [Migration Copilot](http://127.0.0.1:5173), sign in as a specialist, and select **Load Synthetic Bundle**. The local API listens on port 8000.

### Docker

After creating `.env` with private keys, run `docker compose up --build` from the repository root. The frontend and API bind to the same localhost ports as the launcher. **Docker Compose remains unverified for Phase 11 because Docker was unavailable on the rehearsal machine.**

### Demo accounts

These credentials are accepted only with `DEMO_MODE=true`. Enter the password at login and when switching demo roles.

| Role | Default demo password |
| --- | --- |
| Specialist | `specialist123` |
| Controller | `controller123` |
| Admin | `admin123` |
| Viewer | `viewer123` |

### Environment

The launcher uses [.env.example](.env.example) to initialize backend settings. Shell variables override `.env`. The launcher passes `VITE_API_BASE_URL` from the shell, with a localhost default. Use the same host for the UI and API so the session cookie is sent.

| Variables | Purpose |
| --- | --- |
| `APP_ENV`, `FRONTEND_ORIGIN`, `VITE_API_BASE_URL` | Runtime environment, allowed frontend origin, and API base URL |
| `AI_MODE`, `AI_PROVIDER`, `MAX_AI_RETRIES` | Select `cached`, `fuzzy`, `recorded`, or `live` mapping and the live provider. |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `GEMINI_API_KEY`, `GEMINI_MODEL` | Set credentials and model for the selected provider using the ignored local `.env`. |
| `AI_REPLAY_DIR`, `AI_RECORD_SYNTHETIC`, `AI_MAPPING_VARIANT`, `AI_ADJUDICATION_ENABLED`, `AI_ADJUDICATION_LIMIT`, `AI_REVIEW_ASSIST_ENABLED` | Exact synthetic replay, mapping ablation, and opt-in reviewer features. |
| `SESSION_SECRET_KEY`, `DEMO_MODE`, `DEMO_CONTROLLER_PASSWORD`, `DEMO_SPECIALIST_PASSWORD` | Required private session key, explicit demo login opt-in, and optional controller and specialist demo password overrides. |
| `REPORT_SIGNING_KEY`, `TEMP_WORKSPACE_DIR`, `EXPORT_DIR` | Required private report signing key, encrypted staging root, and separate signed archive root. Relative paths for the launcher resolve from `backend/`. |

### Checks and demo

```sh
(cd backend && ../venv/bin/python -m pytest -q)
(cd frontend && npx --no-install tsc --noEmit && npm run build)
```

Regenerate the API snapshot and frontend types after API contract changes.

```sh
(cd backend && ../venv/bin/python -m scripts.export_openapi > openapi.json)
npm --prefix frontend run generate:api
```

The [demo guide](demo/README.md) follows §9 of the [PRD](docs/01_PRD.pdf) and the [errata](docs/00_ERRATA_AND_DECISIONS.md). Use the [five-minute backup video](demo/migration-copilot-backup.mp4) when a live walkthrough is unavailable.

### Signed export and workspace wipe

The report uses six Decimal control totals and requires zero unexplained dollars and zero pending Tier 3 items before controller or admin sign-off. Keep the private `REPORT_SIGNING_KEY` available for verification.

Downloads include six STAR CSVs, a PDF report, and its JSON audit data. Temporary uploads and DuckDB processing stay in RAM. Fernet protects temporary export staging. The final ZIP is a readable import artifact under `EXPORT_DIR/<migration_id>/`. Use the report's download confirmation before clearing the workspace. The signed bundle remains available after wipe.

From the root, verify the downloaded ZIP with the same signing key.

```sh
venv/bin/python backend/scripts/verify_report.py /path/to/migration_package.zip
```

Use `--env-file /path/to/.env` if the private key lives outside the project root. The verifier exits with status `0` on success and `1` when a valid archive fails verification.

The manifest hashes each UTF-8 CSV basename, one newline, and the exact CSV bytes in basename order. It appends the UTF-8 JSON for sections 1–3 with sorted keys, compact separators, and no trailing newline. HMAC-SHA256 signs the lowercase manifest digest. A second, domain-separated HMAC authenticates the PDF bytes against that manifest.

### Synthetic evaluation

See the [AI evaluation guide](docs/AI_EVALUATION.md) for the multi-dialect benchmark, duplicate ablation, scaling tests, and human-study protocol.

After loading the built-in synthetic bundle, run mapping, validation, and deduplication. Open **Evaluation Metrics** in the sidebar to view the scores and targets. The read-only API is `GET /api/evaluate/{migration_id}`.

Mapping accuracy uses the original proposals and quarantine outcomes, including target tables and columns. Fault precision and recall use distinct rule, entity, and record combinations. Dedup F1 uses proposed source-record pairs from merge lineage. The modal shows mapping provenance so cached results are labeled.
