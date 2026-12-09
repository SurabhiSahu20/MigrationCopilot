# Migration Copilot

> **AI-Verified Dealership Data Migration: AI Proposes, Deterministic Code Verifies, Humans Approve Money.**

**Team Underthinkers** · National Institute of Technology, Raipur  
Surabhi Sahu · Swara Mandale · Veerta Shrivastava  
*Theme 1: AI & Automation — Intelligent Solutions for Operations*

---

## Overview

Dealerships hesitate to switch off legacy Dealer Management Systems (DMS) to modern platforms like Tekion because messy spreadsheet exports, silent column drops, duplicate customer profiles, and post-launch accounting imbalances create massive operational and financial risk.

**Migration Copilot** turns raw, cryptic legacy dealership exports into a **STAR-aligned, cryptographically signed Tekion-ready data package**, complete with a **Before & After Reconciliation Report** proving **zero unexplained dollars**.

```
[1. Ingest Files] ─▶ [2. Profile & Mask] ─▶ [3. AI Mapping] ─▶ [4. Rule Checks] ─▶ [5. Deduplicate]
                                                                                          │
  [7. Signed STAR Package & Report] ◀──┬── [No: Clean Record] ◀── [Safety Checkpoint] ◀───┘
                                       └── [Yes: Touches Money / Fails Check] ─▶ [6. Human Review]
```

### Why Existing Cloud Tools Aren't Enough

> *"Cloud tools move the bytes. Migration Copilot makes sure the bytes are right."*

| What Dealers Need | Cloud Tools (AWS DMS / OCI) | Migration Copilot |
| --- | --- | --- |
| **Works with file exports** | Expects direct database connections | Reads standard CSV / XLSX vendor exports directly |
| **Maps dealership meaning** | Converts database types, not domain meaning | AI maps cryptic dealership columns to STAR schema & quarantines unknowns |
| **Checks domain rules** | Verifies file transfer only | Deterministic Python/DuckDB rules validate VINs, odometers, RO totals & GL balance |
| **Merges duplicates** | Copies duplicate customers as-is | Deduplicates across Sales, Service & Accounting with full merge lineage |
| **Proves financial accuracy** | No dealership sign-off report | Hard-gated, Ed25519-signed before/after controller reconciliation report |

---

## Core Architecture & Design Principles

### 1. Safe Division of Work
* **AI Proposes Schema Only:** The LLM (`Anthropic` or `Gemini` via tool-use, plus `recorded`, `fuzzy`, and `cached` modes) maps legacy column headers to canonical STAR targets using **masked metadata only** and strict Pydantic contracts. It never touches rows or financial values.
* **Deterministic Code Verifies Every Row:** DuckDB + Python enforce ISO 3779 / 49 CFR 565 VIN check digits, odometer sequences, repair order sums, and double-entry accounting rules across 100% of records.
* **Humans Approve Money:** Any exception or fix affecting repair totals, balances, or customer deposits is hard-blocked until a dealership **Controller** or **Admin** reviews it side-by-side and records a signed decision note.

### 2. Privacy Wall (Zero PII Sent to AI)
* Raw customer files stay strictly inside an **ephemeral in-memory DuckDB** (`:memory:`) workspace on the local host.
* Before any AI call, column values are masked into structural metadata (types, null rates, regex patterns) and headers are sanitized against prompt injection.
* Every outbound AI request (system prompt, tool schemas, messages, tool results) passes `assert_no_pii_in_payload()` before transmission and can be audited live in the UI's **Privacy Wall Inspector**.
* Export staging is encrypted with **Fernet**, and temporary workspace state is wiped after confirmed bundle download.

### 3. Three-Tier Deterministic Routing (Zero Silent Writes)
* **Tier 1 — Auto-Apply to Staging:** Records passing all VIN, foreign-key, date, and financial rules cleanly are logged directly to the reconciliation ledger.
* **Tier 2 — One-Click Approve:** Validator-approved deterministic normalizations (e.g., compact date formats) and non-financial fuzzy customer merges shown side-by-side for fast sign-off.
* **Tier 3 — Human Review Queue:** Invalid VIN check digits, orphaned open ROs, broken RO line sums, unbalanced GL journals, inventory/cross-domain anomalies, and merges involving customer deposits/balances are **blocked from export** until resolved by a Controller/Admin.

### 4. Pluggable Domain Packs & Cross-Domain Verification
Beyond the core pipeline, the prototype organizes validation, control totals, and department sign-offs into modular domain packs (`backend/app/domains/`):
* **`core`**: Unified customers (`customers_unified`), vehicles (`vehicles`), and `RULE_VIN_001` (ISO 3779 / 49 CFR 565 check digits).
* **`service`**: Repair orders and RO lines (`RULE_ODO_002`, `RULE_RO_003`, `RULE_RO_008`, `RULE_FK_005_PRE`, `RULE_FK_005_POST`, `RULE_TYPE_006`).
* **`accounting`**: General ledger headers and lines (`RULE_GL_004`, `RULE_TYPE_006`).
* **`inventory`**: Vehicle inventory status mapping and valuation rules (`INV_001`–`INV_006`, `INV_STATUS_UNMAPPED`).
* **`cross_domain`**: Multi-department consistency checks (`XD_001`–`XD_004`).

---

## End-to-End 7-Step Workflow

| Step | Route | What Happens |
| --- | --- | --- |
| **1. Ingest Files** | `/upload` | Upload up to 8 custom CSV/XLSX exports (matching all 8 source tables; up to 100,000 data rows, 3,000,000 cells, and 128 columns each) or click **Load Synthetic Legacy DMS Bundle** for the **968-row, 8-table** seed-42 bundle with injected flaws (8 invalid VINs, 6 broken ROs, 4 unbalanced GLs, 45 duplicate pairs, 2 quarantined columns, plus inventory & cross-domain faults). *(Note: UI card copy and the custom seed-73 demo notes reference 7 CSVs / 680 rows from the pre-inventory schema.)* |
| **2. Profile & Mask** | `/profile` | Scans column types/null rates in RAM, masks PII, and exposes the **Privacy Wall Inspector** showing the exact masked payload and captured outbound requests. |
| **3. AI Mapping** | `/mapping` | Maps legacy headers to STAR canonical tables with confidence scores and transform hints (`none`, `trim_upper`, `parse_date_iso`, `parse_decimal`, `strip_currency`, `split_full_name`, `split_last_first`, `parse_date_mmddyy`, `integer_cents`; the cached fallback map uses `parse_decimal`, `split_full_name`, and `trim_upper`). Unknown columns move to **Quarantine** so nothing drops silently. |
| **4. Rule Engine** | `/validation` & `/domains` | Materializes approved mappings into canonical DuckDB tables and executes deterministic domain & cross-domain rules, classifying every finding into Tiers 1–3. |
| **5. Deduplication** | `/dedup` | Blocks and scores duplicate customers across Sales, Service, and Accounting using `rapidfuzz`, Soundex, normalized phone digits, and email, assigning `CUST-U-XXXXX` IDs and recording `merge_lineage` (while protecting distinct people sharing surnames/phone suffixes). |
| **6. Review Queue** | `/review-queue` | Triage Tier 2 and Tier 3 diff cards with RO/GL line breakdowns, keyboard triage (`J` next, `K` prev, `A` approve/focus note, `R` reject/focus note, `Esc` close shortcuts panel), role gating, and mandatory decision notes (including `CONTROLLER_CORRECTING_ENTRY` or `HOLD_FOR_SOURCE_CORRECTION` for unbalanced GLs). |
| **7. Report & Sign-Off** | `/report` | Tracks 6 exact `Decimal` control totals (`ro_total`, `ro_line_total`, `gl_debits`, `gl_credits`, `customer_deposit`, `balance_due`). Enforces a hard `409` release gate until `unexplained_dollars == $0.00`, `tier3_pending_count == 0`, and all active domains are signed off. Exports an Ed25519-signed ZIP + PDF + JSON, then wipes temporary state. |

---

## Tech Stack

* **Backend:** Python 3.10–3.13, FastAPI, DuckDB (in-memory `:memory:`), Pydantic v2 & `pydantic-settings`, `rapidfuzz`, `cryptography` (Ed25519 + Fernet), ReportLab (PDF), `openpyxl`, `anthropic` SDK + guarded Gemini transport.
* **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, React Router, Lucide Icons, `openapi-typescript` generated API types, Vitest.
* **Infrastructure:** Local shell launcher (`scripts/local-demo.sh`), Docker Compose (`docker-compose.yml`), Render demo deployment config (`render.yaml`, `deploy/`).

---

## Repository Structure

```text
MigrationCopilot-main/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI entrypoint, CORS, CSRF/upload middleware
│   │   ├── auth.py                 # Scrypt accounts, revocable sessions, RBAC, CSRF
│   │   ├── config.py               # Environment & security settings
│   │   ├── db/                     # In-memory DuckDB manager & STAR schema builder
│   │   ├── domains/                # Pluggable packs: core, service, accounting, inventory, cross_domain
│   │   ├── models/                 # Pydantic API, auth, and mapping contracts
│   │   ├── routers/                # Upload, profile, mapping, validation, dedup, review, domains, report, evaluate, workspace
│   │   ├── services/               # AI mapper, PII firewall, materializer, rule engine, dedup, router, reconciliation, report generator
│   │   └── synthetic/              # Synthetic DMS generator, dialects A/B/C, evaluator, benchmarks
│   ├── scripts/                    # CLI evaluation, scaling, OpenAPI export, user provisioning, Ed25519 verifier
│   └── tests/                      # Backend pytest suite (API, RBAC, PII wall, release gate, golden snapshots, domain packs)
├── frontend/
│   └── src/
│       ├── api/                    # Typed API client & OpenAPI-generated schema
│       ├── components/             # Layout, DiffCard, TierBadge, ControlTotalsTable, SignOffStamp, PiiInspectorDrawer, QuarantineDrawer, EvaluationModal
│       ├── context/                # AuthContext & role session state
│       └── pages/                  # Login, Upload, Domains, Profile, Mapping, Validation, Dedup, ReviewQueue, Report
├── demo/                           # 5-minute walkthrough guide & backup video
├── docs/                           # PRD, TRD, App Flow, Errata & Decisions, AI Evaluation guide
├── scripts/local-demo.sh           # One-command local setup, key generation & server launcher (macOS/Linux/WSL/Git Bash)
├── docker-compose.yml              # Local containerized stack
└── PROGRESS.md                     # Detailed verification log & benchmark measurements
```

---

## Install & Run Locally

> **Quick navigation:** [macOS / Linux / WSL / Git Bash](#macos--linux--wsl--git-bash) · [Windows (PowerShell)](#windows-powershell) · [Docker Compose](#running-with-docker-compose)

Use **Python 3.10 to 3.13 (3.11 recommended)** and **Node.js 20+** with `npm`.  
*(Note: Python 3.14 is not supported because the pinned `numpy==2.2.6` in `backend/constraints.txt` has no Windows build for 3.14.)*

### macOS / Linux / WSL / Git Bash

From the repository root:

```sh
sh scripts/local-demo.sh
```

The launcher creates a Python virtual environment, installs backend and frontend dependencies, generates an ignored `.env` with independent private `SESSION_SECRET_KEY`, `REPORT_SIGNING_KEY`, `REPORT_VERIFY_KEY`, `EXPORT_ENCRYPTION_KEY`, and unique local demo passwords, generates the synthetic bundle if missing, and starts both servers:
* **Frontend UI:** `http://127.0.0.1:5173`
* **Backend API:** `http://127.0.0.1:8000` (Swagger docs at `/docs` in development)

### Windows (PowerShell)

`sh scripts/local-demo.sh` requires Git Bash or WSL. In plain **PowerShell**, run the setup steps directly from the repository root:

### Vercel frontend

Keep the API on Render so the DuckDB workspace stays in a single process. In Vercel, set the project root to `frontend` and deploy the desired Git branch. The Vercel configuration sends same-origin API and health requests to the Render service and leaves API responses uncached. Set `VERCEL_FRONTEND_ORIGIN` on the Render backend to the exact production HTTPS Vercel origin, then redeploy Render. This gives the production Vercel site the same session and CSRF protections. The browser and Vercel build do not receive provider credentials.

### Environment

2. **Generate `.env` with independent private keys and unique demo passwords** (only if `.env` does not exist yet):
   ```powershell
   .\venv\Scripts\python.exe -c "from pathlib import Path; from secrets import token_urlsafe; from cryptography.fernet import Fernet; from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey; p=Path('.env'); s=Ed25519PrivateKey.generate(); c=Path('.env.example').read_text(); vals={'SESSION_SECRET_KEY':token_urlsafe(32),'REPORT_SIGNING_KEY':s.private_bytes_raw().hex(),'REPORT_VERIFY_KEY':s.public_key().public_bytes_raw().hex(),'EXPORT_ENCRYPTION_KEY':Fernet.generate_key().decode(),**{f'DEMO_{r}_PASSWORD':token_urlsafe(24) for r in ('ADMIN','CONTROLLER','SPECIALIST','VIEWER')}}; [c:=c.replace(f'{k}=\n',f'{k}={v}\n') for k,v in vals.items()]; c=c.replace('DEMO_MODE=false','DEMO_MODE=true'); p.write_text(c,encoding='utf-8') if not p.exists() else print('.env already exists')"
   ```

3. **Generate the synthetic dataset (if not already present) and start the Backend API (Terminal 1):**
   ```powershell
   cd backend
   if (!(Test-Path synthetic_exports\ground_truth_manifest.json)) { ..\venv\Scripts\python.exe -m app.synthetic.generator }
   ..\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --env-file ..\.env
   ```

4. **Start the Frontend UI (Terminal 2, from the repository root):**
   ```powershell
   cd frontend
   $env:VITE_API_BASE_URL = "http://127.0.0.1:8000"
   npm run dev -- --host 127.0.0.1 --port 5173
   ```

Open `http://127.0.0.1:5173`, sign in with one of the demo roles (using the corresponding password generated in `.env`), and click **Load Synthetic Legacy DMS Bundle**.

### Running with Docker Compose

After creating `.env` with private keys (see [Signed Export and Workspace Wipe](#signed-export-and-workspace-wipe) or run `local-demo.sh` once):

```sh
docker compose up --build
```

Open `http://127.0.0.1:5173` with `VITE_API_BASE_URL=http://127.0.0.1:8000` so both services share the `127.0.0.1` hostname for session cookies. If the default bridge subnet overlaps another Docker network, override `COMPOSE_SUBNET` and `COMPOSE_GATEWAY` in `.env`.

---

## Accounts, Roles & Security

| Role | Demo Persona | Permissions |
| --- | --- | --- |
| `specialist` | Alex Rivera | Upload files, run mapping/validation/dedup, resolve non-financial Tier 2 items. Blocked (`403`) from Tier 3 money approvals and final sign-off. |
| `controller` | Sarah Jenkins | Full financial review authority, Tier 3 approvals/rejections with mandatory notes, GL correcting entries, final attestation, and package download. |
| `admin` | Jordan Lee | Full operational, domain sign-off, release, and workspace wipe permissions. |
| `viewer` | Dave Vance | Read-only aggregate reconciliation totals only; cannot view dedup details, audit notes, or download packages. |

For provisioned (non-demo) environments, set `DEMO_MODE=false`, `APP_ENV=production`, an exact HTTPS `FRONTEND_ORIGIN`, and provision accounts with:

```sh
(cd backend && ../venv/bin/python -m scripts.provision_user ../.auth-users.json YOUR_USERNAME controller)
```

Set `AUTH_USERS_FILE` to the absolute path of the mode-`0600` file. Use **one backend worker** per instance because sessions, rate limits, and in-memory DuckDB workspaces live in process memory.

---

## Environment Configuration

The launcher initializes `.env` from [.env.example](.env.example). Shell variables override `.env`.

| Variable(s) | Purpose |
| --- | --- |
| `APP_ENV`, `FRONTEND_ORIGIN`, `VITE_API_BASE_URL` | Runtime mode (`development` / `production`), CORS origin, and API base URL |
| `AI_PROVIDER`, `AI_MODE`, `MAX_AI_RETRIES` | Provider (`anthropic` or `gemini`) and mode (`cached`, `fuzzy`, `recorded`, or `live`) |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `GEMINI_API_KEY`, `GEMINI_MODEL` | Credentials and model IDs (defaults: `claude-sonnet-5-5`, `gemini-3.5-flash-lite`) |
| `AI_REPLAY_DIR`, `AI_RECORD_SYNTHETIC`, `AI_MAPPING_VARIANT` | Deterministic synthetic replay directory and ablation variant (`S1`, `S2`, `S3`) |
| `AI_MAX_CALLS_PER_MIGRATION`, `AI_MAX_RESERVED_TOKENS`, `AI_MAX_ESTIMATED_USD` | Per-migration AI call, token, and optional cost guardrails |
| `AI_ADJUDICATION_ENABLED`, `AI_REVIEW_ASSIST_ENABLED` | Opt-in AI duplicate advice and reviewer guidance (never alters money autonomously) |
| `SESSION_SECRET_KEY`, `REPORT_SIGNING_KEY`, `REPORT_VERIFY_KEY`, `EXPORT_ENCRYPTION_KEY` | Private session key, Ed25519 signing/verification keys, and Fernet export storage key |
| `DEMO_MODE`, `DEMO_*_PASSWORD`, `AUTH_USERS_FILE` | Local loopback demo switcher vs. provisioned account store |

---

## Signed Export and Workspace Wipe

The reconciliation engine verifies **zero unexplained dollars** across six `Decimal` control fields:
```text
unexplained_dollars = legacy_total
                    - verified_total
                    - approved_adjustments
                    - explicitly_excluded_dollars
```

* Release (`POST /api/report/{id}/signoff`) returns HTTP `409` if any dollar remains unexplained, any Tier 3 item is pending, or any active domain pack lacks sign-off.
* Exports are stored server-side as **Fernet ciphertext** in `EXPORT_DIR/<migration_id>/`. Authorized download (`controller` / `admin`) returns a ZIP containing:
  * `star_package/*.csv` (with spreadsheet formula injection neutralization and exact decimal strings)
  * `reconciliation_report.json` (control totals, merge lineage, quarantined fields & exceptions, domain/cross-domain sections, Ed25519 stamp)
  * `reconciliation_report.pdf` (formatted multi-section before-and-after report with separate Ed25519 PDF digest binding)
* After confirming download, `POST /api/workspace/{id}/wipe` clears the in-memory DuckDB workspace and temporary staging files while keeping the signed deliverable downloadable.

### Generate Private Keys Manually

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

### Verify a Downloaded Release Bundle

```sh
venv/bin/python backend/scripts/verify_report.py /path/to/migration_package.zip
```

Ed25519 verification checks the exact `star_package/*.csv` bytes, canonical JSON sections, and PDF signature against `REPORT_VERIFY_KEY`, rejecting any tampered CSV, JSON, or PDF.

---

## Testing, Benchmarks & Evaluation

### Run Test Suites & Builds

```sh
(cd backend && ../venv/bin/python -m pytest -q)
(cd frontend && npx --no-install tsc --noEmit && npm run build)
(cd frontend && npm test)
```

Regenerate the OpenAPI schema and TypeScript client types after backend API changes:

```sh
(cd backend && ../venv/bin/python -m scripts.export_openapi > openapi.json)
npm --prefix frontend run generate:api
```

### CLI Benchmarks & In-App Metrics

In the UI, after running mapping, validation, and deduplication on the synthetic bundle, open **Evaluation Metrics** in the sidebar (`GET /api/evaluate/{migration_id}`) to inspect mapping accuracy, fault precision/recall, and duplicate F1 alongside mapping mode provenance.

Run offline and multi-dialect CLI benchmarks (see [docs/AI_EVALUATION.md](docs/AI_EVALUATION.md) for full options and human-study scoring):

```sh
(cd backend && ../venv/bin/python -m scripts.evaluate_ai mapping --seeds 42 43 44)
(cd backend && ../venv/bin/python -m scripts.evaluate_ai dedup)
(cd backend && ../venv/bin/python -m scripts.evaluate_scale 10000)
(cd backend && ../venv/bin/python -m scripts.evaluate_scale 100000)
```

Upload up to eight CSV or XLSX files per batch. CSV supports UTF-8 and Windows-1252 with comma, semicolon, pipe, or tab separators. The API classifies headers, supports explicit assignments, and rejects collisions before staging a batch. Limits are 32 MiB per file, 64 MiB per request, 100,000 data rows, 3,000,000 cells, and 128 columns per file. On Render, the built-in bundle and uploads marked as synthetic test data can use live Gemini. Leave the checkbox clear for real or confidential data. A batch uploaded without the checkbox disables Gemini for that migration. Provider requests still pass through the Privacy Wall. An XLSX must contain one worksheet. Missing required fields or unapproved money mappings block release.
### Recorded Prototype Benchmarks (from [PROGRESS.md](PROGRESS.md))
* **Seed-42 Cached Regression:** 100% field mapping accuracy (55/55 outcomes), 100% validator precision & recall (41/41 injected faults), 1.000 duplicate F1 (45/45 pairs).
* **Duplicate Scorer (Weighted RapidFuzz):** **70.69% F1** on 720 graded synthetic pairs (1.11% false-merge rate) and **98.16% F1** on 10,000 Febrl pairs (1.64% false-merge rate).
* **Lexical Baseline (`S0`, Seeds 42–44):** 80.00% / 96.36% / 80.00% / 10.34% exact mapping accuracy across Original and Dialects A / B / C, with 90.24% validator recall on Dialect A.
* **Offline Scaling (Ingest → Routing):** `0.74 s` (1k rows, 156 MiB RSS), `5.27 s` (10k rows, 178 MiB RSS), `50.59 s` (100k rows, 507 MiB RSS).
* **Custom Upload Limits:** `MAX_FILES` is `7` in `upload_limits.py`, dynamically expanded in `upload_router.py` (`max(MAX_FILES, len(get_source_targets()))`) to **8 files** so all 8 source tables (including `raw_inventory`) can be uploaded; capped at 32 MiB/file, 64 MiB/request, 100,000 data rows, 3,000,000 cells, 128 columns, and single-sheet XLSX.

---

## Known Limitations

In live or recorded mode, the interactive mapper reserves unambiguous abbreviation matches and sends remaining columns through the masked provider flow. Use **Preview transform** to check the results of applying a proposed transform to a bounded local sample. Confirm money mappings individually. In **Quarantined Columns**, use **Resolve** to map a field to a custom name. The signed reconciliation JSON preserves its original values and source row numbers. STAR CSV headers stay canonical. Cached mode uses the existing synthetic fixture lookup.

The Controller or Admin can open **Exception investigator** in the Review Queue to see recurring rule failures, shared source mappings, and suggested checks. **Preview** uses the same resolution logic as a decision, rolls back its changes, and displays the projected reconciliation impact. The Deduplication page shows pair evidence even offline. Set `AI_REVIEW_ASSIST_ENABLED=true` and `AI_ADJUDICATION_ENABLED=true` with `AI_MODE=live` to enable provider-ranked checks and duplicate recommendations. Provider failures use rule-based guidance. The Render demo defaults to cached mode. A workspace owner can set the same AI flags and a private provider key in Render to enable live AI for synthetic data.

After loading the built-in synthetic bundle, run mapping, validation, and deduplication. Open **Evaluation Metrics** in the sidebar to view the scores and targets. The read-only API is `GET /api/evaluate/{migration_id}`.

---

