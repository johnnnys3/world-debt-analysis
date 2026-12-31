# Progress
Updated: 2026-12-31 20:58

## Goal
An Airflow pipeline that keeps the debt dashboards current: a monthly refresh, plus a rebuild and retrain when the World Bank changes the yearly data. Requirements: `SPEC.md`. Terms: `CONTEXT.md`.

## State

| Slice | Status |
|---|---|
| 1. Monthly refresh in Airflow | Merged (pull requests 1 and 2). Linked into `~/airflow/dags`, loads without errors, paused |
| 2. Yearly downloads, snapshots, change detection (requirements 1-4) | Merged (pull request 3). Run by hand; not in the DAG until slice 5 |
| 3. Cleaning module (`pipeline/cleaning.py`) | Built, pull request open from `feat/cleaning-module`. Gives the current `debt_cleaned.csv` byte for byte |
| 4. Retraining module (needs 3) | Next |
| 5. Full flow: publish revisions, hold a new data year (needs 1, 2, 4) | To do |

Tests: `.venv/bin/python -m pytest -q`, 63 passed. `-m live` checks the real World Bank: 3 passed on 31 December 2026.

Unchecked: a Power BI refresh, and a full scheduler run since the review fixes (the three steps were re-run outside Airflow).

## Next step
Once the slice 3 pull request is merged: slice 4, the retraining module, on a new branch `feat/retraining-module` from `main`. Write the failing tests first and show them to the user. Done when it turns `clean(...)` and `world_bank_extra.csv` from `capstone/datasets/` into `watchlist_2026`, `model_backtest` and `behind_rates` equal to the current files.

## Decisions
- Python modules in `capstone/pipeline`, with a thin DAG. Tasks use the project's Python, because Airflow's is a different version.
- Versioned files, no database and no dbt: the data is small and the dashboards read files.
- The yearly debt data comes from the World Bank API, not a hand download.
- Each monthly run looks for changed yearly data. There is no separate yearly schedule.
- Retraining refits the published method and does not choose a new model, so years stay comparable.
- Revisions publish automatically. A new data year waits for approval, because the dashboard labels name the years.
- Monthly data may be up to 8 months old for the typical country (it was 5 in December 2026).
- A rebuild is due when the newest snapshot differs from the last *rebuilt* one, so a failed rebuild is tried again.
- Any changed value counts as a change. The extra indicators keep only our 120 countries.
- Slice 5 adds the yearly download to the DAG, and the checks on lost and moved values. Compare those with the last rebuilt snapshot, so a rejected download never becomes the baseline.
- Cleaning stops when more than 4 of our countries lack an income label in one year (the user chose the strict limit; 4 is the most since 2000). It also stops when the debt data has a year that the income sheet lacks.
- Cleaning returns the table and saves nothing. Slice 5 decides where it goes.
- Work in the project folder, not in a separate worktree (the user's request).

## Useful facts
- IDS codes and API address: `docs/ids-columns.md`. Pulling all 40 series took 22 seconds on 31 December, and over 4 minutes earlier that day.
- OGHIST: `https://ddh-openapi.worldbank.org/resources/DR0095334/download`, byte-identical to the current file. It refuses Python's default client name (403).
- The five extra indicators: codes and download code are in `Prediction.ipynb`, second code cell.
- Running `Cleaning.ipynb` then `Prediction.ipynb` on copies reproduced the four datasets exactly, so slices 3 and 4 can be tested against the current files.
- `update_monthly.py` has the 0.5 warning cut-off and the label `2025 (yearly)` written in. Slice 4 must take the cut-off from the retrained model.
- The World Bank revised the extra indicators on 16 December 2026, after `world_bank_extra.csv` was downloaded (10 December): about 900 values for our countries changed. The first rebuild will therefore change the scores. Test slices 3 and 4 on the files in `datasets/`, not on the snapshots.
- That revision broke Somalia's budget balance for 2017-2024 (2023: 15.7 became 413,116% of GDP). The planned checks would miss it, because too few values moved. Before slice 5 publishes a rebuild, agree a range check with the user.

## Did not work
- `DT.AMT.DLXF.CD` and `DT.DIS.DLXF.CD` look right for repayments and disbursements, but they leave out IMF loans and do not match the file.
- Judging freshness by the newest month: a few early reporters hid stale data.

## Watch out
- The Power BI project has uncommitted changes that belong to the user. Stage files by name, and never stash, reset or clean.
- Do not re-run an old failed `publish` after a newer run: it would put older data live.
