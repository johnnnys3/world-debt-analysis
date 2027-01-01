# Progress
Updated: 2027-01-01 12:00

## Goal
An Airflow pipeline that keeps the debt dashboards current: a monthly refresh, plus a rebuild and retrain when the World Bank changes the yearly data. Requirements: `SPEC.md`. Terms: `CONTEXT.md`.

## State
All five slices of the pipeline are merged, and so are all pull requests up to 19. The last four were the downloads (16), the report texts (17), Windows, Mac and Linux (18) and the Slack alerts (19). Their branches are deleted.

The first live run finished on 1 January 2027 at 04:12 UTC, with `airflow dags test`. All six steps passed on the fourth download try; the first three failed because the Mac could not reach the network. It published the World Bank's December revision. High warnings went from 10 to 8: Burundi and Uzbekistan became Medium, and Kenya went from Medium to Low. The data year is still 2025.

The DAG is linked into `~/airflow/dags` and was switched on on 1 January 2027. No run started at that moment. The first scheduled run is 5 January 2027, 09:00 UTC.

The Airflow that was running on 1 January started on 31 December without `DEBT_PIPELINE_SLACK_WEBHOOK`, so it cannot post to Slack until it is restarted with the address set.

Tests: `.venv/bin/python -m pytest -q`, 145 passed (about 5 to 8 minutes, mostly training). GitHub runs them on Windows, Mac and Linux for every pull request.

Unchecked: a run started by the scheduler, a Power BI refresh, and `-m live` since slice 5.

## Next step
1. The user restarts Airflow in a terminal where `DEBT_PIPELINE_SLACK_WEBHOOK` is set (see Alerts in the README).
2. The user saves and commits the Power BI changes. On 1 January they were still uncommitted in the project folder.
3. On 5 January the Mac is awake, online and running Airflow at 09:00 UTC. Then check the first scheduled run: all six steps, the published files and the written texts. If a new data year is held, do not approve it.

After every published run, monthly or yearly, check the written texts: every number (warnings, past hit rates, behind rates, and debt figures such as the 49 countries above 15% of exports) and every country that is named. Update what changed. They are in three places: the report, `capstone/build_world_debt_report.py` and `capstone/POWERBI.md`.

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
- The project is open, so it must run on Windows, Mac and Linux (the user's request). Alerts go to Slack, if an address is set.
- Retrained scores differ by less than 1 point between an Apple chip and an Intel or AMD one, so one computer should do the published runs.
- After every push, wait for the CodeRabbit review and fix its valid points. Only then tell the user that the pull request is ready (the user's request).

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
