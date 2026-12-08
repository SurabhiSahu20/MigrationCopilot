# Migration Copilot

Team Underthinkers, NIT Raipur. A local dealership data-migration prototype that maps legacy schemas, verifies records with deterministic rules, and routes exceptions for human review.

## Install and run locally

Use Python 3.10 or 3.11 and Node.js 20+ with npm. From the repository root, run:

```sh
sh scripts/local-demo.sh
```

The launcher installs Python and Node dependencies, creates a private `.env` with independent signing keys on first run, and starts both services. It prints the log directory and stops both services on Ctrl-C. For an existing `.env`, configure session, signing, and export storage keys using the key formats below.

Open [Migration Copilot](http://127.0.0.1:5173), sign in as a specialist, and select **Load Synthetic Bundle**. The local API listens on port 8000.

### DOCKER

After creating `.env` with private keys, run `docker compose up --build` from the repository root. Compose uses the same ports as the local launcher, so stop the launcher first if you are switching to Docker. For the local demo, set `DEMO_MODE=true` and use four unique demo passwords. Open `http://127.0.0.1:5173` with `VITE_API_BASE_URL=http://127.0.0.1:8000` so both services use the same hostname for cookies. Both published ports bind to loopback. Compose configures a single bridge gateway as an additional permitted peer for local demo authentication. If the bridge subnet overlaps another Docker network, set `COMPOSE_SUBNET` and `COMPOSE_GATEWAY` together in `.env`.

Verified with Docker Compose 5.7.0 and Colima on Apple silicon from a clean Git snapshot plus the Compose gateway fix. The test used alternate loopback ports and exercised login, CSRF, synthetic ingest, cached mapping, validation, deduplication, routing, evaluation, and viewer access restrictions.

### ACCOUNTS

On first run the local launcher generates four unique demo passwords in the private `.env` file. Demo login is limited to loopback in development. The launcher preserves existing configuration. Replace retired demo passwords with independent random values of at least 16 characters.

For a provisioned instance, use `DEMO_MODE=false`. Create named accounts with a password prompt.

```sh
(cd backend && ../venv/bin/python -m scripts.provision_user ../.auth-users.json YOUR_USERNAME controller)
```

Set `AUTH_USERS_FILE` to the absolute path of the mode-0600 file. Use separate accounts for each person. Viewers see aggregate totals. Controllers and admins can release and download packages. Run a dedicated instance for each dealership.

### Deployment configuration

Use HTTPS, `APP_ENV=production`, `DEMO_MODE=false`, and the exact HTTPS `FRONTEND_ORIGIN`. Serve the UI and API on the same site for the strict session cookie. Production cookies are Secure and HttpOnly, expire after 30 minutes by default, and are revoked on logout. Mutating requests and downloads require the session’s CSRF header. Configure the reverse proxy to trust only its own forwarded headers and enforce a 64 MiB request-body cap. Use one backend worker per instance because sessions, rate limits, and workspaces are in memory.

### Environment

The launcher uses [.env.example](.env.example) to initialize backend settings. Shell variables override `.env`. The launcher passes `VITE_API_BASE_URL` from the shell, with a localhost default. Use the same host for the UI and API so the session cookie is sent.

| Variables | Purpose |
| --- | --- |
| `APP_ENV`, `FRONTEND_ORIGIN`, `VITE_API_BASE_URL` | Runtime environment, allowed frontend origin, and API base URL |
| `AI_MODE`, `AI_PROVIDER`, `MAX_AI_RETRIES` | Select `cached`, `fuzzy`, `recorded`, or `live` mapping and the live provider. |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `GEMINI_API_KEY`, `GEMINI_MODEL` | Set credentials and model for the selected provider using the ignored local `.env`. |
| `AI_REPLAY_DIR`, `AI_RECORD_SYNTHETIC`, `AI_MAPPING_VARIANT`, `LEXICAL_CONFIDENT_THRESHOLD`, `AI_ADJUDICATION_ENABLED`, `AI_ADJUDICATION_LIMIT`, `AI_REVIEW_ASSIST_ENABLED` | Exact synthetic replay, mapping variant (`S1`–`S4`, default `S3`; threshold `0.85` for `S4`), and opt-in reviewer features. |
| `WORKSPACE_IDLE_TTL_SECONDS`, `MAX_WORKSPACES_PER_USER`, `MAX_ACTIVE_WORKSPACES`, `WORKSPACE_SWEEP_INTERVAL_SECONDS`, `DUCKDB_MEMORY_LIMIT` | Per-user/global active workspace quotas (default 3/user, 12 global), idle expiry sweep (default 7200 s TTL / 60 s sweep), and per-workspace DuckDB memory limit (default `384MB`). |
| `SESSION_SECRET_KEY`, `AUTH_USERS_FILE`, `DEMO_MODE`, `DEMO_*_PASSWORD` | Private session key, provisioned accounts, and unique local demo passwords. |
| `REPORT_SIGNING_KEY`, `REPORT_VERIFY_KEY`, `EXPORT_ENCRYPTION_KEY` | Private Ed25519 seed, trusted public verification key, and separate private Fernet storage key. |
| `AI_MAX_CALLS_PER_MIGRATION`, `AI_MAX_RESERVED_TOKENS`, `AI_MAX_ESTIMATED_USD` | AI admission limits. Set both model token rates for an estimated dollar cap. An invoice ceiling must be enforced by the provider. |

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

The report uses six exact Decimal control totals and requires zero unexplained dollars and zero pending Tier 3 items before sign-off. Only controllers and admins can download the release. Full bundle download and explicit confirmation are required before wiping the workspace.

The server stores new releases as Fernet ciphertext in `EXPORT_DIR/<migration_id>/`. An authorized download produces a readable ZIP containing STAR CSVs, a signed PDF, and JSON. Protect that copy as dealership data. Existing plaintext HMAC archives fall outside the new serving path. Apply the dealership’s retention policy to those copies.

Generate independent keys in a private terminal if configuring an existing install. Distribute only the public verification key.

```sh
venv/bin/python - <<'PY'
from secrets import token_urlsafe
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
signer = Ed25519PrivateKey.generate()
print("SESSION_SECRET_KEY=" + token_urlsafe(32))
print("REPORT_SIGNING_KEY=" + signer.private_bytes_raw().hex())
print("REPORT_VERIFY_KEY=" + signer.public_key().public_bytes_raw().hex())
print("EXPORT_ENCRYPTION_KEY=" + Fernet.generate_key().decode())
PY
```

Verify a downloaded release with a trusted public key supplied through `REPORT_VERIFY_KEY`.

```sh
venv/bin/python backend/scripts/verify_report.py /path/to/migration_package.zip
```

Ed25519 authenticates the exact CSV bytes and canonical report sections. A separate Ed25519 signature binds the PDF to that manifest. The exporter neutralizes spreadsheet formula prefixes in text cells and preserves signed decimal money values.

### Custom uploads and workspace lifecycle

Upload up to seven CSV or XLSX files per batch. CSV ingestion tries UTF-8 BOM (`utf-8-sig`), Windows-1252 (`cp1252`), and `latin-1` in order, auto-detects comma, semicolon, pipe, or tab delimiters on a 64 KiB prefix (rejecting fixed-width files), skips blank lines, pads short rows, trims trailing empty delimiter columns, rejects long non-empty extra columns with up to the first five line numbers, and returns normalization warnings. Limits are 32 MiB per file, 64 MiB per request, 100,000 rows, 3,000,000 cells per file, and 128 columns. An XLSX must contain one worksheet and passes scaled archive bounds (128 MiB total uncompressed, 32 MiB per entry, and 100× compression-ratio zip-bomb check). Missing required fields or unapproved money mappings block release, and domains carrying protected money fields require controller or admin sign-off.

Active workspaces are bounded per user (`MAX_WORKSPACES_PER_USER=3`) and globally (`MAX_ACTIVE_WORKSPACES=12`), expire automatically after idle inactivity (`WORKSPACE_IDLE_TTL_SECONDS=7200`) without deleting encrypted exports, and can be purged by an admin via `POST /api/workspace/admin/purge`.

Measured 100k-row API pipeline (100,000 customers + 100,000 repair orders through `/api/upload/files`, cached mapping, validation, dedup, routing, and reconciliation preview at the smallest passing `DUCKDB_MEMORY_LIMIT=384MB` on Windows): `678.85 s` total wall time (upload `1.61 s`, mapping+confirm `1.15 s`, validation `264.23 s`, dedup `5.56 s`, routing `383.47 s`, reconciliation preview `22.62 s` under a 200k-finding stress load) and `1,123.62 MiB` peak RSS (`< 1.5 GiB`). Two concurrent 100k-row uploads completed in `3.12 s` wall time with `563.70 MiB` peak RSS.

### Synthetic evaluation

See the [AI evaluation guide](docs/AI_EVALUATION.md) for the multi-dialect benchmark, duplicate ablation, scaling tests, and human-study protocol.

After loading the built-in synthetic bundle, run mapping, validation, and deduplication. Open **Evaluation Metrics** in the sidebar to view the scores and targets. The read-only API is `GET /api/evaluate/{migration_id}`.

Mapping accuracy uses the original proposals and quarantine outcomes, including target tables and columns. Fault precision and recall use distinct rule, entity, and record combinations. Dedup F1 uses proposed source-record pairs from merge lineage. The modal shows mapping provenance so cached results are labeled.

For a mixed live CLI run, `live_only_without_fallback` scores only accepted provider outputs against every labelled column. Fallback tables count as missing outcomes. The CLI leaves full-live metrics and downstream validator recall unavailable for that run.
