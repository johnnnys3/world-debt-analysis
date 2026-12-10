# World Debt Analysis

An analysis of the external debt of 120 developing countries (2000–2025) using World Bank data, plus a machine-learning early-warning model that flags which countries are likely to **start falling behind on their debt payments** in the next one to two years.

## What's inside

| Notebook | What it does |
|---|---|
| [`Cleaning.ipynb`](capstone/notebooks/Cleaning.ipynb) | Cleans the raw World Bank debt data and adds historical income groups |
| [`Main.ipynb`](capstone/notebooks/Main.ipynb) | Exploratory analysis: debt forgiveness, who owes what, debt types, regional comparisons, missed payments, export burden, a Ghana case study and major shocks |
| [`Prediction.ipynb`](capstone/notebooks/Prediction.ipynb) | Predicts missed payments 1 and 2 years ahead and builds a 2026–2027 watchlist |

## The prediction model

- **Target:** a country's overdue share of external debt rises by 1 point or more next year (or within 2 years).
- **Inputs:** 21 warning signs: reserves, overdue debt, debt vs economy, debt service vs exports, interest rates, past record, inflation, growth, political stability and more.
- **Models compared:** 9, from logistic regression to tree ensembles.
- **Fair testing:** the model and its warning cut-off are chosen on 2000–2015 only; 2016–2024 is used once, as an unseen test.
- **Final model:** random forest + extra trees.

| Result | Score |
|---|---|
| Average AUC across 5 periods (2010–2024) | **0.85** |
| Warnings that turned out right (test years) | 26%, about 5x the 5% base rate |
| AUC, 2 years ahead | 0.87 |

**2026 watchlist:** Djibouti, Moldova, Burundi, Serbia, Iran, Liberia, Sri Lanka, Chad and Argentina.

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

Trained models are saved in `capstone/models/`.
