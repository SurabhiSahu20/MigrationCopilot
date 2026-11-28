# Document 00: Errata, Architectural Decisions & Precedence Rules

> **PRECEDENCE RULE:** This document overrides any conflicting specification in Documents 01–06 (`01_PRD` through `06_Implementation_Plan`). Coding agents must read this file first before generating any schema, endpoint, or UI component.

---

## Step 0: Mandatory Coding Agent Instruction

Paste or enforce this rule at the start of every AI coding session (Claude Code / Cursor):

> **Step 0 (Mandatory):** Read `docs/00_ERRATA_AND_DECISIONS.md` **first**, before reading Documents 01–06. Whenever any requirement, table name, rule ID, formula, endpoint, or UI token in Documents 01–06 conflicts with `docs/00_ERRATA_AND_DECISIONS.md`, **`00_ERRATA_AND_DECISIONS.md` takes strict precedence**. Do not begin writing code until you confirm you have internalized all 7 Critical Fixes (Section 1) and the Engineering Refinements (Section 2).

---

## 1. Critical Fixes (Must Implement Before Coding)

### 1.1 Step-Order Fix for `RULE_FK_005` & Legacy ID Namespacing
Because Validation (Step 4) runs before Deduplication (Step 5), `unified_customer_id` does not exist yet at Step 4.
* **ID Namespacing (Generator):** Prefix all legacy customer IDs by source department so cross-table references are unambiguous:
  * Sales (`legacy_customers_sales.csv`): `S-0001`
  * Service (`legacy_customers_service.csv`): `V-0001`
  * Accounting (`legacy_customers_accounting.csv`): `A-0001`
  * `legacy_repair_orders.CUST_REF` references these prefixed legacy IDs.
* **Two-Pass FK Validation:**
  * **Step 4 (`RULE_FK_005_PRE`):** Verify every open RO's `legacy_customer_id` exists in the union of staged legacy customer tables and that `vin` exists in `vehicles`.
  * **Step 5 (`dedup.py`):** After building `customers_unified` and `merge_lineage`, remap `repair_orders.legacy_customer_id` to `repair_orders.unified_customer_id`.
  * **Post-Dedup (`RULE_FK_005_POST`):** Re-verify 100% of `repair_orders.unified_customer_id` values exist in `customers_unified`.

### 1.2 Raw to Canonical Materializer (`backend/app/services/materializer.py`)
* **Owner:** **Owner A** (rebalanced from Owner B so Phase 3 is unblocked).
* **Purpose:** Executes approved `mapping_proposals` to transform `raw_*` tables into canonical DuckDB tables prior to Step 4.
* **Bad Dates Preservation:** Canonical date columns (`ro_open_date`, `ro_close_date`, `journal_date`) use `TRY_CAST(col AS DATE)`. When `TRY_CAST` returns `NULL` on a non-null raw string, preserve the original string in a shadow column (`raw_<col>_str`) and emit a **Tier 2** `RULE_TYPE_006` finding so date normalization can be reviewed and applied without data loss.
* **Name Splitting:** Add `"split_full_name"` to `ColumnMappingProposal.transform_hint` in `models/mapping.py`. When applied to Service's `FULL_NM`, `materializer.py` splits on the last whitespace into `first_name` and `last_name`.
* **GL Header + Line Split:** Add `"gl_journal_lines"` to the `target_table` `Literal` in `models/mapping.py` and `get_star_target_schema`. `materializer.py` derives `gl_journals` (grouped by `journal_entry_id`, storing header date and description) and `gl_journal_lines` (1 row per legacy GL line) from the line-level legacy GL export.

### 1.3 Formal Definition of "Unexplained Dollars" & `touches_money`
* **Formula (computed per protected money field: `ro_total`, `ro_line_total`, `gl_debits`, `gl_credits`, `customer_deposit`, `balance_due`):**

$$\text{unexplained\_dollars} = \text{legacy\_total} - \text{verified\_total} - \text{approved\_adjustments} - \text{explicitly\_excluded\_dollars}$$

* **Pending Items:** Any record with a `PENDING` Tier 3 review item is held out of the verified export tables, so its dollars remain in `unexplained_dollars` until resolved.
* **Reject Action:** Rejecting a record excludes it from the verified STAR package and logs its dollar amount as `EXCLUDED_BY_CONTROLLER` (with mandatory reason) in `reconciliation_ledger`, satisfying the balance equation transparently.
* **Unbalanced GL Journals (`RULE_GL_004`):** Allowed Controller resolutions:
  1. `HOLD_FOR_SOURCE_CORRECTION` — excludes the journal entry and logs its dollars as excluded with a mandatory reason.
  2. `CONTROLLER_CORRECTING_ENTRY` — Controller enters a balancing offset line (account + amount + mandatory reason), which is inserted into `gl_journal_lines` and logged in `review_queue`.
* **Coverage Gaps:** Orphaned RO lines and unparseable monetary strings (`TRY_CAST` failure on any money column) must be explicitly counted in `unexplained_dollars` (or flagged via `UNPARSEABLE_AMOUNT` as a hard Tier 3 blocker) so no dollar can vanish silently.
* **Control Totals Table:** Must track all 6 financial totals: `ro_total`, `ro_line_total`, `gl_debits`, `gl_credits`, `customer_deposit`, and `balance_due`.
* **`touches_money` Definition:** Set `touches_money = True` **only** when a record has:
  1. A proposed mutation to a protected money field (`ro_total`, `line_total`, `debit_amount`, `credit_amount`, `customer_deposit`, `balance_due`), **OR**
  2. A failed financial rule (`RULE_RO_003`, `RULE_GL_004`, `RULE_RO_008`, or unparseable money).
  * *Clean ROs that pass all rules have `touches_money = False` and route directly to **Tier 1**.*

### 1.4 Mapping Completeness & Prompt Injection Defense
* **Completeness Check in `submit_mapping_proposal`:** Reject the tool call and trigger the revision loop unless:
  1. Every `legacy_column` in `mappings` and `quarantined` actually exists in the staged table.
  2. `set(mapped_cols) | set(quarantined_cols) == set(all_table_cols)` and `set(mapped_cols) & set(quarantined_cols) == set()` (every column is mapped or quarantined **exactly once**).
* **Header Sanitization:** Before sending column headers to Claude, strip control characters, truncate to 64 characters, and restrict to `^[A-Za-z0-9_ \-\.#/]+$` (replacing disallowed characters with `_`). Pass headers strictly as JSON data inside tool results—never interpolate raw headers into system prompts.

### 1.5 Cryptographic Signing (HMAC-SHA256 / Ed25519)
A bare SHA-256 hash is not tamper-evident on its own because anyone can edit the files and recompute it.
* **Deterministic Manifest Hash:** Sort all exported STAR CSVs alphabetically by filename. Hash `filename + "\n" + file_bytes` for each CSV, followed by the canonical JSON (`sort_keys=True`) of report sections 1–3, producing `manifest_sha256`.
* **Signature:** Sign `manifest_sha256` using **HMAC-SHA256** (or **Ed25519** via `cryptography`) with `REPORT_SIGNING_KEY` from `.env`. Store both `manifest_sha256` and `signature_hex` in `signoff_records` and print them on the PDF stamp.
* **Verification Script:** Include `backend/scripts/verify_report.py` that recomputes the manifest hash and verifies `signature_hex` against `REPORT_SIGNING_KEY` (or the Ed25519 public key).

### 1.6 Workspace Encryption & Teardown Safety
* **In-Memory DuckDB:** Run DuckDB in **true in-memory mode** (`duckdb.connect(":memory:")`) during active processing so raw customer PII never touches unencrypted disk. Update PRD/TRD wording accordingly: raw data stays in ephemeral RAM; temporary export staging files on disk are encrypted with Fernet.
* **Separate Export Directory:** Write the final signed bundle to `./exports/{migration_id}/` (separate from `./tmp_workspaces/{migration_id}/`) and require explicit download confirmation in the UI before `POST /api/workspace/{id}/wipe` deletes temporary state.

### 1.7 Anthropic Model String
* Default `ANTHROPIC_MODEL` to **`claude-sonnet-5-5`** (always read from environment variable; verify sampling parameters such as `temperature` against current Anthropic SDK documentation).

---

## 2. Engineering Refinements & Clarifications (Should Fix)

### 2.1 Synthetic Dataset, Hard Negatives & Metrics
* **Dataset Math (680 Total Rows):**
  * 150 customer rows across **3 sources** (`legacy_customers_sales.csv`: 60, `legacy_customers_service.csv`: 60, `legacy_customers_accounting.csv`: 30) containing **45 ground-truth duplicate pairs** (leaving ~105 unique customers).
  * 100 vehicles, 120 repair orders, 250 RO lines, 60 GL journal lines.
* **Hard Negatives (Preventing Circular Metrics):** Inject:
  * Valid VINs with check digit `'X'`.
  * `$0.01` RO and GL near-miss discrepancies.
  * Distinct people sharing the same last name and last-4 phone digits (must **not** merge).
* **Recall Target:** With 8 injected bad VINs, state the deterministic fault recall target as **100%** (not $\ge 98\%$).
* **VIN Standard Label:** Cite **ISO 3779 / 49 CFR 565** (North American check-digit specification).

### 2.2 PII Firewall Precision
* Replace naive substring matching with **word-boundary token matching** (`\b<token>\b`, case-insensitive) with `min_length >= 4` for name tokens (preventing `"Mark"` from false-positiving on `"marketing"`).
* Run `assert_no_pii_in_payload()` on **every turn** of the Claude tool-use loop.
* Expose the **full outbound request** (system prompt + tool schemas + messages) in the `/profile` Privacy Wall Inspector.

### 2.3 Deduplication Rules
* **Blocking:** Combine `(last_name_first3, phone_last4)` OR exact `phone_digits` OR exact `email` OR `soundex(last_name)` to catch typos.
* **Survivorship Rules:** Keep the most recent non-null contact fields (`email`, `phone`, `address`). **Sum** `customer_deposit` and `balance_due` across merged records—and if either sum is non-zero, force the merge to **Tier 3** (`RULE_MONEY_007`).
* **Singletons & ID Format:** Standardize on **`CUST-U-XXXXX`** (with hyphen) across all documents and assign unified IDs to non-duplicate singletons as well.

### 2.4 Additional RO Validation Rules
* **`RULE_FK_005_CLOSED`:** Flag closed ROs with orphaned customer/vehicle references as Tier 2/3 warnings.
* **`RULE_RO_008`:** Verify `ro_lines.line_total == labor_amount + parts_amount` (`$0.00` tolerance).
* **`VOID` & 0-Line ROs:** Exclude `status == 'VOID'` ROs from revenue control totals (still log count in `reconciliation_ledger`); flag non-VOID ROs with 0 lines as Tier 3.

### 2.5 Missing Schema, Endpoints, Libraries & Env Vars
* **Tables:** Add `users` (`id`, `username`, `role`, `password_hash`) and `migrations` (`migration_id`, `current_step`, `stale_from_step`, `status`, `created_at`) to persist stepper state and stale-downstream flags.
* **Endpoints & Routers:** Add:
  * `GET /api/migrations/{id}/status` (for the top-bar pill)
  * `PATCH /api/mapping/{id}/quarantine/{col_id}`
  * `POST /api/routing/{id}/run`
  * Explicit FastAPI routers for `profile`, `report`, `workspace`, and `evaluate`.
* **Libraries:** Add `pydantic-settings` and `faker` to `requirements.txt`.
* **Env Vars:** Add `AI_MODE` (`live` | `cached`), `REPORT_SIGNING_KEY`, `DEMO_MODE` (`true` | `false`), `DEMO_CONTROLLER_PASSWORD`, and `DEMO_SPECIALIST_PASSWORD`.

### 2.6 Concurrency, Transparency & Ownership
* **Async Mapping:** Use `AsyncAnthropic` with `asyncio.gather()` to map all 6 tables concurrently.
* **Fallback Transparency:** Whenever `AI_MODE=cached` or fallback triggers, display a prominent **`CACHED / FALLBACK MAPPING`** badge in the UI so it never looks like faked AI.
* **Ownership Rebalance:** Move `materializer.py` (and optionally `report_generator.py`) from Owner B to **Owner A**. Generate TypeScript API types from FastAPI's `/openapi.json` (`openapi-typescript`) at the end of Phase 1 so Owner C is never blocked.

### 2.7 UI/UX & Pitch Consistency
* **Tailwind Config:** Define custom named tokens (`brand-teal`, `status-amber`, `status-red`, `status-green`) instead of overwriting Tailwind's default color scales.
* **Contrast:** Use `#94A3B8` (Slate 400, >7:1 contrast on `#0A1120`) for muted text instead of `#64748B` to meet WCAG AA.
* **Viewer Empty State:** If a `viewer` logs in with no active migration, show an informative empty state instead of redirecting to `/upload`.
* **Keyboard Shortcuts:** Disable `A`, `R`, `J`, `K` handlers whenever `document.activeElement` is an `<input>`, `<textarea>`, or `<select>`.
* **Role Switcher:** Gate the quick Role Switcher behind `DEMO_MODE=true`.
* **Pitch Alignment:**
  * Rephrase Tier 2 on slides from *"validator-approved LLM fixes"* to **"validator-approved deterministic normalizations & fuzzy merges"**.
  * Standardize Asbury baseline framing to **`~$149K/rooftop ($7M / 47 stores)`** (noting `$6M/quarter` as total quarterly rollout run-rate) and re-verify earnings/Tekion citations before presenting.
  * Classify **XLSX upload** as **Nice-to-Have / Cut 3** (CSV-only is Must-Have).