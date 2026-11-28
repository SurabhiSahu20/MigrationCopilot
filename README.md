# Migration Copilot

Team Underthinkers, NIT Raipur. A local dealership data-migration prototype that maps legacy schemas, verifies records with deterministic rules, and routes exceptions for human review.

## Install

Use Python 3.10+ and Node.js with npm. Run from the repository root.

```sh
python3 -m venv venv && venv/bin/python -m pip install -r backend/requirements.txt && npm --prefix frontend ci
```

## Run locally

This command initializes `.env` if needed, prepares the seed-42 CSVs if missing, and starts both servers in the background.

```sh
(test -f .env || cp .env.example .env) &&
  (cd backend && { test -f synthetic_exports/ground_truth_manifest.json || ../venv/bin/python -m app.synthetic.generator; }) &&
  {
    (cd backend && exec ../venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --env-file ../.env) >/tmp/migration-copilot-api.log 2>&1 &
    npm --prefix frontend run dev -- --host 127.0.0.1 --strictPort >/tmp/migration-copilot-ui.log 2>&1 &
  }
```

Open `http://127.0.0.1:5173`, sign in as a specialist, and use **Load Synthetic Bundle** to ingest the seeded fixtures into your active migration. The API runs on port 8000. Use `fg` and Ctrl-C for each background job when finished. Docker Compose currently references a missing frontend Dockerfile. See [PROGRESS.md](PROGRESS.md) for the current review, build, and release status.

### Demo accounts

| Role | Default demo password |
| --- | --- |
| Specialist | `specialist123` |
| Controller | `controller123` |
| Admin | `admin123` |
| Viewer | `viewer123` |

### Environment

Copy [.env.example](.env.example) to `.env` for local backend settings. The run command loads that file explicitly. Vite reads frontend variables from the shell or `frontend/.env.local`.

| Variables | Purpose |
| --- | --- |
| `APP_ENV`, `FRONTEND_ORIGIN`, `VITE_API_BASE_URL` | Runtime environment, allowed frontend origin, and API base URL |
| `AI_MODE`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `MAX_AI_RETRIES` | Cached or live mapping, live credentials, model selection, and retry limit. The default mode is `cached` and the default model is `claude-sonnet-5-5`. |
| `SESSION_SECRET_KEY`, `DEMO_MODE`, `DEMO_CONTROLLER_PASSWORD`, `DEMO_SPECIALIST_PASSWORD` | Session signing and demo settings. Role-switch gating is tracked in the recovery report. |
| `REPORT_SIGNING_KEY`, `TEMP_WORKSPACE_DIR` | Reserved configuration for report signing and workspace lifecycle. |

### Checks and demo

```sh
(cd backend && ../venv/bin/python -m pytest -q)
(cd frontend && npx --no-install tsc --noEmit && npm run build)
```

The five-minute walkthrough is in §9 of the [PRD](docs/01_PRD.pdf). Apply the [errata](docs/00_ERRATA_AND_DECISIONS.md) when rehearsing.
