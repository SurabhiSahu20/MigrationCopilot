# Migration Copilot progress

## AI Mapping confirmation · 2026-12-14

- Interactive mapping automatically confirms supported non-money proposals above 60% confidence and records each decision in the reconciliation ledger. Proposals at 60% or below and all money mappings stay under manual review. Quarantine and the deterministic Rule Engine keep their existing workflow.

## Upload limits shown in the UI · 2026-12-09

- Unified the Upload page and README with the existing per-file limits of 100,000 data rows, 3,000,000 cells, and 128 columns. Removed the duplicate upload summary. The backend limits are unchanged.
- Brought the existing upload and mapping merge fixes from GitHub main to the Render branch.

## Live AI for synthetic uploads and demo visibility · 2026-12-08

- Render commit `4c196da` showed all four AI feature cards. A manually uploaded synthetic vehicle CSV produced two live Gemini suggestions for manufacturer code and odometer reading. All 84 backend tests, four frontend tests, TypeScript and the production build passed.
- The Upload page explains and links to the four AI-assisted features. Mapping shows a live suggestion count when the provider generates proposals, deduplication identifies live advice, and the Review Queue surfaces investigation and per-finding guidance.
- Users can opt in to live Gemini for their own synthetic CSV/XLSX uploads. An unmarked batch disables Gemini for the migration. The uploaded-file flag is separate from built-in evaluation ground truth. Provider budget checks and the Privacy Wall still run on the outbound wire body.
- Prepared a Vercel frontend configuration that proxies uncached API requests to Render. The backend accepts a single explicitly configured Vercel HTTPS origin for session and CSRF checks. Vercel dashboard access is required to link the project and register the production origin.

## CSV uploads and custom quarantine mappings · 2026-12-08

- The Upload screen shows header and row rules, encoding, separators, size limits, a CSV example, and the required fields for each source table. Validated all eight documented field sets against deterministic mapping. Shared GL header and line fields use the primary projection so `journal_entry_id` maps once.
- Render commit `ad697ae` staged the synthetic customers CSV with 60 rows through the browser upload button and saved `LEGACY_FLAG_X` as `migration_flag`. All 82 backend tests, four frontend tests, TypeScript and the production build passed. The signed release regression verified original custom values and the archive signature.
- Render now uses the authenticated, bounded file ingestion route. CSV supports UTF-8 and Windows-1252 along with comma, semicolon, pipe, and tab separators. Additional batches from the upload screen stay in the same migration, and the staged list shows every accepted table.
- Uploaded data uses deterministic mapping on the hosted Gemini setup. Live Gemini remains limited to the built-in synthetic bundle.
- A reviewer can resolve a quarantined source field to a custom name. Custom mappings survive rerunning the mapper. Original values and source row numbers are included in the signed reconciliation JSON. Canonical STAR CSVs and financial release checks remain in place.

## Hybrid mapping and exception review · 2026-12-08

- The interactive mapper reserves unambiguous abbreviation matches and sends only unresolved masked columns through the guarded provider flow. AI and fallback suggestions appear first for review, money fields require individual confirmation, and transform previews use the local materializer on up to 25 nonblank values.
- The Exception investigator groups recurring rules, shows shared import fields and repeated variances, and can ask the provider to rank supported checks. Controller previews roll back the existing decision flow and show projected financial findings, control totals, and pending Tier 3 counts.
- Deduplication displays matching and conflicting evidence for ambiguous pairs. The suffix guard keeps conflicting identities separate. Provider advice is optional and advisory.
- All 81 backend tests and 4 frontend tests passed, along with TypeScript and the Vite build. Verification covers synthetic workspaces, provider test doubles, approval gating, rollback, and suffix conflicts. Live provider quality and reviewer time savings remain unmeasured.

## Render Free demo · 2026-12-08

- Live Gemini 3.5 Flash-Lite is enabled on Render using the Free-tier project and synthetic-only guard. Commit `e8a8717` completed the authenticated seed-42 mapping run with HTTP 200, 16 outbound requests shown in the Privacy Wall Inspector, and five visible AI suggestions. Four tables used fallback after Gemini HTTP 503, so the run is labeled mixed. All 81 backend tests, four frontend tests, TypeScript and the production build passed.
- The first live Gemini mapping request on Render ended during an instance restart. Reusing the in-memory vocabulary for each table reduced local synthetic hybrid setup from 6.634 s to 0.193 s, measured without provider calls. The frontend now preserves the HTTP error when an upstream response comes from a proxy.
- Render deployed commit `4c6bd9d` with hybrid mapping, exception investigation, and duplicate advice. The public health and login routes returned HTTP 200. The new mapping preview route returned HTTP 401 without a session. The synthetic demo defaults to cached AI.
- Deployed commit `0605bfe` from `codex/render-demo` at https://migration-copilot-demo.onrender.com. Render completed the Docker build and reported a live service with `/health` returning HTTP 200. The deployed sign-in page rendered in the browser.
- The deployment uses the built-in synthetic bundle and cached AI. It blocks file uploads and uses a dedicated `demo-controller` account with a password generated by Render. The local production smoke test passed controller sign-in, secure cookie issuance, and the file-upload guard.
- Render Free can spin down after inactivity. Workspaces and temporary downloads are ephemeral. Download the signed package during the demo session.

## Demo verification · 2026-12-06

- Tier 3 cards now show approval only when a supported action exists. Missing-link cards explain source correction and exclusion. Approvable cards name the action and focus the decision note when it is missing. Verified both paths in the running Controller view without applying a decision to the demo.
- Tier 2 cards in demo mode now offer a direct Controller sign-in from the Specialist role. A Controller who clicks Reject & Exclude with no reason sees the note requirement and focus moves to the field. Verified the sign-in dialog in the running browser, confirmed that the configured Controller credentials work and that the active API leaves the item pending when rejecting an empty note. All 48 backend tests, TypeScript, and the Vite build passed.
- The review queue explains why rejecting an item requires a Controller or Admin and a decision note. It shows the underlying validator evidence when explaining a finding, distinguishes historical link warnings from date normalization, and offers rule-specific Tier 2 guidance. The running loopback demo can switch roles without restarting its older backend. Verified the UI in the staged migration, exercised rejection and ledger audit on a test fixture, and passed all 48 backend tests, TypeScript, and the Vite build.
- Reviewed all 55 seed-73 column outcomes in the uploaded demo. Corrected the GL debit, credit and memo destinations and the sales and service customer IDs through the mapping API. The quarantine drawer lacks those targets. Preserved the two legacy-only columns in quarantine. The Rule Engine displayed 214 clean records, 15 Tier 2 warnings, 29 Tier 3 findings, and $4,743.76 in flagged variance. These are validation-stage figures from the manually reviewed synthetic mapping.
- Built and ran both containers from a clean `bdd04ff` Git snapshot with the gateway fix applied. Docker Compose 5.7.0 on Colima passed loopback sign-in and CSRF, seven-table ingest, cached mapping, validation, deduplication, routing, evaluation, and viewer restrictions. Compose uses an explicit bridge gateway for demo traffic and the API still requires a loopback hostname. All 47 backend tests, TypeScript, and the Vite build passed.
- Live Gemini used the configured `gemini-3.5-flash-lite` model with synthetic metadata. A burst matrix across the original headers and dialects A–C returned HTTP 429 for all 84 tables. With five seconds between requests, S3 accepted 6/7 tables on the original headers, 4/7 on A, 5/7 on B, and 3/7 on C. The remaining tables fell back after HTTP 503 or rejected proposals. The benchmark withholds full-live accuracy when any table falls back.
- Bounded retries for HTTP 429 and 503 yielded 6/7 accepted tables on each of A, B, and C with S2. Each run still had one rejected table at the revision limit. A separate live S3 original-header run scored 43/55 column outcomes (78.18%) and 7/11 money fields (63.64%) with fallback excluded and missing outcomes counted in the denominator. It accepted 6/7 tables. The CLI now reports that score separately from all-live accuracy and suppresses downstream recall on mixed runs.
- The scored S1 runs accepted 5/7 tables for each dialect. With fallback excluded, A and B each scored 39/55 columns and 6/11 money fields. C scored 41/58 columns and 5/11 money fields. On the same seed, S0 scored 44/55, 53/55, 44/55 and 6/58 columns on original, A, B and C, respectively. These one-run results describe the named variants and seed. Full-live accuracy and repeatability remain unverified.

## Pre-deployment hardening · 2026-12-06

- Production uses named provisioned accounts, a private account file, an exact HTTPS frontend origin, and Secure, HttpOnly, SameSite=Strict cookies. Opaque sessions expire and can be revoked. Login is rate limited, and write requests and downloads require CSRF protection. Demo passwords are unique to a local instance.
- Viewer reports expose aggregates only. Viewer requests cannot access dedup details, audit notes, or packages. Read routes never create workspaces. Uploads are bounded and classified by headers or explicit assignment, with atomic collision rejection. Tests exercise the actual US generator's A/B headers, including CUSTMAST and SVCROLN.
- Exports neutralize spreadsheet formulas in text fields and preserve exact money strings. Ed25519 signatures verify with a trusted public key. New releases remain encrypted on the server until an authorized download. The download is a readable ZIP. Legacy plaintext releases are outside the new serving path.
- Provider requests have per-migration call and reserved-token caps plus a configurable estimated dollar cap. Gemini is synthetic-only by default. Review guidance is cached per pending item. Numeric grounding measures generated figures and leaves the result unavailable when none were attempted. The short-name firewall was tested with Lee and Ng.
- The abbreviation-aware S0 baseline produced 80.00%, 96.36%, 80.00%, and 10.34% exact mapping accuracy on original, A, B, and C headers across seeds 42–44. Money correctness was 100%, 100%, 100%, and 9.09%. Validator recall was 70.73%, 90.24%, 56.10%, and 0% respectively. It quarantined the instruction-like header in C. These are synthetic benchmark results.
- Gemini Dialect A S1 and S2 each accepted five of seven tables and fell back on two. S3 received HTTP 429 for all tables. No complete live accuracy scores were produced, and B/C live runs were deferred. Weighted duplicate F1 was 70.69% on 720 graded pairs and 98.16% on 10,000 Febrl pairs, with false-merge rates of 1.11% and 1.64%. The logistic scorer is retired. Earlier seed-42 claims are retained below as historical fixture results.
- Verification passed for the backend suite, TypeScript, the Vite build, dependency consistency, and shell syntax. The deck source and human-rater measurements are still needed. This work did not deploy or restart the existing local instance.
- Validation requires confirmed column mappings and hides tier counts until a scan completes. The regression test checks both API guards. All 45 backend tests, TypeScript, and the Vite build passed. The running frontend showed the confirmation prompt for the staged seed-73 migration.

## AI improvement and evaluation · 2026-12-06

- Implemented guarded Anthropic and Gemini transport, private synthetic response replay, per-call mapping telemetry, independent fuzzy baseline, and S1/S2/S3 mapping variants. Added four labelled mapping datasets, including an adversarial dialect with a blind fault. Safe transforms cover compact US dates, explicit integer cents, and comma-separated names.
- Added evidence-only duplicate advice, suffix protection, and a Febrl adapter. The pre-deployment section contains the weighted results and current evaluator scope.
- Fuzzy mapping accuracy across seeds 42–44 was 36.4% on original headers, 72.7% on A, 7.3% on B, and 6.9% on C. End-to-end validator recall was 0%, 9.8%, 0%, and 0% respectively. Fuzzy mapping did not consistently quarantine the adversarial header on C. The legacy fixture lookup is excluded from AI efficacy scores.
- Gemini was configured locally with its own credential and model. An initial seed-42 smoke run accepted two live table proposals. The subsequent run hit Google HTTP 429 for all tables and used fallback. Complete live accuracy, paid cost, five-run stability, and a complete replay corpus remain unverified.
- Offline ingest-through-routing trials took 0.74 s at 1,000 rows, 5.27 s at 10,000 rows and 50.59 s at 100,000 rows, with peak RSS of 156, 178 and 507 MiB respectively. These runs made no paid calls. Reviewer guidance recomputes amounts locally, tracks grounding and override metrics, and leaves money changes to the existing approval flow. The human study needs participants and raters.

## Phase 11 · 2026-12-04

1. **Approved mapping materialization.** Validation, dedup and reconciliation use a shared source projection of confirmed proposals and manual quarantine mappings. The renamed/reordered fixture produced identical findings, lineage and control totals, including a currency transform and manual money mapping. Unapproved money fields block release. Backend: 22 passed. TypeScript and Vite build passed.

2. **Exact money.** Validation, routing, review, reconciliation, and UI use Decimal or decimal strings at the API boundary. Invalid values remain unknown and block release. The seed-42 penny tests check RO and GL findings, numeric-input rejection, and the exact GL ledger adjustment through signed release. Backend: 22 passed. TypeScript and Vite build passed.

3. **AI mapping and evaluation.** Cached seed-42 API scores were mapping accuracy 100% (55 outcomes), precision 100%, recall 100% (41 labelled faults), and dedup F1 100% (45 labelled pairs). Live evaluation was unverified because no Anthropic API key was configured. Mocked provider requests matched the inspector payload across all three turns, including the system prompt, tool schemas and tool results. Outbound headers use sanitized aliases and duplicate-source and unsupported-target proposals are rejected. Backend: 22 passed. TypeScript and Vite build passed.

4. **Pipeline and API gaps.** Post-dedup validation checks every RO and records `RULE_FK_005_POST`. A known missing customer link needs one decision across the two checks. Negative source deposits and balances produce blocking findings. Mapping changes make validation, dedup, and routing stale in sequence. Prior reviews and ledger effects remain in the audit trail marked as superseded. Demo login uses the seeded in-memory `users` table with salted password hashes, and viewers without a migration see an empty state. Regenerated `backend/openapi.json` and `frontend/src/api/schema.d.ts`, switched the UI client to those schemas, and removed the unused lineage client method. Backend: 24 passed. TypeScript and Vite build passed.

5. **Security hygiene.** Login and sign-off require private environment keys. Missing or retired key defaults return HTTP 503. Demo authentication and existing demo sessions are disabled unless explicitly enabled, and the frontend no longer ships or fills in demo passwords. Compose requires both keys. The fixture manifest now uses relative filenames. Backend: 29 passed. TypeScript and Vite build passed.

   **Git history scan.** Gitleaks 8.30.1 scanned 16 reachable commits and reported zero matches. A supplemental configuration and credential-pattern scan of 285 tracked blobs located retired signing/session defaults in historical versions of `.env.example`, `backend/app/config.py`, and `docker-compose.yml`, first present in `0646aa2`. Historical demo passwords are public fixtures. The scans found no provider tokens, private key blocks, or tracked private environment files. History was preserved.

6. **Packaging and rehearsal.** `sh scripts/local-demo.sh` installed dependencies, generated independent private keys, and started the stack from a clean Git archive. Docker Compose was unverified because Docker was unavailable. The backend kept HTTP 409 for a blocked migration even when the report key was invalid. The downloaded browser ZIP matched the server archive byte for byte, and `backend/scripts/verify_report.py` returned `Verified: STAR CSVs, reconciliation report, PDF, and sign-off.` The browser showed the workspace wipe, cached benchmark, and viewer empty state. The clean install reported four npm advisories, including two high severity. npm proposed major upgrades for Vite and React Router. The rehearsal ran on loopback. Backend: 29 passed. TypeScript and Vite build passed. Regenerating the API schema and frontend declarations produced byte-identical files.

   **Timed seed-42 rehearsal.** Cached mode, fresh migration, one controller decision per exception. Elapsed time includes the browser handoffs and deliberately paced review. The full run took approximately **4:49**. This does not establish the live walkthrough time.

   | PRD stage | Time budget | Observed |
   | --- | ---: | --- |
   | Setup and ingestion | 45 s | 6 s for login and seven staged tables |
   | Privacy and mapping | 45 s | 11 s for the masked preview, cached mapping, and approval |
   | Validation and dedup | 60 s | 9 s for validation and the match review |
   | Controller money gate | 75 s | **194 s**. Export started locked at `$84,950.21` and 33 Tier 3 items. At 81 s, 32 items remained. All dispositions were recorded before the report reached `$0.00` and zero blockers. |
   | Sign, download, and wipe | 60 s | **61 s** wall time. Browser calls for signing, download, and wipe took about 48 s combined. |
   | Evaluation proof | 15 s | 8 s to show all four cached scores after wipe |

### Claims vs Reality

| Deck or PRD claim | Status | Evidence |
| --- | --- | --- |
| AI schema mapping | VERIFIED-WITH-LIMITS | Cached seed-42 mapping got 55/55 outcomes. The confirmed-mapping regression covers renamed and reordered columns and manual quarantine mapping. A mocked Anthropic tool loop checks the live path. The real provider run requires an API key. |
| PII wall | VERIFIED-WITH-LIMITS | Mocked full system, tools, messages, and tool-result requests match the inspector capture. A contaminated follow-up is blocked before transmission. Actual provider traffic remains unverified. |
| Exact decimals | VERIFIED | DuckDB and Python carry exact cents, and API and UI money values use decimal strings. The penny regression checks RO and GL findings, signed export, and a `-0.01` adjustment. Invalid and negative balances block release. |
| Zero unexplained dollars at release | VERIFIED | Sign-off rejected blocked migrations with HTTP 409. The browser moved from `$84,950.21` and 33 pending Tier 3 items to `$0.00` and zero after review. |
| Tamper-evident signing | VERIFIED | The downloaded bundle passed the standalone HMAC verifier. Backend tests rejected changed CSV, report JSON, and PDF bytes. |
| Encrypted and temporary workspace | VERIFIED-WITH-LIMITS | Upload and DuckDB processing use RAM. Fernet protects intermediate export staging. Confirmed download allows the workspace to be wiped while the signed, readable ZIP stays separate. OS swap and disk-level erasure were outside the verification. |
| Benchmark metrics | VERIFIED-WITH-LIMITS | Cached seed-42 mapping accuracy, fault precision, fault recall, and dedup F1 were each 100% on the labelled synthetic bundle. The modal labelled cached mode after wipe. Live scores and performance on other bundles remain unverified. |

## Phase 10 · 2026-11-29

**Completed** — Demo polish, offline fallback verification, and backup walkthrough.

- The privacy inspector distinguishes the local masked preview from captured live request bodies. Live mapping sends sanitized header aliases in structured tool results, checks every full request before sending, and translates accepted aliases back to staged columns. Mocked provider tests cover the round trip, a contaminated follow-up, and a connection failure.
- The frontend ships Inter and JetBrains Mono locally. The tablet report and evaluation modal were checked at 820 pixels with no page or top-bar overflow. The frontend Dockerfile and localhost-only Compose bindings are in place.
- Signed synthetic benchmark results remain available after wipe. The report continues to download and verify independently of the processing workspace.
- Three automated browser rehearsals on fresh localhost migrations completed in 17.4 s (cached), 19.5 s (no-key fallback), and 17.8 s (cached). Each completed ingest, review, sign-off, download, wipe, and evaluation with no JavaScript runtime errors. The rehearsal archives passed the signature verifier. These timings measure browser automation.
- The [five-minute backup](demo/migration-copilot-backup.mp4) uses captured demo screens, narration, and English captions. The [demo guide](demo/README.md) describes the manual walkthrough. All 20 backend tests passed, as did TypeScript and the Vite production build.

**Verification limits** — Docker was unavailable on the rehearsal machine. Live Anthropic traffic was verified only with mocked provider responses. The mapper still has the existing custom-file materialization limitations documented below. A private `REPORT_SIGNING_KEY` is required for real sign-off.


## Phase 9 · 2026-11-28

**Completed** — Synthetic evaluation harness, tests, and sidebar metrics.

| Metric | Target | Seed-42 cached run |
| --- | --- | --- |
| Field mapping accuracy | ≥90% | 100% (55/55 outcomes, including two quarantines) |
| Fault precision | ≥95% | 100% (41 true positives, zero false positives) |
| Fault recall | 100% | 100% (41 of 41 labeled faults) |
| Pairwise dedup F1 | ≥0.90 | 1.000 (45 true positives, zero false positives or false negatives) |

- `GET /api/evaluate/{migration_id}` scores original mapping proposals, deterministic findings, and proposed lineage against the labels bound to the synthetic run. It checks the target table and column, the name-split hint, and quarantine. Multiple findings under the same rule and record count once. The five valid check-digit-X VINs and the one distinct-customer pair passed their controls.
- Fixed the cached GL journal date destination and kept cached/fallback provenance on reload. The browser verified the sidebar's empty state, scores, cached label, control counts, and Escape dismissal.
- Full-request firewall checks run before each Anthropic call, and schema requests share a bounded tool loop. A mocked call verified that a contaminated follow-up is blocked. The backend suite passed (19), along with TypeScript and the Vite production build.

**Open issues** — These are benchmark results for the bundled synthetic data in cached mode. Live Anthropic mapping and the full outbound-request UI inspector remain unverified or incomplete. The existing custom-file materialization limitations still apply. Demo rehearsal and backup recording are Phase 10.

### Next three tasks

1. Rehearse the five-minute flow from a clean start with the signed download, verification, and wipe.
2. Check cached fallback and resolve demo-blocking usability issues.
3. Record rehearsal timing and prepare the backup walkthrough.


## Phase 8 · 2026-11-28

**Completed** — Reconciliation, signed STAR release, and workspace wipe.

- The report and top bar now use six independent Decimal control totals. The gate counts held money and source exclusions, uses ledger-backed field adjustments, blocks unparseable amounts, and checks absolute per-record residuals before netting. Pending Tier 3 records remain outside the verified export.
- Controller/admin sign-off publishes a STAR ZIP with six CSVs, a four-section PDF, and signed JSON. The manifest uses HMAC-SHA256 and the PDF has a separately authenticated digest. The verifier rejects a changed CSV, report JSON, PDF, or signing key.
- Temporary uploads and DuckDB stay in RAM. Fernet protects export staging. Confirmed wipe removes temporary work only after the bundle is downloaded, and the signed archive remains independently downloadable.
- Browser walkthrough verified the locked report, $0.00 after resolving 33 Tier 3 records, required controller attestation, sign-off, ZIP download, and the wipe confirmation. The API integration suite verified actual wipe, untouched downloads after wipe, separate 409 gates for unexplained dollars and pending Tier 3, and 403 for a specialist. All 16 backend tests, TypeScript, and the Vite build passed. The generated seven-page PDF was rendered and inspected.

**Open issues** — A private `REPORT_SIGNING_KEY` is required in the local environment. Reconciliation uses the source columns supported by the current materializer and blocks release for unsupported confirmed money mappings. Upstream edits after routing require a fresh migration to review. General mapping/materialization gaps and live Anthropic verification are still open.

### Next three tasks

1. Compute mapping accuracy, deterministic fault precision/recall, and dedup F1 against the ground-truth manifest.
2. Expose evaluation results through the API and the sidebar evaluation modal.
3. Verify the full suite against target metrics and document remaining fixture coverage.


## Phase 7 · 2026-11-28

**Completed** — Controller Review Interface and Diff Flow.

- Review uses the active migration. Tier 1 shows auto-applied ledger rows, Tiers 2 and 3 show pending items, and history shows decisions and notes.
- The global status pill and sidebar refresh from migration status. The review provides RO and GL line breakdowns, merge-source details, the money-gate badge, and keyboard triage. The native role dialog is gated by `DEMO_MODE`.
- Tier 3 and money decisions require a note. Controllers can enter an exact GL balancing amount and account or hold for source correction. The review API enforces roles and logs decisions transactionally. Routing retries retain decisions and Tier 1 ledger entries.
- Fixed the mapping, validation, and dedup loading paths. The dedup screen now loads canonical cluster details after a run.
- Verification on the synthetic bundle included browser inspection and decisions on a broken RO, unbalanced GL journal and fuzzy merge. The live pill changed from $7,655.77 to $6,975.27 after the RO and GL actions. The specialist money controls were disabled and the API returned 403. The controller API sweep cleared 33 Tier 3 items and brought the pending-dollar indicator to $0.00. Backend tests passed (13), as did TypeScript and the Vite build.

**Open at the end of Phase 7** — The status pill summed pending Tier 3 money deltas. The six-field reconciliation equation, export/sign-off gate, signing, and wipe are Phase 8 work. Full stale-downstream propagation and replay after upstream edits, non-review API contract gaps, and the remaining privacy/materialization gaps below are open. Live Anthropic was outside this phase's verification.

### Next three tasks

1. Compute exact per-field control totals, including approved adjustments, explicit exclusions, orphan rows, and unparseable amounts. Use the totals and pending Tier 3 count for the hard release gate.
2. Build the signed STAR package, PDF/JSON report, verification script, and report UI.
3. Verify sign-off roles, the 409/403 release gate, signature verification, download, and workspace wipe before closing Phase 8.

## Recovery Report · 2026-11-28

**Phase at recovery** — Phase 7, Controller Review Interface. Review code was committed in `fde1c59` under the title `chore: initial project setup (WIP)`. The audit began on clean `main`, tracking `origin/main`, with no diff and seven commits in the local history. The supplied errata and six specifications are now in [docs](docs/). No application changes were made during recovery.

### Works

| Phase | Verified result |
| --- | --- |
| 1 · Setup, auth, generator | FastAPI on port 8000. Login and authenticated identity returned 200 for controller, specialist, admin and viewer. Seed 42 reproduced all seven CSVs (680 rows) and the manifest's flaw metadata. The fixtures include five VINs with check digit X, $0.01 RO and GL discrepancies, and one same-surname/phone-suffix negative pair. |
| 2 · Ingestion and masking | Multipart CSV upload, synthetic upload and masked profile returned 200. PII firewall tests passed. Full outbound request inspection remains open. |
| 3 · Validation | Run and findings returned 200, with 43 findings. Tests verified 8 bad VINs, 4 odometer rollbacks and 6 broken RO totals, plus minimum coverage for GL imbalances, orphaned ROs and non-ISO dates. Full manifest-based precision and recall remain open. |
| 4 · Mapping | Cached run, fetch and confirm returned 200, yielding 53 mappings and 2 quarantined columns. Running in live mode with an empty key exercised the keyless fallback via ASGI. A real Anthropic request remains unverified because the local key is empty and the outbound privacy checks below are incomplete. |
| 5 · Deduplication | Run, clusters and lineage returned 200. The fixture has 105 unified customers and 45 duplicate clusters. Pairwise precision, recall and F1 were all 1.0000 (45 TP, 0 FP, 0 FN). The negative pair stayed separate, and five money clusters went to Tier 3. |
| 6 · Routing and decisions | Routing returned 101 Tier 1 RO ledger writes, 55 Tier 2 and 33 Tier 3 items. Specialist Tier 3 approval returned 403, blank controller note returned 422, and controller RO approval, controller GL hold and specialist non-financial fuzzy merge approval returned 200. The status endpoint's pending-delta indicator went from $7,655.77 to $7,315.77 after the RO approval. |

Backend dependency install and `npm ci` succeeded. Backend `pytest -q` yielded **13 passed, 12 warnings** (pytest-asyncio fixture-loop configuration and HTTPX per-request cookies). In the two frontend checks, **`npx tsc --noEmit` and `npm run build` both failed** with `src/components/DiffCard.tsx(11,3): error TS6133: 'AlertTriangle' is declared but its value is never read.` The build stopped before Vite. Phase 7 findings are from source inspection and API smoke tests.

`.env` is ignored and untracked. A redacted scan for `sk-ant` and `API_KEY=` in tracked files and local Git history found environment references and empty/example values, with no real Anthropic key identified. Source and Compose contain demo passwords and literal default signing/session values. The checked-in manifest also contains machine-specific fixture paths.

### Phase 7 checklist

| Item | Status | Evidence |
| --- | --- | --- |
| Tier tabs | PARTIAL | [ReviewQueuePage.tsx](frontend/src/pages/ReviewQueuePage.tsx) has Tier 3, Tier 2 and Resolved. It requests hard-coded `MIG-2026-DEMO` while [UploadPage.tsx](frontend/src/pages/UploadPage.tsx) stores the generated migration ID. [router.py](backend/app/services/router.py) records Tier 1 in the ledger, with no Tier 1 items in the queue response. |
| Tier badges and money gate | PARTIAL | [TierBadge.tsx](frontend/src/components/TierBadge.tsx) provides tier styling and the icon/text money chip. [DiffCard.tsx](frontend/src/components/DiffCard.tsx) renders its own headings and lock UI instead of using the shared badge. |
| Legacy/proposed diff, lines, notes, locks | PARTIAL | [DiffCard.tsx](frontend/src/components/DiffCard.tsx) has RO and GL breakdowns, a note field and locked Tier 3 controls. The unused import blocks the build. Notes are required on Tier 2 as well, viewers can act on non-financial items, and the GL choice is missing account and amount inputs. |
| Live top-bar dollars and `aria-live` | PARTIAL | [Layout.tsx](frontend/src/components/Layout.tsx) shows a default $0.00. [App.tsx](frontend/src/App.tsx) supplies no active status, the pill has no live region, and the review page updates its own counter. |
| Switch Role modal | PARTIAL | [Layout.tsx](frontend/src/components/Layout.tsx) and [AuthContext.tsx](frontend/src/context/AuthContext.tsx) implement the modal and demo login. The modal lacks `DEMO_MODE` gating, focus trapping and Escape handling. |
| J / K / A / R / Esc | PARTIAL | [ReviewQueuePage.tsx](frontend/src/pages/ReviewQueuePage.tsx) handles the keys and guards input, textarea and select. A clicks the disabled Approve button instead of focusing a required note. Esc only closes shortcut help and is bypassed while typing. |
| Login and pipeline screens | DONE for presence, PARTIAL for integration | [Login](frontend/src/pages/LoginPage.tsx), [Upload](frontend/src/pages/UploadPage.tsx), [Profile](frontend/src/pages/ProfilePage.tsx), [Mapping](frontend/src/pages/MappingPage.tsx), [Validation](frontend/src/pages/ValidationPage.tsx), [Dedup](frontend/src/pages/DedupPage.tsx) and [Layout](frontend/src/components/Layout.tsx) exist. The stepper is route-driven and lacks prerequisite and stale-state handling. Mapping returns early before its effect when loading, changing hook order. Viewer login reaches a report placeholder with no empty-state flow. |
| API wiring | PARTIAL | [client.ts](frontend/src/api/client.ts) has a matching route for each request. Status and lineage clients have no screen consumer, and the health route's demo flag has no frontend caller. Mapping updates and review decisions agree between client and server but differ from Backend Schema §6 (`PATCH /api/mapping/{proposal_id}`, `POST /api/review/{review_id}/decide` with `note` and string money). Report preview, sign-off, download, wipe and evaluation routes are missing. |

### Open spec gaps and interruption leftovers

| Area | Status |
| --- | --- |
| FK checks and dedup | Namespaced IDs, pre-dedup checks, closed-RO warnings and lineage remapping exist. Post-dedup only counts unresolved **open** ROs (four in the smoke test) and does not emit `RULE_FK_005_POST` findings across all ROs. Negative money balances are missed by positive-only checks. |
| Materialization and quarantine | Date shadows, a full-name split in dedup, a `split_full_name` hint and GL line targets exist. [materializer.py](backend/app/services/materializer.py) uses fixed synthetic headers instead of applying approved proposals or transform hints. `RULE_TYPE_006` handles RO open dates only. The quarantine PATCH stores a resolution but does not materialize a manual mapping. |
| Mapping and privacy | Boundary/minimum-length tests pass, the model is environment-configurable with the requested default, and mapping already uses async fan-out. Proposal validation checks staged existence and set coverage, but permits repeated sources within a list. The dedicated header sanitizer is unused. Live mapping sends profile JSON in a user message rather than structured tool results, exposes two of the four specified tools, and checks message content each turn rather than the complete request. The inspector shows profile metadata only. The fallback badge appears after a run but its provenance is lost on reload. |
| Money controls and review durability | DuckDB uses decimals, while validators, routing and decision paths still serialize or accept floats. The current counter sums pending deltas. The six-field control-total equation, held/excluded record accounting, orphan-line coverage and unparseable-amount blocking are missing. Failed casts can become zero. The GL correcting path uses a fixed account and credit side and lacks a corresponding ledger entry. Reject logs a delta rather than the excluded source amount. Routing rebuilds the queue and can discard decisions. The review write path needs role, transition and transaction checks. |
| State and release | `migrations`, status, profile, quarantine PATCH, routing run, `pydantic-settings`, Faker and the requested environment declarations exist. `users`, stale propagation, viewer empty state and demo switch gating remain open. DuckDB is already in memory. Report, signed manifest and verifier, release gate, encrypted staging, independent deliverables and confirmed workspace wipe remain unimplemented. |
| Interruption leftovers | No truncated modules or TODO/FIXME markers in the application source. The report page is a placeholder. Duplicate UI counters and tier presentation, the unused import and sanitizer, and the unused status/lineage client methods remain. The checked-in OpenAPI snapshot predates review routing, and frontend API types are maintained manually. |

### TRD §7 folder comparison

- Missing frontend `Dockerfile`, which also prevents the documented Compose build.
- Missing backend models `validation.py`, `review.py` and `report.py`; review's request model currently lives in its router.
- Missing services `reconciliation.py`, `report_generator.py` and `workspace.py`, report/export/workspace/evaluate routers, `synthetic/evaluator.py`, `tests/test_release_gate.py` and the errata's `scripts/verify_report.py`.
- Missing `ControlTotalsTable.tsx`, `SignOffStamp.tsx` and a dedicated `ReportPage.tsx`. The route points to [Placeholders.tsx](frontend/src/pages/Placeholders.tsx).
- Implemented additions include the errata's materializer, migrations and profile routers, plus auth models, API types, privacy and quarantine drawers, and synthetic fixtures.

### Recovery fix order

1. Restore the frontend build and connect the review page, layout and sidebar to the active migration ID and status.
2. Complete Tier 1 visibility, the diff and note flows, role gating, the live pill and keyboard interactions. Close review correctness gaps required for the Phase 7 demo.
3. Verify the controller RO/GL/merge walkthrough and specialist 403, rerun tests and build, then commit Phase 7 and update progress. Schedule reconciliation/sign-off/wipe, evaluation, and rehearsal as Phases 8–10.
