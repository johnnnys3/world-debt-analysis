"""Limits for the data checks. A failed check stops the run before anything is published."""
MAX_MONTHLY_AGE = 8          # months: how old the typical country's monthly data may be (World Bank lag was 5 in Dec 2026)
MIN_MONTHLY_COUNTRIES = 30   # countries of our 120 with monthly values, per sign (Dec 2026: reserves 42, inflation 53)
MAX_FILLED_DROP = 0.05       # share of filled values a column may lose compared with the live file
