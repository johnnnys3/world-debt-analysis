# Progress
Updated: 2026-12-31 22:45

## Goal
An Airflow pipeline that keeps the debt dashboards current: a monthly refresh, plus a rebuild and retrain when the World Bank changes the yearly data. Requirements: `SPEC.md`. Terms: `CONTEXT.md`.

## State

| Slice | Status |
|---|---|
| 1. Monthly refresh in Airflow | Merged (pull requests 1 and 2). Linked into `~/airflow/dags`, loads without errors, paused |
| 2. Yearly downloads, snapshots, change detection (requirements 1-4) | Merged (pull request 3). In the DAG since slice 5 |
| 3. Cleaning module (`pipeline/cleaning.py`) | Merged (pull request 4). Gives the current `debt_cleaned.csv` byte for byte |
| 4. Retraining module (`pipeline/retraining.py`) | Merged (pull request 5). Gives the current three datasets byte for byte, and models with the same scores |
| 5a. Rebuild, checks, hold (`pipeline/rebuild.py`) | Built on `feat/yearly-rebuild`, pull request 6 waiting for the user |
| 5b. Rebuild in the DAG, app loads new models | Built on `feat/rebuild-in-airflow`, on top of pull request 6. Waiting for the user |

Tests: `.venv/bin/python -m pytest -q`, 125 passed (about 5 minutes, mostly training). `-m live` last passed before slice 5.

Proven in Airflow 3.4.1 with `airflow dags test`, on a temporary copy of the project: a real rebuild and refresh, a second run without changes, a simulated 2026 that is held, and its publication after approval.

Unchecked: a run on the live files, a run started by the scheduler since slice 5, and a Power BI refresh.

## Next step
1. The user merges pull request 6, then the one on top of it.
2. With the user's yes, run the DAG once on the live files. It publishes the World Bank's December revision. On the copy, High warnings went from 10 to 8: Burundi and Uzbekistan became Medium, and Kenya went from Medium to Low.
3. Then update the watchlist named in `README.md`, check the texts in the Power BI report, and commit the new files in `datasets/` and `models/`.

Before a new data year is approved: `export_powerbi.py` and the report have 2025, 2026 and 2027 written in. They must be updated first.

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
- New downloads are compared with the live files, so a rejected download never becomes the baseline.
- Impossible values of the extra indicators are made blank and listed; more than 10 stop the run (the user's choice). Limits are in `settings.py`.
- A rebuild publishes the three raw files too, under their old names: `export_powerbi.py` reads one, and the tests rebuild today's files from them.
- A held year is built and checked again every run. `approve YEAR` only lets the next run publish it.
- A failed yearly check also stops that month's refresh, as in `SPEC.md`.
- Cleaning stops when more than 4 of our countries lack an income label in one year (the user chose the strict limit; 4 is the most since 2000). It also stops when the debt data has a year that the income sheet lacks.
- Cleaning returns the table and saves nothing. `rebuild.py` decides where it goes.
- Retraining keeps the published model and settings, and chooses only the cut-offs again. The 2-year cut-off is stored on the model as `warning_cutoff`; the refresh and the app read it there, and use 0.5 for models saved by the notebook.
- Retraining stops when a country has no overdue share in the data year, or a test period has no AUC. Blank indicators are allowed: budget balance is blank for every country in 2025.
- Work in the project folder, not in a separate worktree (the user's request).

## Useful facts
- IDS codes and API address: `docs/ids-columns.md`. Pulling all 40 series took 22 seconds on 31 December, and over 4 minutes earlier that day.
- OGHIST: `https://ddh-openapi.worldbank.org/resources/DR0095334/download`, byte-identical to the current file. It refuses Python's default client name (403).
- The five extra indicators: codes and download code are in `Prediction.ipynb`, second code cell.
- Running `Cleaning.ipynb` then `Prediction.ipynb` on copies reproduced the four datasets exactly, so slices 3 and 4 can be tested against the current files.
- The World Bank revised the extra indicators on 16 December 2026, after `world_bank_extra.csv` was downloaded (10 December): about 900 values for our countries changed. The first rebuild will therefore change the scores. Test slices 3 and 4 on the files in `datasets/`, not on the snapshots.
- That revision broke Somalia's budget balance for 2017-2024 (2023: 15.7 became 413,116% of GDP). The range check now blanks those 8 values.

## Did not work
- `DT.AMT.DLXF.CD` and `DT.DIS.DLXF.CD` look right for repayments and disbursements, but they leave out IMF loans and do not match the file.
- Judging freshness by the newest month: a few early reporters hid stale data.

## Watch out
- The Power BI project has uncommitted changes that belong to the user. Stage files by name, and never stash, reset or clean.
- Do not re-run an old failed `publish` after a newer run: it would put older data live.
