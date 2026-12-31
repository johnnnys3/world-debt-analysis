"""Limits for the data checks. A failed check stops the run before anything is published."""
MAX_MONTHLY_AGE = 8          # months: how old the typical country's monthly data may be (World Bank lag was 5 in Dec 2026)
MIN_MONTHLY_COUNTRIES = 30   # countries of our 120 with monthly values, per sign (Dec 2026: reserves 42, inflation 53)
MAX_FILLED_DROP = 0.05       # share of filled values a column may lose compared with the live file
MAX_UNLABELLED_COUNTRIES = 4 # countries of our 120 that may lack an income label in one year (most since 2000: 4, in 2000)
MIN_BACKTEST_AUC = 0.80      # average over the five test periods of the 2-year question (Dec 2026: 0.85)
MAX_YEAR_DROP = 0.50         # share of its values a column may lose within one year, if it had at least MIN_YEAR_VALUES
MIN_YEAR_VALUES = 10
MAX_MOVED = 0.10             # share of a column's existing values that may move by more than MOVED_BY
MOVED_BY = 0.10              # 0.10 = 10% of the old value
MAX_IMPOSSIBLE = 10          # values outside POSSIBLE that may be blanked before the run stops (Dec 2026: 8, all Somalia)
# Lowest and highest value that can be real, per extra indicator. In brackets: the extremes of our 120 countries.
POSSIBLE = {
    'budget_balance_pct_gdp': (-100, 400),    # (-53 to 239, Timor-Leste's oil money)
    'current_account_pct_gdp': (-100, 400),   # (-60 to 312, Timor-Leste)
    'real_gdp_growth_pct': (-100, 150),       # (-37 to 63)
    'inflation_pct': (-50, 1000),             # (-17 to 557, Zimbabwe)
    'political_stability': (-4, 4),           # (-3.05 to 1.5)
}
