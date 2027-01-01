# World Debt Analysis

An analysis of the external debt of 120 developing countries (2000–2025) using World Bank data, plus a machine-learning early-warning model that flags which countries are likely to **start falling behind on their debt payments** in the next one to two years. Results are shown in a Power BI dashboard and a Streamlit app, and an Airflow pipeline keeps the data current.

![Dashboard page: why countries fall behind](docs/images/dashboard-why-countries-fall-behind.png)

## What's inside

| File | What it does |
|---|---|
| [`notebooks/Cleaning.ipynb`](capstone/notebooks/Cleaning.ipynb) | Cleans the raw World Bank debt data and adds historical income groups |
| [`notebooks/Main.ipynb`](capstone/notebooks/Main.ipynb) | What happened and why: debt forgiveness, who owes what, regions, missed payments, export burden, a Ghana case study, what moves together and major shocks |
| [`notebooks/Prediction.ipynb`](capstone/notebooks/Prediction.ipynb) | Predicts missed payments 1 and 2 years ahead, adds low-savings and high-payments warnings, and builds the 2026–2027 watchlist |
| [`app.py`](capstone/app.py) | Streamlit app: watchlist, country lookup with what-if sliders and debt news, a quick check from 6 numbers, and the model's accuracy |
| [`export_powerbi.py`](capstone/export_powerbi.py) | Builds `datasets/powerbi_data.xlsx`, the data behind the Power BI dashboard |
| [`build_world_debt_report.py`](capstone/build_world_debt_report.py) | Writes the 6 dashboard pages into a Power BI project |
| [`update_monthly.py`](capstone/update_monthly.py) | Pulls fresh World Bank data, rescores countries and rebuilds the Power BI data |
| [`pipeline/`](capstone/pipeline) | The same monthly refresh as a pipeline: builds in a staging folder, checks the data, then publishes |
| [`pipeline/yearly.py`](capstone/pipeline/yearly.py) | Downloads the yearly sources, keeps a snapshot of each change and says whether a rebuild is due |
| [`pipeline/cleaning.py`](capstone/pipeline/cleaning.py) | Cleans the raw debt data with the method of `Cleaning.ipynb`, and stops if the data is broken |
| [`pipeline/retraining.py`](capstone/pipeline/retraining.py) | Refits the published models and rebuilds the watchlist with the method of `Prediction.ipynb`, and stops if the result is not good enough |
| [`pipeline/rebuild.py`](capstone/pipeline/rebuild.py) | Cleans and retrains from the newest snapshots, checks the result, publishes a revision and holds a new data year |
| [`pipeline/checks.py`](capstone/pipeline/checks.py) and [`settings.py`](capstone/pipeline/settings.py) | The data checks that stop a run, and their limits |
| [`pipeline/publish.py`](capstone/pipeline/publish.py) | Swaps the checked files into the live folders, one publish at a time |
| [`debt_pipeline.py`](dags/debt_pipeline.py) | Airflow schedule for the pipeline |
| [`POWERBI.md`](capstone/POWERBI.md) | Step-by-step guide to the Power BI dashboard |
| [`tests/`](tests) | Tests for the pipeline, the app and the Airflow schedule |
| [`SPEC.md`](SPEC.md), [`CONTEXT.md`](CONTEXT.md), [`PROGRESS.md`](PROGRESS.md) | What the pipeline must do, what the terms mean, and where the work stands |
| [`ids-columns.md`](docs/ids-columns.md) | The World Bank series behind each column of the debt data |

## The dashboard

Six pages: **What happened**, **Who owes what**, **Why countries fall behind**, **Ghana**, **What's coming** and **What to do**. Each has a one-line takeaway, a row of headline numbers and the charts behind it.

![Dashboard page: what happened to debt, 2000–2025](docs/images/dashboard-what-happened.png)

To open it: in Power BI Desktop (Windows), open `capstone/WORLD_DEBT_ANALYSIS_BUILT/WORLD DEBT ANALYSIS.pbip`, then **Home → Refresh**, then **save (Ctrl+S)** so the refreshed data is kept for next time. The data path points to `capstone/datasets/powerbi_data.xlsx`; change it in **Transform data → Data source settings** if your folder is elsewhere. See [`POWERBI.md`](capstone/POWERBI.md).

To build the pages again from `Archive.zip`:

```bash
python capstone/build_world_debt_report.py capstone/Archive.zip
```

**This deletes the output folder (`WORLD_DEBT_ANALYSIS_BUILT`) and writes it again, so any change you made in Power BI Desktop is lost.** It also replaces the `.zip` with the same name next to it. Commit your changes first, or use `--output` with the name of a folder that does not exist yet: an existing one is deleted too, with everything in it.

## The prediction model

- **Target:** a country's overdue share of external debt rises by 1 point or more within 2 years.
- **Inputs:** 21 warning signs: savings (reserves), overdue debt, debt vs economy, debt payments vs exports, interest rates, past record, inflation, growth, political stability and more.
- **Models compared:** 9, from logistic regression to tree ensembles. Final model: random forest + extra trees.
- **Fair testing:** the model and its warning cut-off are chosen on 2000–2015 only; later years are used once, as an unseen test.

| Result | Score |
|---|---|
| Average AUC across 5 test periods (2010–2023) | **0.85** |
| Past warnings that came true | **45%**, about 5x the average |
| Low-savings warning (reserves under 3 months of imports), AUC | 0.96 |
| High-payments warning (debt payments over 20% of exports), AUC | 0.90 |

**2026–27 watchlist:** Djibouti, Moldova, Serbia, Sri Lanka, Iran, Liberia, Chad and Belize. Djibouti and Liberia also have a low-savings warning, and Sri Lanka a high-debt-payments warning.

## Data

- World Bank International Debt Statistics: `capstone/datasets/Developing_Countries_WB_Debt_2000_2026.csv`
- World Bank indicators (inflation, current account, growth, political stability, budget balance): `capstone/datasets/world_bank_extra.csv`
- World Bank historical income classifications: `capstone/datasets/OGHIST_2026_10_08.xlsx`

## Run it

Install once, from the project folder:

```bash
python -m venv .venv
source .venv/bin/activate          # Mac and Linux
.venv\Scripts\Activate.ps1         # Windows (PowerShell), instead of the line above
pip install -r requirements.txt
```

It needs Python 3.14 and runs on Windows, Mac and Linux. Only Power BI Desktop needs Windows, and Airflow needs Mac, Linux or [WSL](https://learn.microsoft.com/windows/wsl/install) (Linux inside Windows).

Open the Streamlit app:

```bash
streamlit run capstone/app.py
```

Refresh the monthly figures by hand (this changes the live files without the pipeline's checks):

```bash
python capstone/update_monthly.py
```

Open the notebooks:

```bash
jupyter notebook capstone/notebooks/
```

The notebooks show the original analysis. Their saved results and texts are from before the January 2027 data, so some numbers differ from the ones above. **Running `Cleaning.ipynb` or `Prediction.ipynb` overwrites the live files** in `datasets/`, and `Prediction.ipynb` also those in `models/`.

## Monthly pipeline (Airflow)

![The six steps of the pipeline in Airflow](docs/images/airflow-pipeline-graph.png)

On the 5th of each month at 09:00 UTC, Airflow first downloads the yearly sources and, if they changed, does the [yearly rebuild](#yearly-rebuild). Then it downloads the latest reserves and inflation figures, rescores every country and rebuilds `watchlist_latest.csv` and `powerbi_data.xlsx`. Everything is built in `capstone/staging/` first. If a check fails, the run stops there, that step changes no live files and you get an [alert](#alerts). So a failed yearly check also stops that month's refresh.

A new data year is not published until you approve it. Until then `publish_yearly` shows as skipped, you get an alert every month, and the monthly refresh goes on with the live data.

`update_monthly.py` does the same refresh by hand, but without the checks or staging.

**Set up once.** Tested with Airflow 3.4.1. From the project folder:

```bash
ln -s "$PWD/dags/debt_pipeline.py" ~/airflow/dags/debt_pipeline.py
```

On Windows, do this inside WSL, and make `.venv` there too. The pipeline uses the `.venv` from "Run it". To use another Python, name it before you start Airflow:

```bash
export DEBT_PIPELINE_PYTHON="/path/to/python"
```

Then start Airflow and switch on `debt_pipeline` in its web page.

### Alerts

A failed or held run always shows in Airflow, with the reason in the log. On a Mac you also get a pop-up. To get a Slack message on any computer:

1. Open [api.slack.com/apps](https://api.slack.com/apps) and create an app for your workspace.
2. Under **Incoming Webhooks**, switch them on, choose **Add New Webhook** and pick a channel.
3. Copy the address and set it before you start Airflow:

```bash
export DEBT_PIPELINE_SLACK_WEBHOOK="https://hooks.slack.com/services/..."
```

**Treat this address like a password:** anyone who has it can post in your channel. Never put it in a file that goes to git.

**Good to know**

- Runs happen only while Airflow is on. After a gap, the latest missed run starts when Airflow is back.
- The computer must be awake and online for the work to go on. A failed download is tried again every 15 minutes, up to 48 times, so the run survives some hours of sleep or no network. You hear about a download that keeps failing only after that, at least 12 hours later.
- After a run, open Power BI and choose **Refresh**, then save.
- The pipeline does not commit the refreshed files to git.
- The limits for the checks are in [`settings.py`](capstone/pipeline/settings.py).
- The two publish steps never overlap: if you start one by hand while the other is busy, it waits for it to finish.
- The other steps do not retry. If the computer sleeps for more than 5 minutes during one of them, Airflow may mark it as failed. Clear that step in the web page only if it shows as failed.
- If the computer shuts down during `publish` or `publish_yearly`, run that step again so all files match.
- An open Streamlit app loads the new models by itself after a rebuild.
- A failed run leaves its files in `capstone/staging/` so you can look at them. They are safe to delete.

## Yearly downloads

```bash
cd capstone
python -m pipeline.yearly download
```

This takes about a minute. It downloads the debt data, the five extra indicators and the income classifications, and saves each one in `capstone/snapshots/` only if its content changed. Then it lists the sources that changed since the last rebuild. Nothing is saved for any source if one of these checks fails:

- **Debt data and extra indicators:** every page arrived, all 120 countries are there, and no column is completely empty.
- **Income classifications:** the file opens as a workbook and has the sheet `Country Analytical History`. What is in the sheet is not checked here, so an empty sheet or missing countries would be saved. The cleaning step below stops on those.

Lost and unlikely values are checked by the rebuild below, not here.

Airflow does this at the start of each monthly run. Snapshots stay on this computer and are not in git.

## Cleaning

`pipeline/cleaning.py` does the same work as `Cleaning.ipynb`. From the raw files in `capstone/datasets/` it gives exactly the current `debt_cleaned.csv`. It returns the table and saves nothing; the rebuild below saves it:

```bash
cd capstone
python -c "
from pipeline.cleaning import clean
print(clean('datasets/Developing_Countries_WB_Debt_2000_2026.csv', 'datasets/OGHIST_2026_10_08.xlsx'))"
```

It stops with a message if:

- **Debt data:** a country and year appears twice, a country, code or year is blank, or a country has no debt figures at all.
- **Income classifications:** a country or year is missing, a country appears twice or never has a label, a label is unknown, or more than 4 countries have no label in the same year. Smaller gaps are filled with the country's label from the year before, or else the year after.

## Retraining

`pipeline/retraining.py` does the same work as the final part of `Prediction.ipynb`. From the cleaned debt data and `world_bank_extra.csv` in `capstone/datasets/` it gives the current `watchlist_2026.csv`, `model_backtest.csv` and `behind_rates.csv`, and models that score the same as the saved ones. On another kind of processor the scores differ a little: under 1 point out of 100 between an Apple chip and an Intel or AMD one. A country right on the line, such as Belize at 50.3, can then get another level, so let one computer do the published runs. It returns the tables and models and saves nothing; the rebuild below saves them. It takes about half a minute:

```bash
cd capstone
python -c "
import pandas as pd
from pipeline.cleaning import clean
from pipeline.retraining import retrain
debt = clean('datasets/Developing_Countries_WB_Debt_2000_2026.csv', 'datasets/OGHIST_2026_10_08.xlsx')
result = retrain(debt, pd.read_csv('datasets/world_bank_extra.csv'))
print(result.datasets['model_backtest.csv'])"
```

The type of model and its settings stay as published, so years can be compared. Only the warning cut-offs are chosen again, with the notebook's rule. The 2-year model carries its cut-off (`warning_cutoff`), the past hit rate of each level (`past_hit_rates`) and the rate of the average country (`base_rate`). The monthly refresh and the Streamlit app read them there, and use the published values for models saved by the notebook.

It stops with a message if:

- **Extra indicators:** a country and year of the debt data has no row, or a country and year appears twice. A row with blank values is allowed.
- **Debt data:** a country has no row in the data year, or no overdue amount or no total debt in the data year, so its overdue share is unknown.
- **Backtest:** the average AUC over the five test periods is under 0.80, or a period has no AUC because no country fell behind in it.

The column names (`Risk 2026`, `Risk by 2027`) do not change when a new data year is added.

## Yearly rebuild

`pipeline/rebuild.py` puts the downloads, cleaning and retraining together. Airflow runs it each month. By hand:

```bash
cd capstone
python -m pipeline.rebuild build --staging staging/yearly     # only notes it if no snapshot changed
python -m pipeline.rebuild publish --staging staging/yearly   # changes the live files
```

- **A revision** (same data year) goes live. All 13 files in `datasets/` and `models/` are replaced together, or none. That includes the three raw files, which keep their names although their content is newer. The watchlist then has yearly signs only, until the next monthly refresh.
- **A new data year** is held, because the dashboard labels name the years. `publish` changes nothing and ends with exit code 99. Look at the files in the staging folder, update the labels, then run `python -m pipeline.rebuild approve 2026` with the year that is waiting. The next build and publish check it again and put it live.

It compares the new downloads with the live files, and stops if:

- a country, a column or a year is missing, or a country and year appears twice
- a column lost more than 5% of its values, or more than half of them in one year
- more than 10% of a column's values moved by more than 10%
- more than 10 values of the extra indicators are impossible, such as a budget balance of 413,116% of GDP. Up to 10 are made blank and listed in the output
- the cleaning, the retraining or the checks on the watchlist fail

The limits are in [`settings.py`](capstone/pipeline/settings.py).

## Tests

```bash
pip install pytest
python -m pytest
```

The tests take about five minutes, mostly for training models. They use a fake World Bank. To check against the real one as well (the first of these will fail once the World Bank revises its debt figures for 2000-2025):

```bash
python -m pytest -m live
```

The Airflow tests are skipped if Airflow is not in `~/airflow/.venv`. Set `AIRFLOW_PYTHON` to point to another install.

GitHub runs all tests except the live ones on Windows, Mac and Linux for every pull request ([`tests.yml`](.github/workflows/tests.yml)).

Trained models are saved in `capstone/models/`.
