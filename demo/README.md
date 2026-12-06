# Five-minute demo

[Play the narrated backup walkthrough](migration-copilot-backup.mp4). It uses captured screens from synthetic localhost rehearsals, includes English captions, and is five minutes long.

## Prepare

- Start the local stack using the [project setup](../README.md). Enable `DEMO_MODE=true` and use independent private session and report signing keys. Enter the demo password on login and when switching roles.
- Use `AI_MODE=cached` for the offline walkthrough. A live run that falls back labels its output as fallback.
- There are 33 Tier 3 findings on the bundled fixture. For a manual five-minute slot, prepare a second synthetic migration with the other exceptions reviewed and documented, leaving the repair order shown on stage pending. Use a separate browser profile or the backup recording to avoid replacing the active migration during the live walkthrough.

## Benchmark wording

The weighted duplicate scorer measured **70.69% F1** on 720 graded synthetic pairs and **98.16% F1** on 10,000 Febrl pairs. False-merge rates were **1.11%** and **1.64%**, respectively. The earlier 100% scores describe a cached seed-42 fixture regression. The backup video predates the current benchmark and account setup. [Current results](../PROGRESS.md)

The custom seed-73 upload staged 680 rows across seven CSVs. After reviewing all 55 column outcomes, the Rule Engine reported **214 clean records, 15 Tier 2 warnings, 29 Tier 3 findings, and $4,743.76 in flagged variance**. These figures describe the validation step after mapping review, before deduplication and controller decisions.

## Walkthrough

| Time | Action |
| --- | --- |
| 0:00–0:45 | Sign in as the specialist and load the seven synthetic CSVs. Show the staged tables and row counts. |
| 0:45–1:30 | Open the Privacy Wall Inspector. Show masked metadata and its live-request status, then run mapping and point out the mapping mode and quarantine. |
| 1:30–2:30 | Run validation and deduplication. Show an invalid VIN, a broken RO, and a fuzzy customer match. |
| 2:30–3:45 | Show the locked report. Approve the non-financial Tier 2 merge, switch to controller, and approve the RO line sum with a note. Show the recorded dispositions for the other exceptions. |
| 3:45–4:45 | Show $0.00 and zero pending Tier 3 items. Attest, sign, and download the STAR package. Confirm the download and wipe the workspace. |
| 4:45–5:00 | Open Evaluation Metrics after wipe and show the scores and fixture provenance. |

The timed Phase 11 rehearsal and its stage overruns are recorded in [PROGRESS.md](../PROGRESS.md#phase-11--2026-12-04). Use the documented [verification command](../README.md#signed-export-and-workspace-wipe) to check the downloaded ZIP.
