# Context

## Intent

Keep the debt dashboards current without running notebooks by hand. An Airflow pipeline refreshes the monthly signs, notices when the World Bank changes the yearly data, rebuilds and retrains when it does, and never publishes data that fails a check.

## Terms

| Term | Meaning |
|---|---|
| **Data year** | The latest year with real (not scheduled) debt figures. Today: 2025. |
| **Yearly sources** | International Debt Statistics (IDS), five extra World Bank indicators, and the income classification file (OGHIST). |
| **Monthly signs** | Reserves and inflation from the Global Economic Monitor (GEM). They cover about half the countries. |
| **Snapshot** | One saved download of a source. Never edited. |
| **Monthly refresh** | Put the latest monthly signs into the watchlist and rescore with the saved models. No retraining. |
| **Yearly rebuild** | Clean the snapshots, compute the 21 warning signs, refit the models and rebuild the datasets. |
| **Revision** | The World Bank changed figures, but the data year is the same. |
| **New data year** | The World Bank added a year. Dashboard labels such as `Risk 2026` become wrong. |
| **Staging** | Where a rebuild is written and checked before it goes live. |
| **Publish** | Replace the live files in `capstone/datasets/` and `capstone/models/`. |
| **Published method** | The final models and rules in `Prediction.ipynb`, without its comparison of 9 models. |

One row of the cleaned data is one country in one year. One row of the watchlist is one country.
