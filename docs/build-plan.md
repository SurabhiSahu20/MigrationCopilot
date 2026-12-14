# Build Plan

Migration Copilot — 48-Hour Build Roadmap
10 Dependency-Ordered Phases, 3-Person Ownership Split, Done Criteria, Cut-Line & Risk Checklist
Execution Strategy: Build vertically in strict dependency order so the core end-to-end loop (Ingest →
Mask →  AI Map →  Validate →  Dedupe →  Controller Approve →  Signed Report + Wipe) is working by
Hour 34, leaving 14 hours for evaluation benchmarking, edge-case hardening, and 5-minute demo
rehearsal.

## 1. Team Ownership Split (3-Person project Squad)
Track & Owner Primary Modules Owned Key Deliverables
Owner A — Backend &
Data Engine
(Surabhi Sahu)
db/, auth.py, ingestion.py,
rule_engine.py, validators/,
router.py,
reconciliation.py,
workspace.py
DuckDB schema init, RBAC session auth,
ISO 3779 VIN & financial validators, 3-tier
router, zero-dollar release gate, workspace
teardown.
Owner B — AI Agent,
Dedup & Eval
(Swara Mandale)
synthetic/, masking.py,
models/mapping.py,
ai_mapper.py, dedup.py,
report_generator.py
Synthetic flaw-injected generator, PII
firewall, Claude tool-use agent + retry loop,
rapidfuzz dedup + lineage, ReportLab
PDF + SHA-256 stamper, eval harness.
Owner C — Controller UI
& Demo
(Veerta Shrivastava)
frontend/src/ (all 8 pages,
Layout, DiffCard,
ControlTotalsTable,
SignOffStamp, API client)
Dark navy fintech UI, 7-step stepper, PII
payload drawer, side-by-side Controller
Review Queue, locked export banner, 5-
minute demo script polish.

## 2. Phased Build Sequence (48-Hour Schedule)
Phase 1: Project Setup, Auth & Synthetic Data Generator (Hours 0–4)
Goal: Establish the monorepo, local DuckDB manager, RBAC session auth, and deterministic flaw-
injected CSV generator so all 3 tracks can build against real data immediately.
[Owner A] Initialize backend/ FastAPI skeleton, config.py, .env.example, docker-
compose.yml, and db/duckdb_manager.py creating all raw and canonical tables from Document
05.
[Owner A] Implement auth.py and auth_router.py with seeded local accounts (admin,
controller, specialist, viewer) and require_role() dependency.
[Owner B] Build synthetic/generator.py generating the 6 messy CSV exports (~500 rows,
seed=42) plus ground_truth_manifest.json with exact injected flaw counts (8 bad VINs, 6
broken ROs, 3 unbalanced GLs, 4 orphaned open ROs, 4 odometer rollbacks, 45 customer
duplicates, 2 unknown columns).

[Owner C] Initialize frontend/ (React + TypeScript + Vite + Tailwind) with the Document 04 dark
navy color palette, Inter/JetBrains Mono fonts, AuthContext.tsx, LoginPage.tsx, and
persistent Layout.tsx (sidebar 7-step stepper + top utility bar).
Done Criteria: Running python -m app.synthetic.generator outputs 6 valid messy CSVs +
ground-truth JSON; FastAPI boots on :8000 and POST /api/auth/login returns signed session
cookies; React boots on :5173 and logs into /upload.
Phase 2: DuckDB Ingestion, Profiling & PII Masking Wall (Hours 4–9)
Goal: Load legacy exports into local raw_* tables and enforce a verified zero-PII privacy firewall
before any AI call.
[Owner A] Implement services/ingestion.py and upload_router.py supporting both
multipart CSV/XLSX upload (POST /api/upload/files) and one-click synthetic loading (POST
/api/upload/synthetic).
[Owner B] Implement services/masking.py computing column profiles (types, null rates, distinct
ratios), scrubbing all PII patterns (names, emails, phones, addresses, VINs, dollar amounts), and
adding the pre-flight assert_no_pii_in_payload() firewall check.
[Owner B] Write tests/test_pii_firewall.py verifying 0 bytes of raw PII appear in serialized
profiles.
[Owner C] Build UploadPage.tsx (dropzone + synthetic bundle button + staged table preview)
and ProfilePage.tsx (column stats + Privacy Wall JSON Inspector Drawer).
Done Criteria: Clicking "Load Synthetic Bundle" ingests all 6 tables into local DuckDB; GET
/api/profile/{migration_id} returns masked profiles; pytest tests/test_pii_firewall.py
passes 100%.
Phase 3: Deterministic Rule Engine & Validators (Hours 9–15)
Goal: Implement 100% row-coverage deterministic validation in Python + DuckDB using exact
Decimal arithmetic.
[Owner A] Implement validators/vin.py (ISO 3779 17-char charset + weighted mod-11 check
digit including 'X') for RULE_VIN_001.
[Owner A] Implement validators/financials.py for RULE_RO_003 (RO line sums vs. header
total, $0.00 tolerance), RULE_GL_004 (GL debits vs. credits, $0.00 tolerance), and
RULE_MONEY_007 (unconditional money guardrail).
[Owner A] Implement validators/integrity.py for RULE_ODO_002 (odometer monotonicity per
VIN), RULE_FK_005 (open RO customer/VIN foreign keys), and RULE_TYPE_006 (required fields +
normalizable dates).
[Owner A] Wire services/rule_engine.py and validation_router.py to write all failures into
validation_findings. Write tests/test_vin_validator.py and
tests/test_rule_engine.py.

Done Criteria: Running POST /api/validation/{migration_id}/run against canonicalized
synthetic tables flags all injected bad VINs, broken ROs, unbalanced GLs, orphaned ROs, and
odometer rollbacks with pytest passing.
Phase 4: Claude Tool-Use Mapping Agent & Pydantic Contracts (Hours 9–17, Parallel)
Goal: Build the metadata-only Claude orchestrator that maps cryptic legacy columns to STAR targets
once per table and quarantines unrecognized columns.
[Owner B] Define db/star_schema.py and Pydantic models in models/mapping.py
(ColumnMappingProposal, QuarantinedColumnProposal, TableMappingResponse).
[Owner B] Implement services/ai_mapper.py with the 4 Claude tool definitions
(get_masked_table_profile, get_star_target_schema, submit_mapping_proposal,
flag_low_confidence_escalation), the 2-retry validator revision loop, and graceful fallback
mode if the API is unavailable.
[Owner B] Implement mapping_router.py (POST /api/mapping/{id}/run, PATCH
/api/mapping/{proposal_id}) and the DuckDB materializer that transforms raw_* tables into
canonical STAR tables once mappings are confirmed.
[Owner C] Build MappingPage.tsx with ConfidenceBadge.tsx, AI reasoning column, Quarantine
tab, and Quarantine Action Drawer.
Done Criteria: Claude maps all 6 synthetic tables in under 15 seconds using masked metadata only;
unrecognized columns (LEGACY_FLAG_X, OLD_BAY_NOTE_99) land in quarantined_columns;
Specialist can confirm or remap in the UI.
Phase 5: Cross-Department Deduplication & Lineage (Hours 17–22)
Goal: Merge duplicate customers across Sales and Service using rapidfuzz while preserving full
old-to-new ID traceability.
[Owner B] Implement services/dedup.py with candidate blocking, weighted similarity scoring
(name 0.40, phone 0.30, email 0.20, address 0.10), Tier 2 (≥ 90) vs. Tier 3 (75–89.9 or non-zero
deposit/balance) classification, and merge_lineage insertion.
[Owner B] Wire dedup_router.py and write tests/test_dedup_f1.py.
[Owner C] Build ValidationPage.tsx (rule summary cards + filterable findings table) and
DedupPage.tsx (duplicate clusters + match score + unified profile preview).
Done Criteria: Running POST /api/dedup/{migration_id}/run achieves F1 ≥ 0.90 on the synthetic
bundle, populates merge_lineage, and automatically routes deposit-bearing merges to Tier 3.
Phase 6: Three-Tier Routing & Review Queue API (Hours 22–26)
Goal: Unify rule findings and dedup proposals into the 3-tier queue with strict RBAC and audit logging.

[Owner A] Implement services/router.py routing every record cleanly to Tier 1 (auto-applied to
reconciliation_ledger), Tier 2 (one-click approve), or Tier 3 (blocked human queue).
[Owner A] Implement review_router.py (GET /api/review/{id}/queue, POST
/api/review/{review_id}/decide) enforcing HTTP 403 Forbidden when a specialist
attempts to approve any touches_money == true or Tier 3 item, and updating
reconciliation_ledger + canonical amounts on Controller approval.
Done Criteria: Clean rows log automatically under Tier 1; Specialist can approve non-financial Tier 2
items but gets HTTP 403 on financial Tier 3 items; Controller approval updates
unexplained_dollars in real time.
Phase 7: Controller Review Interface & Diff Flow (Hours 24–31)
Goal: Complete the high-trust Controller Review Queue with side-by-side comparison and keyboard
shortcuts.
[Owner C] Build ReviewQueuePage.tsx with Tier 1 / Tier 2 / Tier 3 tabs, TierBadge.tsx
(including $ MONEY GATE chip), and DiffCard.tsx showing legacy vs. proposed values, RO line-
item breakdown, and mandatory audit note input.
[Owner C] Implement top-bar live Unexplained Dollars pill, fast Switch Role modal (specialist
↔  controller), and keyboard triage shortcuts (J/K/A/R/Esc).
Done Criteria: Controller can inspect broken ROs, unbalanced GLs, and fuzzy merges side-by-side,
approve/reject with audit notes, and watch the top-bar unexplained dollars drop to $0.00.
Phase 8: Reconciliation Report, SHA-256 Sign-Off & Workspace Wipe (Hours 28–35)
Goal: Build the hero proof artifact, hard release gate, STAR CSV export, and secure local teardown.
[Owner A] Implement services/reconciliation.py (control totals + HTTP 409 Conflict
release gate) and services/workspace.py (Fernet encryption of temp exports + shutil.rmtree
teardown).
[Owner B] Implement services/report_generator.py generating STAR CSVs,
reconciliation_report.json, ReportLab reconciliation_report.pdf (all 4 sections), and
computing the SHA-256 fingerprint stored in signoff_records.
[Owner A] Wire export_router.py and write tests/test_release_gate.py.
[Owner C] Build ReportPage.tsx with ControlTotalsTable.tsx, Red Lock Banner, Controller
Sign-Off Modal, SignOffStamp.tsx, download buttons, and Workspace Wipe Confirmation Modal.
Done Criteria: Export returns 409 when any Tier 3 item is pending; once resolved, Controller signs
off, downloads STAR CSVs + SHA-256 PDF/JSON report, and clicks Wipe to delete
workspace.duckdb from disk.

Phase 9: Evaluation Harness & Automated Test Suite (Hours 35–41)
Goal: Measure and verify prototype accuracy against the synthetic ground truth to prove every PRD
metric.
[Owner B] Implement synthetic/evaluator.py and GET /api/evaluate/{migration_id}
computing Field Mapping Accuracy, Fault Detection Precision & Recall, and Dedup F1 Score
against ground_truth_manifest.json.
[Owner A & B] Run full pytest suite (PII firewall, VIN validator, rule engine, dedup F1, release gate)
and fix any edge cases until targets are met (Mapping ≥ 90%, Precision ≥ 95%, Recall ≥ 98%, Dedup
F1 ≥ 0.90).
[Owner C] Wire the Evaluation Benchmark Modal in the sidebar so judges can inspect live
accuracy metrics on demand.
Done Criteria: All pytest suites pass green; evaluation modal displays verified prototype metrics
meeting or exceeding PRD targets.
Phase 10: Integration, Demo Polish & 5-Minute Rehearsal (Hours 41–48)
Goal: Eliminate UI friction, test offline/fallback resilience, and rehearse the 5-minute walkthrough.
[All] Execute 3 full end-to-end dry runs of the 5-minute demo script (Document 01 §9) on a clean
machine / Docker Compose stack.
[Owner B] Verify cached demo mapping fallback works cleanly if conference Wi-Fi drops during
live judging.
[Owner C] Polish empty states, loading spinners, error banners, and responsive tablet layout;
record a 5-minute backup video capture.
Done Criteria: Zero console errors, full walkthrough completes cleanly in ≤ 4 minutes 45 seconds, and
backup demo video is saved.

## 3. Prioritized Cut-Line (What to Drop First If Time Runs Out)
If the team falls behind schedule after Hour 30, cut features strictly in the order below so the core
principle and hero Reconciliation Report remain 100% intact:
Cut Order Feature to Drop / Simplify Fallback Behavior (Preserves Core Demo)
Cut 1 Reusable Mapping Memory &
ZIP Bundle
Download PDF and JSON reports directly via separate buttons;
skip saving vendor templates.
Cut 2 Keyboard Shortcuts
(J/K/A/R) & Bulk Tier 2
Approve
Approve Tier 2 items individually with one click on /review-
queue.
Cut 3 XLSX Parser Support
(openpyxl)
Accept standard CSV exports only (synthetic bundle is CSV).

Cut Order Feature to Drop / Simplify Fallback Behavior (Preserves Core Demo)
Cut 4 Fernet At-Rest File Encryption Keep isolated temp workspace directory + hard post-export
shutil.rmtree DuckDB wipe.
NEVER CUT Core Loop & Hero Proof Never cut PII masking wall, Claude tool-use mapping +
quarantine, deterministic rules (VIN/RO/GL/FK), Controller
money gate (409/403), or SHA-256 Signed Reconciliation
Report.

## 4. Risk Checklist & Mitigations
Risk Severity Concrete Mitigation Built Into Prototype

## 1. Testing Only on
Synthetic Data
High Synthetic generator deliberately injects messy real-world flaws
(typos, non-ISO dates, bad VIN check digits, broken RO sums,
unbalanced GLs, orphaned ROs, unknown columns) and scores
precision/recall/F1 automatically.

## 2. Unknown Legacy
Schemas
High Claude never guesses below 0.60 confidence; unrecognized
columns route to quarantined_columns and appear in Section
3 of the Reconciliation Report so zero notes are silently dropped.

## 3. Customer Data
Privacy
Critical Allowlist-only masked schema metadata sent to Claude; pre-flight
assert_no_pii_in_payload() firewall + automated unit test;
local temp DuckDB wiped after export.

## 4. Dealer Trust in AI Critical AI has zero database write tools and never edits money;
deterministic code checks 100% of rows; human controllers sign
off every financial exception with a SHA-256 proof artifact.

## 5. Live Demo Wi-Fi / API
Outage
High ai_mapper.py includes a deterministic cached-proposal
fallback mode with an explicit UI indicator so the demo never
crashes if Anthropic API is unreachable at the venue.

## 5. Assumptions
1. 48-Hour Sprint Assumption: The timeline assumes a standard 48-hour project window (~36–
40 active coding hours per person) for a 3-student team. If the project window is 24 or 36
hours, apply Cuts 1–3 from Section 3 immediately at kickoff.

## 2. Flexible Member Assignments: Team members (Surabhi Sahu, Swara Mandale, Veerta
Shrivastava) are mapped to Owners A, B, and C as balanced vertical tracks; roles can be swapped
prior to Phase 1 as long as API contracts in Document 05 remain fixed.
3. AI Coding Agent Usage: Feeding Documents 01–06 together into Claude Code / Cursor allows
parallel scaffolding of Phases 1–4 in the first 6 hours while maintaining 100% naming consistency
across tables, rule IDs, routes, and components.
