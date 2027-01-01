# Spec: debt data pipeline

Terms are defined in [CONTEXT.md](CONTEXT.md).

## Flow

```text
monthly run
  -> download yearly sources -> changed since the last rebuild?
       no  -> monthly refresh -> check -> publish
       yes -> rebuild in staging -> check
                same data year -> publish -> monthly refresh -> check -> publish
                new data year  -> hold for approval; live yearly data and models stay,
                                  and the monthly refresh still runs on them
```

## Requirements and checks

| # | Requirement | Passes when |
|---|---|---|
| 1 | Fetch all 47 IDS columns from the World Bank API | The pull matches the current raw CSV for 2000-2025: same 120 countries, same blanks, values within 0.01% |
| 2 | Fetch the five extra indicators and OGHIST | Both files load with the same columns as today |
| 3 | Save every changed download as a dated snapshot | An unchanged download adds no snapshot; existing snapshots are never modified |
| 4 | Rebuild only when the content of a yearly source changed | Two runs on the same data give one rebuild |
| 5 | Clean and retrain in Python modules using the published method | From today's raw files, `debt_cleaned`, `watchlist_2026`, `model_backtest` and `behind_rates` equal the current files |
| 6 | Stop on bad data | Each check below has a test with bad input, and the live files stay unchanged |
| 7 | Publish revisions automatically | A changed value in an existing year reaches the live files after the checks pass |
| 8 | Hold a new data year | A simulated 2026 release stays in staging until approved. The live yearly data and models stay unchanged, while the monthly refresh keeps updating `watchlist_latest.csv` and `powerbi_data.xlsx` from them |
| 9 | Safe to re-run | Running twice on the same inputs gives the same datasets |
| 10 | Never leave a half-published set | A failure during publishing restores the previous files |
| 11 | Run monthly in the existing Airflow | The DAG loads without errors and one full run succeeds in Airflow 3.4.1 |
| 12 | Make failures visible | A failed or held run shows in Airflow. It also posts to Slack if an address is set, and shows a pop-up on a Mac |
| 13 | Keep today's consumers working | Each monthly run rewrites `watchlist_latest.csv` (read by the Streamlit app) and `powerbi_data.xlsx` (read by Power BI) with the current signs and scores. File names and columns stay the same, and the Streamlit app opens on the result |

## Data checks (a failure stops the run)

- Country and year are unique, with no missing keys.
- None of the 120 countries has disappeared.
- No column lost more than 5% of its filled values since the last rebuild, or more than half of them in one year (if it had 10 or more).
- No more than 10% of a column's existing values moved by more than 10%.
- No more than 10 values of the extra indicators are impossible (for example, a budget balance outside -100 to 400% of GDP). Up to 10 are made blank and listed in the log.
- Every risk score is between 0 and 100.
- Average backtest AUC is at least 0.80 (today: 0.85).
- Monthly data is no more than 8 months old for the typical country (today: 5 months), so a few early reporters cannot hide stale data. The rule:
  - Reserves and inflation are checked separately, and both must pass.
  - Only our 120 countries count, and only those with a value for that sign. For reserves, that also needs the same month two years earlier.
  - Each country's month is the latest one with a value. The typical country is the median month; with an even number of countries, the newer of the two middle ones.
  - Age is the number of calendar months from that month to the month of the run. 8 passes and 9 fails.
- At least 30 countries have monthly values for each sign (today: reserves 42, inflation 53).

The limits are starting points and live in one settings file.

## Defaults to confirm

- **Schedule:** the 5th of each month, 09:00 UTC. A run missed because Airflow was off starts when Airflow next starts.
- **Airflow is started by hand** with `airflow-start`. Nothing runs while it is off.
- **Git:** the pipeline writes files but never commits them. You commit refreshed data when you want to.
- **Snapshots stay local** and are ignored by git.
- **Column names stay as they are**, although `Principal_Repayments_LT_USD` and `Disbursements_LT_USD` include IMF loans (World Bank codes `DT.AMT.DLTF.CD` and `DT.DIS.DLTF.CD`).

## Constraints

- Airflow uses Python 3.13 and the project uses 3.14, so tasks run the code with the project's own Python.
- The logic lives in modules that can be tested without Airflow.

## Out of scope

- dbt, Postgres, Docker and cloud hosting
- Choosing a new model type
- Changing the Power BI report or making its labels year-neutral
- Refreshing Power BI Desktop, which stays a manual **Refresh** and save
- Rewriting the notebooks, which stay as the research record

## Evidence so far (31 December 2026)

- All 40 numeric IDS columns have an API code that matches the current file. The country fields also match.
- The OGHIST download is byte-identical to the current file.
- Re-running `Cleaning.ipynb` and `Prediction.ipynb` reproduces the four datasets with zero difference.
