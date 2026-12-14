# Migration Copilot progress

## Workspace quota recovery · 2026-12-09

- When upload hits the workspace limit, Ingest Files can list and reopen the signed-in account's existing migrations. The lookup does not extend their idle lifetime or discard any work. Workspace limits are unchanged.

## Upload limits shown in the UI · 2026-12-09

- Unified the Upload page and README with the existing per-file limits of 100,000 data rows, 3,000,000 cells, and 128 columns. Removed the duplicate upload summary. The backend limits are unchanged.
- Brought the existing upload and mapping merge fixes from GitHub main to the Render branch.

See [Engineering Notes](docs/engineering-notes.md) and [AI evaluation](docs/ai-evaluation.md) for the project documentation.
