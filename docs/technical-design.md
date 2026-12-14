# Technical Design

Migration Copilot — Technical Blueprint
Architecture, AI Tool-Use Contracts, Privacy Wall, Deterministic Rule Engine & Repo Specification
Architectural Mandate: 100% local-first data execution using DuckDB and FastAPI. Zero cloud
databases (no Supabase, Firebase, or AWS RDS). Zero customer PII sent to the Anthropic API. All
monetary validation runs in deterministic Python/DuckDB using exact decimal arithmetic.

## 1. Tech Stack Overview
Layer Technology Version Purpose
Frontend React + TypeScript + Vite +
Tailwind CSS
React 18+, Vite
5+, Tailwind 3.4+
Lightweight Controller Review Interface,
7-step pipeline stepper, side-by-side diff
viewer, and report exporter.
Backend Python + FastAPI +
Uvicorn
Python 3.11+,
FastAPI 0.115+
Workflow orchestration, PII masking,
deterministic rule engine, role-based
session auth, and REST API.
Data Engine DuckDB (local, temp / in-
memory)
DuckDB 1.1+ High-speed local SQL analytics, raw
staging (raw_*), rule verification, and
STAR-aligned CSV/JSON export.
Validation &
Contracts
Pydantic v2 Pydantic 2.9+ Strict JSON schemas for Claude tool-
use outputs, API payloads, and prompt-
injection defense.
Deduplication rapidfuzz rapidfuzz 3.9+ Fast C++-backed fuzzy string matching
for cross-department customer
deduplication with full merge lineage.
AI Agent Anthropic Python SDK
(anthropic)
Claude Sonnet
(ANTHROPIC_M
ODEL)
Single orchestrator tool-use agent
proposing column mappings once per
table; never writes to DB or edits
money.
Report Generation reportlab + Python
hashlib
reportlab 4.2+ Pure-Python PDF generation (zero OS-
level C dependencies) + SHA-256
tamper-evident package fingerprinting.
Encryption cryptography (Fernet) cryptography 43+ Local AES-128-CBC + HMAC-SHA256
encryption of temporary exported
artifacts before workspace teardown.
Hosting / Runtime Localhost / Docker
Compose
Docker 24+,
Compose v2
100% local-first execution; isolated per-
migration temporary workspace
directory.

## 2. AI Integration Architecture (Claude Tool-Use Agent)

### 2.1 Model & Execution Policy
Model: Configured via ANTHROPIC_MODEL (default: claude-sonnet-4-20250514,
temperature=0.0 for deterministic structured output).
Granularity: Invoked once per table (6 lightweight calls per full dealership migration), never row-
by-row, keeping total latency under ~10 seconds and API cost minimal.
Strict Separation of Duties: The agent has zero SQL write tools and cannot modify monetary
values or approve Tier 2/3 items. It returns structured proposals validated strictly by Pydantic.

### 2.2 Privacy Wall (Guaranteed Zero-PII Architecture)
Before any data reaches the Anthropic API, services/masking.py builds a MaskedTableProfile
using an allowlist-only serializer:

## 1. Allowed Metadata Only: table_name, row_count, and per-column: column_name,
inferred_type, null_rate, distinct_ratio, min_length, max_length, and
masked_sample_patterns (3 synthetic pattern strings).

## 2. Deterministic PII Pattern Scrubbing:
Emails →  [MASKED_EMAIL: a***@d***.com]
Phones (10+ digits) →  [MASKED_PHONE: (XXX) XXX-XXXX]
Names / Free-text person columns (detected via header heuristics
name|cust|first|last|addr|street or alpha-word patterns) →  [MASKED_NAME: <Alpha(5)>
<Alpha(7)>]
SSN / Tax IDs →  [MASKED_TAX_ID: XXX-XX-XXXX]
VINs →  [PATTERN_VIN: 17-CHAR-ALPHANUM] (no real VINs transmitted)
Currency / Amounts →  [PATTERN_DECIMAL: $###.##] (no real dollar figures transmitted)

## 3. Pre-Flight PII Firewall Assertion: Immediately before client.messages.create(),
assert_no_pii_in_payload(payload_json, raw_pii_set) verifies that zero raw customer
names, emails, phones, or addresses from the ingested CSVs appear anywhere in the outbound
JSON payload. Any match immediately aborts the request with PIILeakageBlockedError.

### 2.3 Claude Tool Definitions
Tool Name Input Schema Output Schema Purpose
get_masked_table_
profile
{ "table_name":
str }
MaskedTableProfil
e JSON
Retrieves the PII-free
metadata profile for a single
staged legacy table.

Tool Name Input Schema Output Schema Purpose
get_star_target_s
chema
{ "entity_name":
str }
{ "entity": str,
"fields": [...] }
Returns canonical STAR
target fields for
customers_unified,
vehicles,
repair_orders,
ro_lines, or
gl_journals.
submit_mapping_pr
oposal
TableMappingRespo
nse (Pydantic JSON)
{ "accepted":
bool,
"validation_errors
": list[str] }
Submits proposed mappings
+ quarantined columns.
Backend runs deterministic
validation (valid targets, no
duplicates, type checks).
flag_low_confiden
ce_escalation
{ "table_name",
"legacy_column",
"reason" }
{ "escalated":
true,
"quarantine_id":
str }
Explicitly routes ambiguous
or unrecognized columns to
quarantined_columns
instead of guessing.

### 2.4 Pydantic Contracts (backend/app/models/mapping.py)
from pydantic import BaseModel, Field
from typing import Literal
class ColumnMappingProposal(BaseModel):
legacy_table: str
legacy_column: str
target_table: Literal[
"customers_unified", "vehicles", "repair_orders", "ro_lines",
"gl_journals"
]
target_column: str
confidence: float = Field(ge=0.0, le=1.0)
reasoning: str = Field(min_length=10, max_length=500)
transform_hint: Literal[
"none", "trim_upper", "parse_date_iso", "parse_decimal", "strip_currency"
] = "none"
class QuarantinedColumnProposal(BaseModel):
legacy_table: str
legacy_column: str
reason: str = Field(min_length=10, max_length=500)
sample_pattern: str
class TableMappingResponse(BaseModel):
legacy_table: str
mappings: list[ColumnMappingProposal]
quarantined: list[QuarantinedColumnProposal]

### 2.5 Confidence Thresholds & Validator-Driven Revision Loop
Confidence ≥ 0.85: Status proposed_high_confidence (eligible for one-click Specialist
confirmation).
Confidence 0.60 – 0.84: Status needs_review (highlighted in amber on /mapping for Specialist
review).
Confidence < 0.60 or Unrecognized: Automatically routed to quarantined_columns (never
silently dropped).
Revision Loop (Max 2 Retries): When Claude calls submit_mapping_proposal, Python checks
Pydantic validity, target column existence in STAR schema, zero duplicate target mappings per
table, and type compatibility. If any check fails, the tool returns { "accepted": false,
"validation_errors": [...] } so Claude revises its proposal. After 2 failed retries or an API
outage (429/5xx/timeout), unmapped columns safely fall back to quarantined_columns for
manual mapping in the UI.

## 3. Deterministic Rule Engine & Algorithms

### 3.1 Rule Engine Design (services/rule_engine.py)
Runs 100% locally via Python + DuckDB SQL over every row in the staged tables. All monetary
comparisons use DECIMAL(12, 2) in DuckDB and decimal.Decimal in Python to guarantee zero
floating-point drift.
Rule ID Target Entity Check Description Default Tier Touches
Money?
RULE_VIN_00
1
vehicles ISO 3779 17-character VIN format &
check-digit (position 9) validation.
Tier 3 No
RULE_ODO_00
2
vehicles /
repair_orde
rs
Odometer monotonicity: for a given
vin, odometer_reading must be
non-decreasing by ro_open_date.
Tier 3 No
RULE_RO_003 repair_orde
rs &
ro_lines
SUM(ro_lines.line_total) ==
repair_orders.ro_total (exact
$0.00 tolerance).
Tier 3 Yes
RULE_GL_004 gl_journals Per journal_entry_id,
SUM(debit_amount) ==
SUM(credit_amount) (exact $0.00
tolerance).
Tier 3 Yes
RULE_FK_005 repair_orde
rs
Every RO with status == 'OPEN'
must link to a valid customer_id
and vin.
Tier 3 If balance >
0
RULE_TYPE_0
06
All tables Required non-null fields and valid ISO
date/numeric parsing (normalizable
dates route to Tier 2).
Tier 2 / Tier 3 No

Rule ID Target Entity Check Description Default Tier Touches
Money?
RULE_MONEY_
007
Financial tables Hard Financial Guardrail: Any
proposed edit to ro_total,
line_total, debit_amount,
credit_amount,
customer_deposit, or
balance_due is unconditionally
forced to Tier 3.
Tier 3 (Forced) Yes

### 3.2 ISO 3779 VIN Check-Digit Algorithm (services/validators/vin.py)

## 1. Normalize: vin = raw_vin.strip().upper(). Must match ^[A-HJ-NPR-Z0-9]{17}$ (letters I,
O, Q are strictly forbidden).
2. Transliterate letters: A=1, B=2, C=3, D=4, E=5, F=6, G=7, H=8; J=1, K=2, L=3, M=4, N=5,
P=7, R=9; S=2, T=3, U=4, V=5, W=6, X=7, Y=8, Z=9. Digits 0–9 keep their integer value.
3. Multiply each position (0–16) by ISO weights: [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5,
4, 3, 2] and sum the products.

## 4. Compute remainder = total % 11. Expected check digit is 'X' if remainder == 10 else
str(remainder).

## 5. Record passes RULE_VIN_001 if and only if vin[8] == expected_check_digit.

### 3.3 Cross-Department Deduplication (services/dedup.py)
Blocking Strategy: To avoid O(N2) pairwise comparisons, candidate pairs are blocked by
(last_name_first3, phone_last4) OR exact normalized email.
Weighted Similarity Score (0–100) via rapidfuzz.fuzz:
name_score (fuzz.token_sort_ratio on lowercased full name): Weight 0.40
phone_score (exact match on digits-only 10-char phone = 100, else fuzz.ratio): Weight
0.30
email_score (exact match on lowercased email = 100, else fuzz.ratio): Weight 0.20
address_score (fuzz.token_set_ratio on street + zip): Weight 0.10
Routing Thresholds:
Score ≥ 90.0: Proposed merge routed to Tier 2 (One-Click Approve) — unless either record has
a non-zero customer_deposit or balance_due, in which case RULE_MONEY_007 overrides to
Tier 3.
Score 75.0 – 89.9: Routed to Tier 3 (Human Review Queue) for manual side-by-side
verification.
Score < 75.0: Distinct customers (no merge proposed).
Merge Lineage: Every approved merge assigns a canonical unified_customer_id (CUST-U-
XXXXX) and inserts one row per source record into merge_lineage.

## 4. Three-Tier Deterministic Routing Logic (services/router.py)
FOR each staged record / proposed transformation:

## 1. IF touches_money == True (RULE_MONEY_007)
--> ROUTE TO TIER 3 (Human Review Queue; requires Controller role)

## 2. ELSE IF any CRITICAL rule failed (RULE_VIN_001, RULE_ODO_002, RULE_RO_003,
RULE_GL_004, RULE_FK_005)
--> ROUTE TO TIER 3 (Human Review Queue; blocked until resolved)

## 3. ELSE IF validator-approved non-financial fix exists (Tier 2 fuzzy merge >= 90
or date format fix)
--> ROUTE TO TIER 2 (One-Click Approve; side-by-side diff)

## 4. ELSE (all rules passed, no mutations needed)
--> ROUTE TO TIER 1 (Auto-Apply to Staging; logged in
reconciliation_ledger)

## 5. Reconciliation Report, SHA-256 Sign-Off & Teardown
Hard Release Gate (services/reconciliation.py): Before POST /api/export/signoff can
execute: (1) zero PENDING Tier 3 items in review_queue; (2) abs(legacy_ro_total -
verified_ro_total) == Decimal("0.00") after approved adjustments; (3)
abs(legacy_gl_debits - verified_gl_credits) == Decimal("0.00"); (4) caller role is
controller or admin. Any failure returns HTTP 409 Conflict (or 403 Forbidden for wrong
role).
Deliverables (services/report_generator.py): Exports star_package/ CSVs
(customers_unified.csv, vehicles.csv, repair_orders.csv, ro_lines.csv,
gl_journals.csv), reconciliation_report.json, and reconciliation_report.pdf
(ReportLab) containing Control Totals, Duplicate Merge Lineage, Quarantined Fields & Exceptions,
and the Tamper-Evident Sign-Off Stamp.
SHA-256 Fingerprint: Computed over the sorted concatenation of all exported STAR CSV bytes
plus canonical JSON of report sections 1–3, stored in signoff_records, and stamped onto the
PDF.
Encryption & Teardown (services/workspace.py): Each migration uses an isolated folder
./tmp_workspaces/{migration_id}/ with an in-memory per-session Fernet key for temporary
exported files. Calling POST /api/workspace/{migration_id}/wipe closes DuckDB, deletes
workspace.duckdb, WAL files, and raw CSVs via shutil.rmtree, and zeroes the in-memory key.

## 6. Third-Party APIs & Key Libraries
Third-Party API: Anthropic Messages API (Claude tool-use for metadata-only schema mapping;
pay-per-token, <$0.05 per full demo run).
Backend Libraries: fastapi, uvicorn[standard], duckdb, pydantic, anthropic, rapidfuzz,
pandas, openpyxl, reportlab, cryptography, python-multipart, python-dotenv, pytest,
httpx.
Frontend Libraries: react, react-dom, react-router-dom, tailwindcss, lucide-react,
clsx, tailwind-merge.

## 7. Folder Structure & Naming Conventions
migration-copilot/
├──  docker-compose.yml
├──  .env.example
├──  backend/
│    ├──  Dockerfile
│    ├──  requirements.txt
│    ├──  app/
│    │    ├──  main.py                     # FastAPI entrypoint, CORS, router mounts
│    │    ├──  config.py                   # Env var loading via pydantic-settings
│    │    ├──  auth.py                     # Local session & RBAC middleware
│    │    ├──  db/
│    │    │    ├──  duckdb_manager.py       # Per-workspace DuckDB lifecycle & schema
init
│    │    │    └──  star_schema.py          # Canonical STAR target field definitions
│    │    ├──  models/                     # mapping.py, validation.py, review.py,
report.py
│    │    ├──  services/
│    │    │    ├──  ingestion.py            # CSV/XLSX loader into raw_* tables
│    │    │    ├──  masking.py              # Profiler + PII scrubber + pre-flight
firewall
│    │    │    ├──  ai_mapper.py            # Claude tool-use orchestrator & retry
loop
│    │    │    ├──  rule_engine.py          # Orchestrates
RULE_VIN_001..RULE_MONEY_007
│    │    │    ├──  validators/             # vin.py, financials.py, integrity.py
│    │    │    ├──  dedup.py                # rapidfuzz cross-dept matching + lineage
│    │    │    ├──  router.py               # 3-tier deterministic routing engine
│    │    │    ├──  reconciliation.py       # Control totals & zero-unexplained-
dollar gate
│    │    │    ├──  report_generator.py     # ReportLab PDF + JSON + SHA-256 stamper
│    │    │    └──  workspace.py            # Encryption & secure teardown
│    │    ├──  routers/                    # auth, upload, mapping, validation,
dedup, review, export
│    │    └──  synthetic/                  # generator.py, evaluator.py
│    └──  tests/                          # test_pii_firewall.py,
test_vin_validator.py,
│                                        # test_rule_engine.py, test_dedup_f1.py,
test_release_gate.py
└──  frontend/
├──  Dockerfile
├──  package.json
├──  tailwind.config.js
└──  src/
├──  main.tsx, App.tsx
├──  api/client.ts
├──  context/AuthContext.tsx
├──  components/                 # Layout, TierBadge, ConfidenceBadge,
DiffCard,
│                                # ControlTotalsTable, SignOffStamp
└──  pages/                      # LoginPage, UploadPage, ProfilePage,
MappingPage,
# ValidationPage, DedupPage,
ReviewQueuePage, ReportPage

Naming Conventions: Python uses snake_case (files/functions/vars) and PascalCase
(classes/Pydantic models). TypeScript/React uses PascalCase (components/pages) and
camelCase (hooks/utilities). DuckDB uses snake_case with raw staging tables prefixed raw_.

## 8. Environment Variables (Names Only)
# Backend
ANTHROPIC_API_KEY
ANTHROPIC_MODEL
APP_ENV
SESSION_SECRET_KEY
TEMP_WORKSPACE_DIR
FRONTEND_ORIGIN
MAX_AI_RETRIES
# Frontend
VITE_API_BASE_URL

## 9. Testing Approach & Hard Constraints
PII Firewall Test (test_pii_firewall.py): Mocks Anthropic client and asserts zero occurrences
of raw customer names, emails, phones, or addresses in outbound API payloads.
Rule & Gate Tests: Unit tests ISO 3779 VINs (including check digit 'X'), $0.01 RO mismatches,
unbalanced GL journals, and asserts HTTP 409 Conflict when unexplained_dollars != 0.00
and 403 Forbidden when a specialist attempts financial sign-off.
Benchmark Harness (evaluator.py): Computes Mapping Accuracy, Fault Precision/Recall, and
Dedup F1 against the synthetic generator's ground-truth manifest.
Hard Constraints: Zero cloud DBs; zero AI write/money tools; exact Decimal math everywhere;
graceful deterministic fallback if ANTHROPIC_API_KEY is missing or rate-limited during live demo.

## 10. Assumptions
1. ReportLab for PDF Generation: Chosen over C-library-based PDF tools so the backend installs
cleanly on Windows, macOS, and Linux without OS-level dependency issues during the project.
2. Single Active Workspace per Session: Each session operates on one active migration_id UUID
at a time to keep state management straightforward and reliable.
3. Local Encryption Scope: Fernet encryption protects temporary exported artifacts on disk; the local
DuckDB file lives inside the isolated workspace folder and is permanently deleted on teardown.
