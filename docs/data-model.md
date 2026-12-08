# Data Model

Migration Copilot — DuckDB Schema, RBAC & API
Spec
Local-First Data Model, Validation Rules, PII Firewall, FastAPI Contracts & Synthetic Generator
Storage & Integrity Guarantee: Every migration run executes inside an isolated, temporary local
DuckDB database (./tmp_workspaces/{migration_id}/workspace.duckdb). All monetary
columns use exact DECIMAL(12, 2). Zero customer PII is sent outside localhost, and the entire
temporary directory is wiped after package export.

## 1. Raw Staging Tables (Ingested Legacy Exports)
Each uploaded CSV/XLSX is ingested verbatim as VARCHAR columns into a raw_* DuckDB table
alongside an auto-generated _raw_row_num BIGINT so no malformed dates, shifted rows, or
unrecognized columns are lost at load time.
DuckDB Table Legacy Source File Cryptic Legacy Columns (Synthetic Baseline)
raw_customers_sales legacy_customers_sa
les.csv
_raw_row_num, SLS_CUST_ID, CST_FNAME,
CST_LNAME, EMAIL_ADDR, PH_NUM,
STR_ADDR, DEP_BAL_AMT, LEGACY_FLAG_X
raw_customers_servi
ce
legacy_customers_se
rvice.csv
_raw_row_num, SVC_CUST_NO, FULL_NM,
CONTACT_MAIL, MOBILE_NO, MAILING_ADDR,
AR_BAL_DUE
raw_vehicles legacy_vehicles.csv _raw_row_num, VH_ID_17, MOD_YR, VEH_MK,
VEH_MDL, TRIM_CD, ODO_LAST,
OWNER_REF_ID
raw_repair_orders legacy_repair_order
s.csv
_raw_row_num, RO_NUM, CUST_REF,
VIN_REF, RO_STAT, OPEN_DT, CLOSE_DT,
ODO_IN, RO_AMT_TOT, BAL_OWED,
OLD_BAY_NOTE_99
raw_ro_lines legacy_ro_lines.csv _raw_row_num, LINE_UID, RO_NUM_FK,
SEQ_NO, OP_CD, JOB_DESC, LBR_AMT,
PRT_AMT, LN_TOT_AMT
raw_gl_journals legacy_gl_journals.
csv
_raw_row_num, JRNL_ID, LN_ID, POST_DT,
ACCT_NO, ACCT_DESC, DR_AMT, CR_AMT,
MEMO_TXT

## 2. Core STAR-Aligned & Workflow Tables (DuckDB)
All workflow, verification, and canonical STAR target tables reside in the same workspace DuckDB
instance. Foreign keys are enforced logically by the deterministic rule engine (RULE_FK_005) so
invalid legacy rows can be staged, flagged, and reviewed rather than crashing ingestion.

### 2.1 Mapping & Quarantine Tables
Table Column DuckDB Type Constraints & Notes
mapping_proposal
s
proposal_id VARCHAR PK (UUID v4)
migration_id VARCHAR NOT NULL; indexed
legacy_table /
legacy_column
VARCHAR NOT NULL; composite unique per
migration
target_table /
target_column
VARCHAR Must exist in canonical STAR schema
confidence DOUBLE 0.00–1.00 from Claude proposal
reasoning VARCHAR AI explanation (10–500 chars)
transform_hint VARCHAR none | trim_upper |
parse_date_iso |
parse_decimal |
strip_currency
status /
retry_count
VARCHAR / INT proposed_high_confidence |
needs_review | confirmed |
overridden
quarantined_colu
mns
quarantine_id VARCHAR PK (UUID v4)
migration_id VARCHAR NOT NULL; indexed
legacy_table /
legacy_column
VARCHAR Unrecognized or < 0.60 confidence
column
reason /
sample_pattern
VARCHAR Masked pattern only; zero raw PII
null_rate DOUBLE Profiled null percentage (0.0–1.0)
resolution_status
/ resolved_target
VARCHAR QUARANTINED |
MAPPED_MANUALLY |
PRESERVE_QUARANTINED

### 2.2 Canonical STAR-Aligned Entity Tables
Table Column DuckDB Type Constraints & Notes
customers_unifie
d
unified_customer_
id
VARCHAR PK (CUST-U-XXXXX)
first_name /
last_name
VARCHAR PII (local only, never sent to AI)
email / phone /
address
VARCHAR PII (local only); phone normalized to
10 digits
customer_deposit DECIMAL(12,
2)
Money field (RULE_MONEY_007
protected)

Table Column DuckDB Type Constraints & Notes
balance_due DECIMAL(12, 2) Money field
(RULE_MONEY_00
7 protected)
source_departmen
ts / tier
VARCHAR / INT e.g.,
SALES,SERVICE
; Tier 1, 2, or 3
merge_lineage lineage_id VARCHAR PK (UUID v4)
unified_customer_
id
VARCHAR FK →
customers_unified.unified_c
ustomer_id
legacy_source_tab
le /
legacy_customer_i
d
VARCHAR Traces every merged record back to
original ID
match_score /
match_method
DOUBLE /
VARCHAR
rapidfuzz weighted score (0–
100)
status /
approved_by
VARCHAR PENDING | APPROVED |
REJECTED
vehicles vin VARCHAR PK (17-char normalized uppercase)
model_year / make
/ model / trim
INT / VARCHAR Standard STAR vehicle attributes
current_odometer /
unified_customer_
id
INT / VARCHAR FK →  customers_unified
vin_valid / tier BOOLEAN / INT Output of RULE_VIN_001
repair_orders ro_id VARCHAR PK
unified_customer_
id / vin
VARCHAR FKs →  customers_unified,
vehicles
status VARCHAR OPEN | CLOSED | VOID
ro_open_date /
ro_close_date
DATE ISO 8601 dates
odometer_reading INT Checked by RULE_ODO_002
ro_total /
calculated_line_s
um / balance_due
DECIMAL(12,
2)
Money fields; checked by
RULE_RO_003 &
RULE_MONEY_007
ro_lines ro_line_id VARCHAR PK
ro_id VARCHAR FK →  repair_orders.ro_id;
indexed

Table Column DuckDB Type Constraints & Notes
line_number /
op_code /
description
INT / VARCHAR Service operation
details
labor_amount /
parts_amount /
line_total
DECIMAL(12, 2) Money fields;
summed per
ro_id
gl_journals journal_entry_id VARCHAR PK
entry_date /
description
DATE /
VARCHAR
Posting date and journal header
memo
total_debits /
total_credits
DECIMAL(12,
2)
Aggregated from
gl_journal_lines
is_balanced /
tier
BOOLEAN / INT Output of RULE_GL_004
gl_journal_line
s
gl_line_id VARCHAR PK
journal_entry_id VARCHAR FK →
gl_journals.journal_entry_i
d; indexed
account_code /
account_name /
memo
VARCHAR Chart of accounts reference
debit_amount /
credit_amount
DECIMAL(12,
2)
Money fields (RULE_MONEY_007
protected)

### 2.3 Validation, Review Queue, Reconciliation & Sign-Off Tables
Table Columns Types Keys, Indexes & Purpose
validation_findi
ngs
finding_id (PK),
migration_id,
rule_id, severity,
tier, touches_money,
entity_table,
record_ref,
legacy_value,
expected_value,
delta_amount,
message, created_at
VARCHAR, INT,
BOOLEAN,
DECIMAL(12,2
), TIMESTAMP
Indexed on (migration_id,
tier, rule_id). Stores every
deterministic check failure across
100% of rows.

Table Columns Types Keys, Indexes & Purpose
review_queue review_id (PK),
migration_id, tier,
item_type,
entity_table,
record_ref, rule_id,
touches_money,
legacy_payload_json
,
proposed_payload_js
on, dollar_delta,
status, reviewer_id,
reviewer_role,
decision,
decision_note,
decided_at
VARCHAR, INT,
BOOLEAN,
DECIMAL(12,2
), TIMESTAMP
Indexed on (migration_id,
tier, status). Powers side-by-
side Controller UI. status:
PENDING | APPROVED |
REJECTED.
reconciliation_l
edger
ledger_id (PK),
migration_id,
entity_table,
record_ref, tier,
action,
legacy_amount,
verified_amount,
variance_amount,
actor, logged_at
VARCHAR, INT,
DECIMAL(12,2
), TIMESTAMP
Append-only audit log of every Tier 1
auto-apply and Tier 2/3 human
resolution.
signoff_records signoff_id (PK),
migration_id,
sha256_hash,
signed_by_user,
signed_by_role,
attestation_text,
total_legacy_dollar
s,
total_verified_doll
ars,
unexplained_dollars
, signed_at_utc
VARCHAR,
DECIMAL(12,2
), TIMESTAMP
Immutable record written only when
unexplained_dollars ==
0.00 and tier_3_pending ==
0.

## 3. Complete Deterministic Validation Rules Catalog
Rule ID Severity Tier Deterministic Logic & Failure Trigger
RULE_VIN_00
1
CRITICAL Tier 3 Validates 17-char charset [A-HJ-NPR-Z0-9]{17} and
ISO 3779 weighted modulo-11 check digit at position 9.
Fails on illegal chars (I/O/Q), wrong length, or check-digit
mismatch.
RULE_ODO_00
2
CRITICAL Tier 3 Orders all ROs per vin by ro_open_date; fails if
odometer_reading < prev_odometer_reading
(odometer rollback) or negative mileage.

Rule ID Severity Tier Deterministic Logic & Failure Trigger
RULE_RO_003 CRITICAL Tier 3
(Money)
Computes SUM(ro_lines.line_total) grouped by
ro_id; fails if ABS(calculated_sum - ro_total) >
Decimal("0.00").
RULE_GL_004 CRITICAL Tier 3
(Money)
Computes SUM(debit_amount) -
SUM(credit_amount) per journal_entry_id; fails if
variance ≠ $0.00.
RULE_FK_005 CRITICAL Tier 3 Verifies every repair_orders row with status =
'OPEN' references a valid unified_customer_id and
vin.
RULE_TYPE_0
06
WARNING /
CRITICAL
Tier 2 / Tier 3 Checks required non-null fields and type parsing. Auto-
normalizable dates (e.g., MM/DD/YYYY →  ISO) route to
Tier 2; unparseable/missing required fields route to Tier 3.
RULE_MONEY_
007
HARD GATE Tier 3
(Forced)
Unconditionally escalates any proposed change to
ro_total, line_total, debit_amount,
credit_amount, customer_deposit, or
balance_due to Tier 3 for Controller sign-off.

## 4. Authentication, Roles & Permissions Matrix
Uses lightweight local session auth: POST /api/auth/login verifies demo credentials against an in-
memory seeded user table and sets an HttpOnly, SameSite=Lax HMAC-SHA256 signed session
cookie (signed with SESSION_SECRET_KEY). FastAPI dependency require_role([...]) enforces
RBAC on every route.
Action / Capability admin controller specialist viewer
Upload CSVs / Load Synthetic
Bundle
Allow Allow Allow Deny (403)
Run AI Mapping / Confirm Mappings
/ Quarantine
Allow Allow Allow Deny (403)
Run Rule Engine & Deduplication Allow Allow Allow Deny (403)
Approve Non-Financial Tier 2 Items Allow Allow Allow Deny (403)
Approve/Reject Tier 3 & Money-
Touching Items
Allow Allow Deny (403) Deny (403)
Execute SHA-256 Sign-Off &
Package Export
Allow Allow Deny (403) Deny (403)
Wipe Temporary Local DuckDB
Workspace
Allow Allow Deny (403) Deny (403)
View Reconciliation Report &
Evaluation Metrics
Allow Allow Allow Allow

## 5. PII Classification, Encryption & Workspace Lifecycle
Field / Artifact PII? Masking Before Claude API Local Storage & Teardown
first_name,
last_name,
address
Yes (Direct) Replaced with
[MASKED_NAME:
<Alpha(n)>]
Local temp DuckDB only;
deleted on wipe.
email, phone Yes (Direct) [MASKED_EMAIL:
a***@d***.com] / (XXX)
XXX-XXXX
Local temp DuckDB only;
deleted on wipe.
vin Quasi-ID [PATTERN_VIN: 17-CHAR-
ALPHANUM]
Validated locally via ISO 3779;
deleted on wipe.
Monetary Amounts Financial [PATTERN_DECIMAL:
$###.##]
Exact DECIMAL(12,2) in
local DuckDB.
Exported Temp Artifacts Contains PII Never sent to AI Encrypted at rest via per-
session Fernet key until
downloaded; wiped via
shutil.rmtree.
Workspace Lifecycle: (1) CREATE isolated folder ./tmp_workspaces/{migration_id}/ + DuckDB
file + in-memory Fernet key →  (2) PROCESS all 7 steps locally →  (3) EXPORT & SIGN STAR CSVs +
PDF/JSON report →  (4) WIPE closes DuckDB connection, deletes folder & WAL files, zeroes Fernet
key.

## 6. FastAPI Endpoint Specification
Method & Path Roles Request / Response Contract
POST /api/auth/login
POST
/api/auth/logout
GET /api/auth/me
Public / Auth Req: { "role", "password" }. Res: { "user_id",
"display_name", "role" } + signed cookie.
POST
/api/upload/files
POST
/api/upload/synthetic
specialist,
controller,
admin
Uploads multipart CSV/XLSX or generates synthetic bundle.
Res: { "migration_id", "tables": [{
"table_name", "row_count", "columns" }] }.
GET
/api/profile/{migrati
on_id}
All Auth Res: Column stats + masked_profiles (exact PII-free
JSON sent to Claude) + pii_firewall_verified:
true.
POST
/api/mapping/{migrati
on_id}/run
PATCH
/api/mapping/{proposa
l_id}
specialist,
controller,
admin
Triggers Claude tool-use agent per table. Res: {
"proposals": [...], "quarantined": [...],
"ai_fallback_mode": bool }. PATCH confirms or
remaps a column.

Method & Path Roles Request / Response Contract
POST
/api/validation/{migr
ation_id}/run
GET
/api/validation/{migr
ation_id}/findings
specialist+
/ All Auth
Runs RULE_VIN_001–RULE_MONEY_007. Res: {
"summary": { "tier1", "tier2", "tier3",
"unexplained_dollars" }, "findings": [...] }.
POST
/api/dedup/{migration
_id}/run
GET
/api/dedup/{migration
_id}/clusters
specialist+
/ All Auth
Runs rapidfuzz matching. Res: { "clusters": [{
"unified_id", "score", "tier",
"touches_money", "sources" }] }.
GET
/api/review/{migratio
n_id}/queue
POST
/api/review/{review_i
d}/decide
All Auth / RBAC
Enforced
Decide Req: { "decision":
"APPROVED"|"REJECTED", "note": str,
"resolved_amount"?: str }. Returns 403 if non-
controller touches money.
GET
/api/report/{migratio
n_id}/preview
POST
/api/export/{migratio
n_id}/signoff
GET
/api/export/{migratio
n_id}/download
All /
controller+
Signoff Req: { "controller_name", "attested":
true }. Returns 409 if blocked; else returns {
"sha256_hash", "signed_at_utc",
"download_urls" }.
POST
/api/workspace/{migra
tion_id}/wipe
GET
/api/evaluate/{migrat
ion_id}
controller+
/ All Auth
Wipe deletes local DuckDB folder. Evaluate compares
outputs vs. synthetic ground truth: {
"mapping_accuracy", "precision", "recall",
"dedup_f1" }.

## 7. Synthetic Data Generator Spec (backend/app/synthetic/generator.py)
Generates a deterministic seeded dataset (default seed=42) across 6 CSV files plus
ground_truth_manifest.json so the evaluation harness can compute exact Precision, Recall, F1,
and Mapping Accuracy:

Flaw / Dataset Category Injected Count /
Rate
Expected Rule /
Tool Exact Injection Specification
Cross-Dept Customer
Duplicates
45 duplicate pairs
(~30% of 150
customers)
rapidfuzz
Dedup (Tier 2 & Tier
3)
Same person in Sales & Service with
typos (Jon vs John), formatted vs.
raw phones, or slight address
abbreviations; 5 pairs carry non-zero
deposits (forced to Tier 3).
Invalid ISO 3779 VINs 8 of 100 vehicles
(8%)
RULE_VIN_001
(Tier 3)
4 check-digit mismatches at pos 9; 2
illegal letters (I, O); 2 truncated 16-
char VINs.
Odometer Rollbacks 4 of 120 ROs
(3.3%)
RULE_ODO_002
(Tier 3)
Later ro_open_date on same VIN
shows lower mileage than earlier RO
(e.g., 48,200 →  41,900).
Broken RO Totals 6 of 120 ROs (5%) RULE_RO_003 +
RULE_MONEY_00
7
Header RO_AMT_TOT differs from
SUM(ro_lines.LN_TOT_AMT) by
$12.50 to $340.00.
Unbalanced GL Journals 3 of 20 journal
entries (15%)
RULE_GL_004 +
RULE_MONEY_00
7
Journal debits exceed credits by $45.00,
$120.00, and $500.00.
Orphaned Open ROs 4 of 120 ROs
(3.3%)
RULE_FK_005
(Tier 3)
RO_STAT = 'OPEN' referencing
nonexistent CUST_REF or VIN_REF.
Non-ISO Dates 15 rows across
ROs
RULE_TYPE_006
(Tier 2)
Mixed MM/DD/YYYY and DD-Mon-YY
strings eligible for one-click ISO
normalization.
Unrecognized Columns 2 legacy columns Quarantine
(quarantined_c
olumns)
LEGACY_FLAG_X in Sales Customers
and OLD_BAY_NOTE_99 in Repair
Orders.

## 8. Assumptions

## 1. Seeded Demo Credentials: Local auth seeds four demo accounts (controller, specialist,
admin, viewer) with simple demo passwords configured in auth.py so judges can test role
guards immediately without signup friction.
2. Logical FK Enforcement in Staging: DuckDB tables intentionally omit hard SQL FOREIGN KEY
constraints on staging inserts so broken legacy rows (such as orphaned open ROs) load cleanly
and are surfaced by RULE_FK_005 in the Controller UI rather than failing silently at import.

## 3. Ground-Truth Manifest Isolation: ground_truth_manifest.json is used exclusively by
evaluator.py for benchmark scoring and is never read by the AI mapper, rule engine, or
deduplicator.
