# Product Requirements

Migration Copilot
AI-Verified Dealership Data Migration · Team Underthinkers (NIT Raipur)
Core Principle: "AI proposes, deterministic code verifies, humans approve money." The AI (Claude
tool-use agent) never writes directly to the database or modifies monetary fields. Deterministic
Python and DuckDB rules verify every single row. Dealership controllers explicitly approve any
change touching money. Zero silent writes. Zero unexplained dollars.

## 1. Product Overview
Field Specification
App Name Migration Copilot (AI-Verified Dealership Data Migration)
Shrivastava) · Theme 1: AI & Automation, Intelligent Solutions for Operations
Tagline An AI-assisted tool that turns messy legacy dealership exports into a verified,
Tekion-ready data package, complete with a signed before-and-after reconciliation
report.
Target Ecosystem Automotive retail dealerships migrating from legacy Dealer Management Systems
(DMS) to Tekion Partner Cloud (aligned to the STAR — Standards for Technology in
Automotive Retail — data model).
Deployment Model Local-first, privacy-first web application (Python/FastAPI + in-memory/temp
DuckDB + lightweight React UI). No cloud database or external storage of customer
PII.

## 2. The Problem
Dealerships remain locked into legacy Dealer Management Systems (DMS) because switching
platforms carries severe financial and operational risk:
Fear of Data Loss: A flawed migration risks losing customer history, open repair orders (ROs), and
payment records.
Messy Legacy Exports: Legacy DMS platforms do not provide clean relational database access;
they export cryptic, vendor-specific CSV/XLSX spreadsheets where service notes, repair details,
and unmapped columns drop silently.
Late Error Discovery: Missing foreign-key links (such as orphaned open ROs) and mismatched
financial balances typically surface after launch, when the legacy system is already being turned
off.

High Cost & Duplicate Bloat: Industry benchmarks show Asbury Automotive's Tekion rollout
expense at roughly $6M per quarter (anchored at ~$7M across 47 stores, or ~$149K per rooftop),
while 20–40% of dealership customer records are duplicates spread across Sales, Service, and
Accounting.
Why Standard Cloud ETL Fails: Cloud migration tools like AWS DMS and Oracle OCI expect direct
database connections and only verify that bytes transferred; they do not understand dealership
semantics, validate ISO 3779 VINs or RO math, deduplicate cross-department customers, or
produce a controller-signed financial proof artifact.

## 3. Core Value Proposition & Architectural Guardrails
Migration Copilot bridges the gap between raw legacy exports and a Tekion-ready import package
through four non-negotiable pillars:
1. Safe Division of Work: Claude only proposes column mappings from cryptic legacy headers to
STAR-aligned target fields, assigns confidence scores and reasoning, and flags unrecognized
columns. Deterministic Python + DuckDB code validates every rule on every row (100% coverage).
Human controllers review and explicitly approve or reject any change touching money (ro_total,
line_total, debit_amount, credit_amount, customer_deposit, balance_due) or any Tier 3
exception.
2. Privacy Wall (FTC Safeguards Aligned): Zero Personally Identifiable Information (PII) ever leaves
the local machine or reaches the Claude API. Only masked schema metadata (column names,
inferred types, null rates, and masked pattern samples) is sent to Claude. Strict Pydantic schemas
validate all AI outputs to prevent prompt injection from file contents. Real customer data stays in a
local, encrypted, temporary DuckDB workspace that is wiped after export.

## 3. Three-Tier Deterministic Routing (Zero Silent Writes):
Tier 1 — Auto-Apply to Staging: All VIN, FK, math, and type rules pass cleanly. Logged directly
in reconciliation_ledger with no human touch.
Tier 2 — One-Click Approve: Validator-approved non-financial fixes (e.g., high-confidence fuzzy
customer merge, date-format normalization) shown side-by-side for fast sign-off.
Tier 3 — Human Review Queue: Invalid VIN check digits, orphaned open ROs, unbalanced GL
journals, or any record/fix affecting money. Blocked until dealer staff resolve.
4. Signed Audit Proof (Hero Deliverable): Outputs a STAR-aligned, Tekion-ready data package
alongside a Signed Before & After Reconciliation Report (PDF + JSON) containing control totals,
duplicate merge lineage, quarantined fields/exceptions, and a tamper-evident SHA-256 file
fingerprint, timestamp, and controller sign-off.
Modeled Commercial Impact (Assumptions Only)
All business impact figures below are explicitly labeled as modeled assumptions anchored to the Asbury baseline
(~$7M / 47 stores, ~$149K per rooftop) and Tekion 60-day / 30-day implementation terms:

Mapping & Cleanup Labor: Approximately 55% labor reduction (modeled assumption).
Trial Balance Cycle: Compressed from 60 days to 35 days (modeled assumption).
Buy/Sell 30-Day Sprint: Compressed from 30 days to 12 days (modeled assumption).
Schedule Penalty Avoidance: Helps avoid a 30% pre-launch schedule penalty fee (modeled
assumption).

## 4. Target Personas
Persona Role & Context Primary Goal Key Pain Point App
Permissions
Dealership
Controller
(Primary Approver)
Accounting lead
responsible for
dealership financial
integrity, trial balances,
and sign-off before DMS
cutover.
Prove zero
unexplained dollars
between legacy
exports and the
verified Tekion
package before
signing off.
Terrified of silent
write errors,
unbalanced GL
journals, or RO
totals shifting
without an audit
trail.
Role:
controller.
Inspect all
queues,
approve/reject
Tier 2 & Tier 3
(including
money), execute
final SHA-256
Sign-Off &
Export.
Data Migration
Specialist
(Primary Operator)
Tekion implementation
consultant or technical
specialist who ingests
legacy CSV/XLSX
exports and runs trial
conversions.
Map cryptic legacy
columns to STAR
schemas quickly
without writing
throwaway scripts per
dealership.
Spends weeks
decoding
undocumented
legacy headers,
chasing broken
FKs, and merging
duplicate
customer lists.
Role:
specialist.
Upload files, run
AI mapping,
resolve non-
financial Tier 2
items,
map/quarantine
columns.
Cannot approve
money or sign
off export.
Dealer Principal /
GM
(Executive
Stakeholder)
Dealership owner or
General Manager
accountable for cutover
timeline, dual-system
burn rate, and customer
retention.
Switch to Tekion on
schedule without
disrupting active
service bays or losing
customer history.
Reluctant to
approve DMS
migration due to
fear of post-
launch chaos and
unverified vendor
promises.
Role: viewer.
Read-only
access to
dashboard
metrics and the
final Signed
Reconciliation
Report.

## 5. Feature Scope (project Prototype)
Must-Have Features (Core End-to-End Loop — In Scope)
1. Synthetic Legacy-DMS Data Generator & Loader: One-click generator creating 6 realistic, messy
dealership CSV exports (legacy_customers_sales.csv, legacy_customers_service.csv,
legacy_vehicles.csv, legacy_repair_orders.csv, legacy_ro_lines.csv,
legacy_gl_journals.csv) with deliberately injected, ground-truth-labeled flaws (bad VINs,
broken RO sums, unbalanced GL journals, orphaned open ROs, odometer rollbacks, duplicate
customers, cryptic/unknown columns).
2. Step 1 — File Ingestion: Upload CSV/XLSX files into a local, temporary DuckDB workspace
(raw_* staging tables).
3. Step 2 — Profiling & PII Masking: Automated column profiling (inferred types, null rates, distinct
counts) and deterministic PII masking before any AI call, with a transparent Privacy Wall preview
showing the exact payload sent to Claude.
4. Step 3 — AI Column Mapping Agent (Claude Tool-Use + Pydantic): Single orchestrator agent
calling tools once per table (not row-by-row) to propose legacy-to-STAR column mappings with
confidence scores (0.0–1.0) and reasoning. Includes an automatic revision loop when a validator
fails. Unrecognized columns are placed in quarantined_columns and never dropped.
5. Step 4 — Deterministic Rule Engine: Python + DuckDB validators running 100% row coverage for
RULE_VIN_001 (ISO 3779 VIN check digit), RULE_ODO_002 (odometer monotonicity),
RULE_RO_003 (RO line sums equal RO header total), RULE_GL_004 (GL debits equal credits),
RULE_FK_005 (open ROs link to valid customers/vehicles), RULE_TYPE_006 (required
fields/types), and RULE_MONEY_007 (hard financial guardrail).
6. Step 5 — Cross-Department Deduplication (rapidfuzz): Matches duplicate customers across
Sales, Service, and Accounting using weighted fuzzy similarity, merges into customers_unified,
and records old-to-new ID tracking in merge_lineage.
7. Step 6 — Three-Tier Routing & Controller Review UI: Automatic routing into Tier 1, Tier 2, and Tier
3. Side-by-side diff interface for Controllers to inspect legacy vs. proposed values and Approve /
Reject / Override with mandatory comments. Export button is hard-locked until
unexplained_dollars == 0.00 and all Tier 3 items are resolved.
8. Step 7 — Verified STAR Package & Signed Reconciliation Report: Exports STAR-aligned CSVs
plus a Signed Before & After Reconciliation Report (PDF + JSON) containing control totals,
duplicate merge lineage, quarantined fields/exceptions, and a tamper-evident SHA-256 fingerprint
+ timestamp + controller sign-off. Includes one-click workspace teardown to wipe temporary
DuckDB files.

## 9. Lightweight Role-Based Local Auth: Local session auth supporting admin, controller,
specialist, and viewer roles with strict permission enforcement on financial approvals and
final sign-off.
10. Evaluation Harness: Automated benchmark script comparing pipeline outputs against synthetic
ground truth to compute Field Mapping Accuracy, Fault Precision/Recall, and Dedup F1 Score.

Nice-to-Have Features (Build Only If Core Loop Is Complete)
Reusable Mapping Memory: Save approved legacy-to-STAR column mappings to a local JSON
template so subsequent uploads from the same legacy DMS vendor auto-suggest prior mappings.
Bulk Tier 2 Approval: "Approve All Verified Tier 2 Fixes" button for high-confidence non-financial
normalizations (e.g., date formats).
Keyboard-First Review Shortcuts: A (Approve), R (Reject), J/K (Next/Prev item) in the
Controller Review Queue.
Downloadable Audit Bundle (.zip): Single archive bundling the STAR-aligned CSVs, JSON report,
PDF report, and .sha256 checksum file.

## 6. User Stories
1. As a Data Migration Specialist, I want to upload multiple legacy CSV/XLSX exports (or load the
synthetic demo dataset) into a local workspace so that I can begin a migration without needing
direct legacy database access.
2. As a Dealership Controller, I want to inspect the exact masked schema metadata before it is sent
to Claude so that I can verify zero customer PII leaves our local environment.
3. As a Data Migration Specialist, I want the AI agent to propose mappings from cryptic legacy
columns (e.g., CUST_NM_1, RO_TOT_AMT) to STAR target fields with confidence scores and
reasoning so that I do not have to map hundreds of columns manually.
4. As a Data Migration Specialist, I want unrecognized legacy columns (e.g., SVC_BAY_NOTES_OLD)
to be quarantined rather than silently dropped so that historical dealership notes are preserved for
review.
5. As a Data Migration Specialist, I want deterministic Python/DuckDB checks to run on every single
row so that invalid VINs, odometer rollbacks, orphaned open ROs, and math errors are caught with
100% coverage.
6. As a Data Migration Specialist, I want duplicate customer records across Sales, Service, and
Accounting to be matched via fuzzy logic and merged into one unified profile with old-to-new ID
lineage so that customer history stays intact.
7. As a Dealership Controller, I want clean records that pass all rules to auto-apply to staging (Tier 1)
and be logged in the reconciliation ledger so that I only spend time on genuine exceptions.
8. As a Dealership Controller, I want validator-approved non-financial fixes (Tier 2, such as date-
format normalization or high-confidence customer merges) shown side-by-side for one-click
approval so that I can clear routine items rapidly.
9. As a Dealership Controller, I want any record touching money (RO totals, GL balances, deposits) or
failing a critical rule (Tier 3) to be automatically blocked from export so that no AI or script can
silently alter financial figures.
10. As a Dealership Controller, I want to compare legacy vs. proposed values side-by-side in the
Human Review Queue and record an Approve or Reject decision with a comment so that every
financial resolution has an audit trail.

11. As a Data Migration Specialist, I want the system to prevent me from approving money-touching
Tier 3 items or signing off the final report so that separation of duties is strictly enforced.

## 12. As a Dealership Controller, I want the Export action to remain hard-locked until
unexplained_dollars == $0.00 and all Tier 3 items are resolved so that an incomplete or
unbalanced package can never be released.
13. As a Dealer Principal / Controller, I want to download a Signed Before & After Reconciliation
Report (PDF + JSON) stamped with a SHA-256 fingerprint, timestamp, and controller sign-off so
that both the dealership and Tekion share one tamper-evident proof artifact.
14. As a Dealership Controller, I want a one-click Workspace Teardown after export that wipes
temporary DuckDB files so that no sensitive customer data remains on disk.

## 7. Explicit Out of Scope (project Prototype)
Direct Legacy DMS Database Connectors: No live ODBC/JDBC/API connections to CDK, Reynolds
& Reynolds, or Dealertrack. Input is strictly file-based (CSV/XLSX).
Direct Push to Tekion Production APIs: Output is a verified, STAR-aligned local data package
ready for any Tekion connector or cloud pipeline; no live Tekion Partner Cloud API credentials or
push integration.
Cloud BaaS / Multi-Tenant SaaS: No Supabase, Firebase, AWS RDS, or cloud file storage.
Everything runs locally for privacy-first compliance.
Enterprise SSO / OAuth: No Okta, Active Directory, or Google OAuth. Uses lightweight local role-
based session auth.
Real Dealership Customer Data: No real PII or production dealership exports will be ingested
during the project; all validation uses the synthetic flaw-injected dataset.
Full STAR Schema Coverage (100+ Entities): Scoped to the 5 core operational and financial
entities: Customers (Sales/Service/Accounting), Vehicles, Repair Orders, RO Line Items, and GL
Journals.

## 8. Success Metrics (Tied to Validation Plan)
Metric Prototype Target Measurement Method
Field Mapping Accuracy ≥ 90% Automated evaluation harness comparing Claude's
proposed STAR mappings against the synthetic
generator's ground-truth schema map.
Fault Detection Precision ≥ 95% TP / (TP + FP) on deliberately injected flaws (bad VINs,
broken RO totals, unbalanced GL journals, orphaned
open ROs, odometer rollbacks).
Fault Detection Recall ≥ 98% TP / (TP + FN) ensuring virtually zero injected flaws
slip past deterministic validators.

Metric Prototype Target Measurement Method
Duplicate Matching F1 Score ≥ 0.90 Harmonic mean of precision and recall on synthetic
cross-department customer duplicates (Sales vs.
Service vs. Accounting).
Zero Unexplained Dollars 100% Hard Gate
($0.00)
Export endpoint returns HTTP 409 Conflict if
abs(legacy_total - verified_total) > 0
without explicit Controller resolution.
PII Leakage to AI 0 bytes Automated unit test asserting that zero raw customer
names, emails, phones, or addresses appear in
outbound Anthropic API payloads.
End-to-End Demo Time ≤ 5 minutes Full walkthrough from file upload to signed PDF/JSON
report and local workspace teardown.

## 9. Five-Minute Demo Script (Judge Walkthrough)
Time Stage Presenter Action What Judges See
0:00–0:45 1. Setup & Ingest Log in as specialist on
/login. On /upload, click
"Load Synthetic Legacy DMS
Bundle" (6 messy CSVs, ~500
rows with injected flaws).
Instant ingestion into local DuckDB.
Row counts and raw cryptic headers
(CST_NM, VH_ID_17,
RO_AMT_TOT) appear.
0:45–1:30 2. Privacy Wall & AI
Mapping
Open /profile to show PII
masking, then click "Run Claude
Mapping Agent" on /mapping.
Live JSON preview of PII-free
payload sent to Claude. AI returns
STAR mappings with confidence
badges, reasoning, and quarantines
2 unknown columns instead of
dropping them.
1:30–2:30 3. Deterministic
Rules & Dedup
Click "Run Rule Engine"
(/validation) and "Run
Deduplication" (/dedup).
100% row scan flags invalid ISO
3779 VINs, broken RO totals,
unbalanced GL journals, and
orphaned open ROs. rapidfuzz
surfaces cross-department
customer duplicates with match
scores.
2:30–3:45 4. Controller Money
Gate
Show Export is LOCKED (Red
banner: unexplained dollars > $0).
Switch role to controller and
open /review-queue.
Tier 1 clean records auto-applied.
Approve a Tier 2 fuzzy merge in one
click. Open a Tier 3 broken RO total
side-by-side, inspect line-sum diff,
and click Approve & Resolve with a
note.

Time Stage Presenter Action What Judges See
3:45–4:45 5. Signed Report &
Teardown
Navigate to /report.
Unexplained dollars now equals
$0.00. Click "Sign & Export
Package", then "Wipe Temp
Workspace".
Downloads STAR CSVs + Signed
Reconciliation Report (PDF/JSON)
with control totals, merge lineage,
quarantined columns, and SHA-256
stamp. Confirms temp DuckDB
deletion.
4:45–5:00 6. Validation Proof Open the Evaluation Metrics
drawer/modal from the
benchmark harness.
Displays measured Mapping
Accuracy, Fault Precision/Recall,
and Dedup F1 on the synthetic
ground-truth bundle.

## 10. Assumptions
1. Synthetic Dataset Scale: The default demo bundle generates ~500 total records across 6 CSV
files (~150 customers with ~30% duplicates, ~100 vehicles, ~120 ROs, ~250 RO lines, ~60 GL
journal lines) so the entire pipeline including Claude API calls completes in under 15 seconds
during a live demo.
2. Single-Table AI Mapping Scope: Claude maps one table's masked schema per tool-use call (6
lightweight calls per migration run), keeping total API cost under ~$0.05 per full demo run.
3. Local Session Auth: Because this is a local-first project prototype, role switching (specialist
↔  controller) is supported via a login/role-switcher screen with local signed session tokens
rather than external identity providers.

## 4. Currency & Rounding: All monetary fields are stored and compared using exact decimal
arithmetic (DECIMAL(12, 2) in DuckDB, Decimal in Python) to prevent floating-point rounding
drift.
