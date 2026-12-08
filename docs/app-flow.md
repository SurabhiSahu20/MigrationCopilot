# Application Flow

Migration Copilot — Screen & Interaction Map
Every Route, Role Guard, 7-Step Pipeline Transition, Edge State & Modal Contract
Flow Design Mandate: Every transition enforces the core rule: "AI proposes, deterministic code
verifies, humans approve money." Users progress linearly through the 7-step migration pipeline, while
hard route and action guards lock final export until unexplained_dollars == $0.00 and all Tier 3
exceptions are resolved by a controller.

## 1. Complete Screen & Route Inventory
Route Screen Name Purpose & Primary UI Elements Role Access & Actions
/login Login & Role
Select
Entry screen for local session auth.
Displays dealership workspace banner
and role cards (controller,
specialist, admin, viewer)
with demo credentials.
Public entry point. Sets
signed session cookie/token
and redirects to /upload
(or /report for viewer).
/upload Step 1: Ingest
Files
Drag-and-drop CSV/XLSX uploader,
one-click "Load Synthetic Legacy DMS
Bundle" button, staged file table
showing row counts, file sizes, and
raw cryptic headers.
specialist, admin,
controller can
upload/load bundle.
viewer sees read-only
summary.
/profile Step 2: Profile &
Masking
Column-level stats (inferred type, null
rate, distinct count), PII tag badges,
and the Privacy Wall Preview showing
masked patterns vs. local-only real
data.
All roles can inspect.
specialist / admin /
controller can click
"Proceed to AI Mapping".
/mapping Step 3: AI
Mapping Review
Triggers Claude tool-use agent per
table. Displays proposed Legacy →
STAR mappings with confidence
badges, AI reasoning, retry status, and
a dedicated Quarantined Columns tab.
specialist / admin /
controller can confirm
mappings, manually remap,
or keep columns
quarantined.
/validation Step 4: Validation
Findings
Executes deterministic
Python/DuckDB rules
(RULE_VIN_001–
RULE_MONEY_007). Shows pass/fail
summary cards, filterable findings
table by Rule ID and Tier, and row-level
error details.
specialist / admin /
controller can trigger
rule checks and drill into
failing records.
/dedup Step 5:
Deduplication
Review
Executes rapidfuzz cross-
department matching (Sales, Service,
Accounting). Lists candidate clusters
with weighted match score (0–100),
Tier badge, and unified profile preview.
specialist / admin /
controller can run
dedup and send clusters to
the Review Queue.

Route Screen Name Purpose & Primary UI Elements Role Access & Actions
/review-
queue
Step 6: Human
Review Queue
Tabbed queue for Tier 1 (Auto-Applied
Log), Tier 2 (One-Click Approve), and
Tier 3 (Blocked / Money & Critical).
Includes Side-by-Side Diff Card and
mandatory decision comment input.
specialist can approve
non-financial Tier 2 only.
controller / admin
can approve/reject Tier 2 &
Tier 3 (including money).
/report Step 7:
Reconciliation &
Sign-Off
Displays the 4-section Before & After
Reconciliation Report (Control Totals,
Merge Lineage,
Quarantined/Exceptions, Sign-Off
Stamp), Lock Banner if
unexplained_dollars > 0,
Export controls, and Wipe Temp
Workspace button.
All roles can view preview.
Only controller /
admin can click "Sign &
Export Package" and "Wipe
Workspace".

## 2. Navigation Structure & Persistent Chrome
Left Sidebar (240px fixed on desktop): Displays the Migration Copilot brand mark, vertical 7-step
pipeline navigation with live completion indicators (Pending, In Progress, Passed, Blocked),
and a bottom utility section containing the Evaluation Metrics trigger and Role Switcher / Logout.
Top Utility Bar (56px height): Displays the active migration_id (monospace), a live Privacy Wall
Active badge (confirming zero PII sent externally), a real-time Unexplained Dollars pill (Amber/Red
when > $0.00, Green when $0.00), and the logged-in user's name and role chip.
Step Progression Guardrails: Downstream steps in the sidebar remain visually disabled until their
immediate prerequisite has completed (e.g., /validation unlocks after /mapping proposals are
confirmed; /report is viewable anytime as a live status preview, but its Sign & Export action
remains locked until Step 6 clears all Tier 3 blockers).

## 3. Entry Point & Role-Based Flow
Entry Point: Unauthenticated visits to / or any protected route redirect to /login.
Auth & Demo Role-Switching Flow: User selects a role profile (controller, specialist, admin,
or viewer) and enters the local demo PIN/password →  POST /api/auth/login issues a local
signed session token →  Frontend stores session in AuthContext and routes to /upload (or
/report if role is viewer). During the 5-minute demo, clicking the role chip in the top bar opens
a fast Switch Role modal so the presenter can pivot from specialist to controller without
losing workspace state.
Role Separation Matrix:
specialist: Full operational control over Steps 1–5 and non-financial Tier 2 approvals.
Money-touching Tier 3 items show a locked tooltip: "Requires Dealership Controller approval
(RULE_MONEY_007)."
controller: Full inspection access plus exclusive authority to approve/reject financial Tier 3
discrepancies, execute SHA-256 Sign-Off & Export, and wipe the local workspace.

viewer (Dealer Principal / GM): Read-only access across all steps and downloadable access
to the signed Reconciliation Report once released.
admin: Full access across all operational and approval actions (for project
debugging/testing).

## 4. Main Pipeline Flowchart (Mermaid)
Copy the Mermaid definition below directly into documentation viewers or AI coding agents to
preserve exact route and state transitions:
flowchart TD
A[/login: Role Auth/] --> B[/upload: Step 1 Ingest CSV or Synthetic Bundle/]
B --> C[/profile: Step 2 Profile & PII Masking Wall/]
C --> D[/mapping: Step 3 Claude Tool-Use Mapping/]
D --> D1{Pydantic & Schema Valid?}
D1 -- No & Retries < 2 --> D
D1 -- No & Retries == 2 --> Q[Quarantine Unmapped Columns]
D1 -- Yes --> Q2[Unrecognized Columns -> quarantined_columns]
Q --> E[/validation: Step 4 Deterministic Rule Engine/]
Q2 --> E
E --> F[/dedup: Step 5 rapidfuzz Customer Dedup/]
F --> G{Safety Checkpoint: Touches Money OR Fails Rule?}
G -- No: All Rules Pass --> T1[Tier 1: Auto-Apply to Staging + Ledger Log]
G -- Non-Financial Fix --> T2[/review-queue: Tier 2 One-Click Approve/]
G -- Money or Critical Fail --> T3[/review-queue: Tier 3 Blocked Human Queue/]
T1 --> H{Release Gate: Tier 3 Pending == 0 AND Unexplained $ == 0.00?}
T2 --> H
T3 -- Controller Approves/Resolves --> H
H -- No: HTTP 409 Lock --> T3
H -- Yes: Controller Signs --> I[/report: Step 7 Export STAR Package + SHA-256
PDF/]
I --> J[Wipe Temp Local DuckDB Workspace]

## 5. Three Core User Journeys (Step-by-Step)
Journey 1: Happy Path (Clean Records →  Tier 1 Auto-Apply →  Export)
1. Login & Ingest: Specialist logs in at /login, lands on /upload, and clicks "Load Synthetic
Legacy DMS Bundle" (or drops clean CSVs). Backend loads raw_* tables in DuckDB and shows
row counts.
2. Profile & Privacy Check: Specialist clicks "Profile & Mask" →  navigates to /profile. Verifies PII
columns (names, emails, phones) are masked and clicks "Inspect Masked Payload" to confirm
zero raw PII.
3. AI Mapping: Specialist navigates to /mapping and clicks "Run Claude Mapping Agent". Claude
proposes mappings with confidence ≥ 0.85 for all standard fields. Specialist clicks "Confirm All
High-Confidence Mappings".

## 4. Verify & Dedupe: Specialist runs /validation (all clean rows pass RULE_VIN_001–
RULE_TYPE_006) and /dedup (high-confidence non-financial duplicates route to Tier 2).
5. Auto-Apply & Release: Clean rows auto-apply under Tier 1 and log to reconciliation_ledger.
Controller switches in, approves Tier 2 merges in one click, opens /report where
unexplained_dollars == $0.00, clicks "Sign & Export Package", downloads the STAR CSVs +
SHA-256 PDF report, and clicks "Wipe Temp Workspace".
Journey 2: Money-Discrepancy Path (Broken RO Total →  Tier 3 Block →  Controller Sign-Off)
1. Fault Detection: During Step 4 (/validation), DuckDB detects Repair Order RO-8841 where
SUM(ro_lines.line_total) = $1,240.00 but legacy header repair_orders.ro_total =
$1,420.50 (discrepancy: $180.50).

## 2. Deterministic Blocking: Rule engine emits findings for RULE_RO_003 and RULE_MONEY_007.
Router places RO-8841 into review_queue as Tier 3 (PENDING). Top bar updates immediately to
Unexplained Dollars: $180.50 (Red).
3. Release Gate Enforcement: If Specialist navigates to /report and clicks Export, the button is
disabled (and direct API calls return HTTP 409 Conflict). On /review-queue, Specialist can
inspect RO-8841 but Approve/Reject buttons are locked with a role guard message.
4. Controller Resolution: Dealership Controller switches into the session, opens /review-queue →
Tier 3 Tab, and clicks RO-8841. The Side-by-Side Diff Card displays the legacy header total
($1,420.50), each individual RO line item summing to $1,240.00, and the missing shop-
supplies delta ($180.50).
5. Audit Trail & Unlock: Controller selects "Accept Calculated Line Sum ($1,240.00) & Log Variance"
(or enters an approved adjustment), types mandatory audit reason ("Verified voided tire fee line in
DMS archive"), and clicks Approve & Resolve. review_queue updates to APPROVED,
unexplained_dollars drops to $0.00, the decision is written to the Reconciliation Report's
Exceptions section, and Export unlocks.
Journey 3: Unrecognized-Column Quarantine Path (Zero Silent Drops)

## 1. Cryptic Legacy Header: Ingested file legacy_repair_orders.csv contains an undocumented
column OLD_BAY_NOTE_99 with free-text technician comments.

## 2. AI Escalation: On /mapping, Claude inspects the masked profile and determines
OLD_BAY_NOTE_99 has no matching STAR field (confidence < 0.60). Instead of guessing or
omitting it, Claude calls flag_low_confidence_escalation and places it in
quarantined_columns.
3. Quarantine Inspection: Specialist sees an amber badge "2 Quarantined Columns" on /mapping
and opens the Quarantined Columns tab.
4. Resolution Choice: Specialist opens the Quarantine Action Drawer and either: (a) manually maps it
to a valid STAR field (e.g., service_notes) if a target exists, or (b) clicks "Keep Quarantined &
Preserve in Audit Pack".

5. Audit Proof: The column is never silently dropped; its name, legacy table, row fill rate, and staff
disposition appear explicitly in Section 3 (Quarantined Fields & Exceptions) of the final
Reconciliation Report.

## 6. Empty, Loading & Error States
Scenario Trigger Condition Exact UI & Backend Behavior
Empty Workspace No files uploaded yet on
/upload or visiting
downstream pages
early.
Shows centered empty state with primary CTA "Load
Synthetic Demo Bundle" and secondary dropzone for
CSV/XLSX upload. Downstream routes redirect to
/upload with a toast.
Loading / Processing Claude mapping calls,
DuckDB rule scans, or
PDF generation in flight.
Inline step spinner with real-time progress text (e.g.,
"Mapping table 3 of 6 via Claude (PII-free metadata only)...").
Action buttons disabled to prevent duplicate submissions.
Claude API Failure /
Timeout
Anthropic API returns
429, 5xx, timeout, or
missing API key.
Backend catches error without crashing, places unmapped
columns in quarantined_columns, and returns HTTP
200 with ai_fallback_mode: true. UI displays an
amber banner offering "Retry AI Mapping", "Load Cached
Demo Mapping", or manual dropdown mapping.
Validator Rejects AI
Mapping
Claude submits
duplicate target column
or invalid STAR field
name.
Backend rejects via tool response and triggers up to 2
automatic revision loops. UI displays subtle status:
"Validator caught schema conflict — Claude revising
proposal (Attempt 2/2)...". If still invalid after 2 retries,
column is quarantined for manual mapping.
Malformed CSV /
Upload Error
Corrupt file,
unsupported extension,
or empty header row.
POST /api/upload returns HTTP 400 Bad Request
with exact filename and parser error. Red inline alert on
/upload allows removing the bad file without losing
other staged tables.
Locked Export
Attempt
Export triggered while
Tier 3 pending > 0 or
unexplained_dolla
rs > 0.
Export button disabled in UI; direct API call returns HTTP
409 Conflict listing blocking IDs. Clicking the red lock
banner navigates directly to /review-queue?tier=3.
Unauthorized
Approval
specialist or
viewer attempts Tier
3 money approval or
sign-off.
API enforces HTTP 403 Forbidden. UI displays lock
icon and quick button "Switch to Controller Role".

## 7. Modal, Drawer & Overlay Interactions
PII Payload Inspector Drawer (/profile & /mapping): Right-side slide-over (520px) displaying
the exact JSON string sent to Claude alongside a green "0 Bytes Raw PII Verified" badge.
Side-by-Side Diff Resolution Modal / Panel (/review-queue): Split comparison showing Legacy
Source Record (left) vs. Proposed Verified Record (right), highlighted monetary delta, failed Rule ID
badge, mandatory resolution note textarea, and Approve / Reject buttons.
Quarantine Column Action Drawer (/mapping): Right-side slide-over allowing a Specialist to
inspect masked sample patterns for a quarantined column and either assign a STAR target field or
mark as PRESERVE_QUARANTINED.
Controller SHA-256 Sign-Off Modal (/report): Final confirmation dialog displaying Control
Totals summary, Unexplained Dollars: $0.00, controller attestation checkbox ("I certify all
financial exceptions have been reviewed"), and typed controller full name before triggering POST
/api/export/signoff.
Workspace Wipe Confirmation Modal (/report): Post-export destructive confirmation modal
listing the local DuckDB file path to be deleted; on confirm, executes teardown and displays a
green confirmation stamp.
Evaluation Benchmark Modal (Global Sidebar): Overlay displaying live precision, recall, F1, and
mapping accuracy scores computed by evaluator.py against synthetic ground truth.

## 8. Redirect & Route Guard Logic
Condition Redirect Target Behavior & User Feedback
Unauthenticated user visits any
route except /login
/login Preserves intended route in query param ?
next= for post-login return.
Authenticated user visits / or
/login
/upload (/report
for viewer)
Skips login form if valid local session cookie
exists.
User visits Steps 2–7 with no active
migration_id
/upload Displays info toast: "Upload legacy files or
load the synthetic bundle to begin."
User completes Workspace Wipe on
/report
Stays on /report
(Wiped State) →  CTA to
/upload
Clears active migration_id from state;
shows "Start New Migration" button.
User clicks Logout /login Clears session token from AuthContext
and calls POST /api/auth/logout.

## 9. Assumptions
1. Demo Role Switcher Convenience: Because a single presenter demonstrates both Specialist and
Controller perspectives in a 5-minute window, a one-click Switch Role modal in the top bar is
included while still enforcing genuine backend session RBAC checks on every API call.
2. Linear Navigation with Back-Tracking: Users can freely navigate backward to completed steps
(e.g., returning from /validation to /mapping to adjust a column); modifying a mapping
automatically flags downstream validation and dedup steps as stale and prompts a re-run.
3. Single-Page Application Routing: React Router v6 handles client-side navigation, with FastAPI
serving the REST API under /api/*.
