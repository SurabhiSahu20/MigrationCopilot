# Migration Copilot progress

## Quarantine suggestions, drafted review notes, and queue grouping · 2026-12-15

- Quarantine resolution can request a read-only custom column name, type, and money check (`POST /api/mapping/{id}/quarantine/{qid}/suggest`) with per-column caching and deterministic snake_case fallback.
- Review Queue cards can draft a grounded audit note (`POST /api/review/{id}/{rid}/draft-note`) after the reviewer selects Approve or Reject, keeping the textarea editable and leaving all submit and validation gates unchanged.
- Review Queue adds client-side error-type filtering, sorting, and collapsible root-cause grouping backed by the Exception Investigator when available.

## Review Queue tab order

- Review Queue tabs display Tier 1, Tier 2, Tier 3, then Resolved History.

## Live mapping cache coalescing

- Concurrent identical live requests share validated results within each backend process. Failed, invalid and cancelled attempts release waiting callers to retry.
- An unwritable cache logs once and switches the process to ordinary live requests. The free Render blueprint explicitly leaves the cache disabled.

## Persistent live schema mapping cache · 2026-12-14

- Live mapping can reuse validated tool responses from an opt-in SQLite cache. The default scope is one signed-in account. Cache hits record telemetry and consume no provider budget. Money mappings still need manual confirmation.
- Cache entries contain schema decisions without row samples or provider explanations. Read and write failures continue through the normal live path. The operator CLI supports invalidation by account, prompt version or all entries.
- Both provider transports were exercised with mocks.

## AI Mapping confirmation · 2026-12-14

- Interactive mapping automatically confirms supported non-money proposals above 60% confidence and records each decision in the reconciliation ledger. Proposals at 60% or below and all money mappings stay under manual review. Quarantine and the deterministic Rule Engine keep their existing workflow.

## Workspace quota recovery · 2026-12-09

- When upload hits the workspace limit, Ingest Files can list and reopen the signed-in account's existing migrations. The lookup does not extend their idle lifetime or discard any work. Workspace limits are unchanged.

## Upload limits shown in the UI · 2026-12-09

- Unified the Upload page and README with the existing per-file limits of 100,000 data rows, 3,000,000 cells, and 128 columns. Removed the duplicate upload summary. The backend limits are unchanged.
- Brought the existing upload and mapping merge fixes from GitHub main to the Render branch.

See [Engineering Notes](docs/engineering-notes.md) and [AI evaluation](docs/ai-evaluation.md) for the project documentation.
