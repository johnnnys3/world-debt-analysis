# World Debt Analysis

An analysis of the external debt of 120 developing countries (2000–2025) using World Bank data, plus a machine-learning early-warning model that flags which countries are likely to **start falling behind on their debt payments** in the next one to two years. Results are shown in a Power BI dashboard and a Streamlit app.

## What's inside

| File | What it does |
|---|---|
| [`notebooks/Cleaning.ipynb`](capstone/notebooks/Cleaning.ipynb) | Cleans the raw World Bank debt data and adds historical income groups |
| [`notebooks/Main.ipynb`](capstone/notebooks/Main.ipynb) | What happened and why: debt forgiveness, who owes what, regions, missed payments, export burden, a Ghana case study, what moves together and major shocks |
| [`notebooks/Prediction.ipynb`](capstone/notebooks/Prediction.ipynb) | Predicts missed payments 1 and 2 years ahead, adds low-savings and high-payments warnings, and builds the 2026–2027 watchlist |
| [`app.py`](capstone/app.py) | Streamlit app: watchlist and country lookup |
| [`export_powerbi.py`](capstone/export_powerbi.py) | Builds `datasets/powerbi_data.xlsx`, the data behind the Power BI dashboard |
| [`build_world_debt_report.py`](capstone/build_world_debt_report.py) | Writes the 6 dashboard pages into a Power BI project |
| [`update_monthly.py`](capstone/update_monthly.py) | Pulls fresh World Bank data, rescores countries and rebuilds the Power BI data |
| [`pipeline/`](capstone/pipeline) | The same monthly refresh as a pipeline: builds in a staging folder, checks the data, then publishes |
| [`pipeline/yearly.py`](capstone/pipeline/yearly.py) | Downloads the yearly sources, keeps a snapshot of each change and says whether a rebuild is due |
| [`pipeline/cleaning.py`](capstone/pipeline/cleaning.py) | Cleans the raw debt data with the method of `Cleaning.ipynb`, and stops if the data is broken |
| [`debt_pipeline.py`](dags/debt_pipeline.py) | Airflow schedule for the pipeline |
| [`POWERBI.md`](capstone/POWERBI.md) | Step-by-step guide to the Power BI dashboard |

## The dashboard

Six pages: **What happened**, **Who owes what**, **Why countries fall behind**, **Ghana**, **What's coming** and **What to do**. Each has a one-line takeaway, a row of headline numbers and the charts behind it.

To open it: in Power BI Desktop (Windows), open `capstone/WORLD_DEBT_ANALYSIS_BUILT/WORLD DEBT ANALYSIS.pbip`, then **Home → Refresh**, then **save (Ctrl+S)** so the refreshed data is kept for next time. The data path points to `capstone/datasets/powerbi_data.xlsx`; change it in **Transform data → Data source settings** if your folder is elsewhere. See [`POWERBI.md`](capstone/POWERBI.md).

## The prediction model

- **Target:** a country's overdue share of external debt rises by 1 point or more within 2 years.
- **Inputs:** 21 warning signs: savings (reserves), overdue debt, debt vs economy, debt payments vs exports, interest rates, past record, inflation, growth, political stability and more.
- **Models compared:** 9, from logistic regression to tree ensembles. Final model: random forest + extra trees.
- **Fair testing:** the model and its warning cut-off are chosen on 2000–2015 only; later years are used once, as an unseen test.

| Result | Score |
|---|---|
| Average AUC across 5 test periods (2010–2023) | **0.85** |
| Past warnings that came true | **44%**, about 5x the average |
| Low-savings warning (reserves under 3 months of imports), AUC | 0.96 |
| High-payments warning (debt payments over 20% of exports), AUC | 0.91 |

**2026–27 watchlist:** Djibouti, Moldova, Serbia, Sri Lanka, Liberia, Iran, Chad, Belize, Uzbekistan and Burundi. Djibouti and Liberia also have a low-savings warning, and Sri Lanka a high-debt-payments warning.

## Data

- World Bank International Debt Statistics: `capstone/datasets/Developing_Countries_WB_Debt_2000_2026.csv`
- World Bank indicators (inflation, current account, growth, political stability, budget balance): `capstone/datasets/world_bank_extra.csv`
- World Bank historical income classifications: `capstone/datasets/OGHIST_2026_10_08.xlsx`

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
jupyter notebook capstone/notebooks/
```

```bash
streamlit run capstone/app.py
```

```bash
python capstone/update_monthly.py
```

## Monthly pipeline (Airflow)

On the 5th of each month at 09:00 UTC, Airflow downloads the latest reserves and inflation figures, rescores every country and rebuilds `watchlist_latest.csv` and `powerbi_data.xlsx`. Everything is built in `capstone/staging/` first. If a check fails, the live files stay as they were and you get a macOS notification.

`update_monthly.py` does the same refresh by hand, but without the checks or staging.

**Set up once.** Tested with Airflow 3.4.1. From the project folder:

```bash
ln -s "$PWD/dags/debt_pipeline.py" ~/airflow/dags/debt_pipeline.py
```

The pipeline runs with `capstone/bin/python`. If you made `.venv` as in "Run it", point to that before you start Airflow:

```bash
export DEBT_PIPELINE_PYTHON="$PWD/.venv/bin/python"
```

Then start Airflow and switch on `debt_pipeline` in its web page.

**Good to know**

- Runs happen only while Airflow is on. After a gap, the latest missed run starts when Airflow is back.
- After a run, open Power BI and choose **Refresh**, then save.
- The pipeline does not commit the refreshed files to git.
- The limits for the checks are in [`settings.py`](capstone/pipeline/settings.py).
- If the Mac shuts down during `publish`, run that step again so both files match.
- A failed run leaves its files in `capstone/staging/` so you can look at them. They are safe to delete.

## Yearly downloads

```bash
cd capstone
python -m pipeline.yearly download
```

This takes about a minute. It downloads the debt data, the five extra indicators and the income classifications, and saves each one in `capstone/snapshots/` only if its content changed. Then it lists the sources that changed since the last rebuild. Nothing is saved for any source if one of these checks fails:

- **Debt data and extra indicators:** every page arrived, all 120 countries are there, and no column is completely empty.
- **Income classifications:** the file opens as a workbook and has the sheet `Country Analytical History`. What is in the sheet is not checked here, so an empty sheet or missing countries would be saved. The cleaning step below stops on those.

Single lost or unlikely values are not checked yet in any source.

It is not in the Airflow schedule yet, and nothing rebuilds from the snapshots yet. The dashboards still use the files in `capstone/datasets/`. Snapshots stay on this computer and are not in git.

## Cleaning

`pipeline/cleaning.py` does the same work as `Cleaning.ipynb`. From the raw files in `capstone/datasets/` it gives exactly the current `debt_cleaned.csv`. It returns the table and saves nothing, and no schedule calls it yet:

```bash
cd capstone
python -c "
from pipeline.cleaning import clean
print(clean('datasets/Developing_Countries_WB_Debt_2000_2026.csv', 'datasets/OGHIST_2026_10_08.xlsx'))"
```

It stops with a message if:

- **Debt data:** a country and year appears twice, a country, code or year is blank, or a country has no debt figures at all.
- **Income classifications:** a country or year is missing, a country appears twice or never has a label, a label is unknown, or more than 4 countries have no label in the same year. Smaller gaps are filled with the country's label from the year before, or else the year after.

## Tests

```bash
pip install pytest
python -m pytest
```

The tests use a fake World Bank. To check against the real one as well (the first of these will fail once the World Bank revises its debt figures for 2000-2025):

```bash
python -m pytest -m live
```

The Airflow tests are skipped if Airflow is not in `~/airflow/.venv`. Set `AIRFLOW_PYTHON` to point to another install.

Trained models are saved in `capstone/models/`.
