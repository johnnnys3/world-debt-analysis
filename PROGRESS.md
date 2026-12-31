# Progress
Updated: 2026-12-31 19:54

## Goal
An Airflow pipeline that keeps the debt dashboards current: a monthly refresh, plus a rebuild and retrain when the World Bank changes the yearly data. Requirements: `SPEC.md`. Terms: `CONTEXT.md`.

## State

| Slice | Status |
|---|---|
| 1. Monthly refresh in Airflow | Merged (pull requests 1 and 2). Not linked into `~/airflow/dags` yet |
| 2. Yearly downloads, snapshots, change detection (requirements 1-4) | Next. Branch `feat/yearly-downloads`, only this handover so far |
| 3. Cleaning module | To do |
| 4. Retraining module (needs 3) | To do |
| 5. Full flow: publish revisions, hold a new data year (needs 1, 2, 4) | To do |

Tests: `.venv/bin/python -m pytest -q`, 23 passed on the merged code.

Unchecked: a Power BI refresh, and a full scheduler run since the review fixes (the three steps were re-run outside Airflow).

## Next step
1. Link the merged DAG as the README says, leave it paused, and check that it loads with no import errors.
2. Slice 2: write the failing tests first and show them to the user before building. Done when the API pull matches the current raw file (requirement 1), and a second run on unchanged data adds no snapshot.

## Decisions
- Python modules in `capstone/pipeline`, with a thin DAG. Tasks use the project's Python, because Airflow's is a different version.
- Versioned files, no database and no dbt: the data is small and the dashboards read files.
- The yearly debt data comes from the World Bank API, not a hand download.
- Each monthly run looks for changed yearly data. There is no separate yearly schedule.
- Retraining refits the published method and does not choose a new model, so years stay comparable.
- Revisions publish automatically. A new data year waits for approval, because the dashboard labels name the years.
- Monthly data may be up to 8 months old for the typical country (it was 5 in December 2026).
- Work in the project folder, not in a separate worktree (the user's request).

## Useful facts
- IDS codes and API address: `docs/ids-columns.md`. Pulling all 40 series took over 4 minutes with 5 at a time.
- OGHIST: `https://ddh-openapi.worldbank.org/resources/DR0095334/download`, byte-identical to the current file.
- The five extra indicators: codes and download code are in `Prediction.ipynb`, second code cell.
- Running `Cleaning.ipynb` then `Prediction.ipynb` on copies reproduced the four datasets exactly, so slices 3 and 4 can be tested against the current files.
- `update_monthly.py` has the 0.5 warning cut-off and the label `2025 (yearly)` written in. Slice 4 must take the cut-off from the retrained model.

## Did not work
- `DT.AMT.DLXF.CD` and `DT.DIS.DLXF.CD` look right for repayments and disbursements, but they leave out IMF loans and do not match the file.
- Judging freshness by the newest month: a few early reporters hid stale data.

## Watch out
- The Power BI project has uncommitted changes that belong to the user. Stage files by name, and never stash, reset or clean.
- Do not re-run an old failed `publish` after a newer run: it would put older data live.
