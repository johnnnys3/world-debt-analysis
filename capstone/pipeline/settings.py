"""Limits for the data checks. A failed check stops the run before anything is published."""
MAX_MONTHLY_AGE = 8          # months: how old the typical country's monthly data may be (World Bank lag was 5 in Dec 2026)
MIN_MONTHLY_COUNTRIES = 30   # countries of our 120 with monthly values, per sign (Dec 2026: reserves 42, inflation 53)
MAX_FILLED_DROP = 0.05       # share of filled values a column may lose compared with the live file
MAX_UNLABELLED_COUNTRIES = 4 # countries of our 120 that may lack an income label in one year (most since 2000: 4, in 2000)
MIN_BACKTEST_AUC = 0.80      # average over the five test periods of the 2-year question (Dec 2026: 0.85)
