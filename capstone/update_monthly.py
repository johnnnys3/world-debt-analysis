"""Monthly refresh: update the warning signs that have real monthly data, then re-score every country.

Run:  python capstone/update_monthly.py
Reads  datasets/watchlist_2026.csv (yearly signs, from notebooks/Prediction.ipynb) and the saved models.
Writes datasets/watchlist_latest.csv, which the Streamlit app shows when it exists,
then rebuilds datasets/powerbi_data.xlsx for Power BI (export_powerbi.py).

Monthly source: World Bank Global Economic Monitor (free). It covers about half the countries; the rest keep
their yearly values. Monthly exports exist too but measure something different (dollar value of goods,
not real growth of goods and services), so they are left out. Overdue debt, debt vs economy and the other debt signs only come out yearly (World Bank
International Debt Statistics, each December): re-run Prediction.ipynb when that is released.
"""
import json
import urllib.request
from pathlib import Path

import joblib
import pandas as pd

import export_powerbi

HERE = Path(__file__).parent
# World Bank series -> our name: total reserves (millions of $), and inflation compared with a year earlier (%).
SERIES = {'TOTRESV': 'reserves_musd', 'CPTOTSAXNZGY': 'inflation_yoy'}


def fetch(code, start):
    """One monthly Global Economic Monitor series for all countries -> long table (country_code, month, value)."""
    rows, page = [], 1
    while True:
        url = (f'https://api.worldbank.org/v2/country/all/indicator/{code}?source=15&format=json'
               f'&date={start}:{pd.Timestamp.today():%YM%m}&per_page=10000&page={page}')
        # The reply is [page details, rows]. When there is nothing to show, the rows are missing or null.
        meta, *data = json.loads(urllib.request.urlopen(url, timeout=180).read())
        rows += [{'country_code': x['countryiso3code'] or x['country']['id'],
                  'month': pd.Period(x['date'].replace('M', '-'), 'M'), 'value': x['value']}
                 for x in (data[0] if data and data[0] else []) if x['value'] is not None]
        if page >= meta.get('pages', 1):
            return pd.DataFrame(rows)
        page += 1


def monthly_signs(start):
    """Latest monthly values of 3 warning signs per country, plus the latest month used."""
    # Per series: one row per month, one column per country.
    s = {name: fetch(code, start).pivot(index='month', columns='country_code', values='value').sort_index()
         for code, name in SERIES.items()}
    out = {}

    def note(cc, values, month):
        """Add values for one country, and keep the newest month seen so far."""
        d = out.setdefault(cc, {})
        d.update(values)
        d['as_of'] = max(d.get('as_of', month), month)   # newest of the signs, shown in the app

    for cc, r in s['reserves_musd'].items():
        r = r.dropna()
        if len(r) and (r.index[-1] - 24) in r.index:   # need the same month 2 years earlier
            note(cc, {'reserves_usd': r.iloc[-1] * 1e6,
                      'reserves_change_2y': (r.iloc[-1] / r[r.index[-1] - 24] - 1) * 100,
                      'reserves_as_of': r.index[-1]}, r.index[-1])
    for cc, v in s['inflation_yoy'].items():
        v = v.dropna()
        if len(v):
            note(cc, {'inflation_pct': v.iloc[-1], 'inflation_as_of': v.index[-1]}, v.index[-1])
    return pd.DataFrame.from_dict(out, orient='index')


def start_month():
    """January three years ago: far enough back to compare the latest month with the same month 2 years earlier."""
    return f'{pd.Timestamp.today().year - 3}M01'


def main(home=HERE, new=None):
    """Rescore from the data in `home`. `new`: monthly signs already downloaded (default: download them now)."""
    watch = pd.read_csv(home / 'datasets/watchlist_2026.csv')
    debt = pd.read_csv(home / 'datasets/debt_cleaned.csv')
    last_year = debt[debt.year == debt.year.max()].set_index('country_code')
    total_debt, reserves_last = last_year['total_external_debt_usd'], last_year['foreign_reserves_usd']
    model_1y = joblib.load(home / 'models/missed_payments_1_year.joblib')
    model_2y = joblib.load(home / 'models/missed_payments_2_years.joblib')
    # Models saved by Prediction.ipynb do not carry their cut-off; it chose 0.5 (Step 8).
    cutoff = getattr(model_2y, 'warning_cutoff', 0.5)
    features = list(model_1y.feature_names_in_)   # the 21 signs, in training order

    new = monthly_signs(start_month()) if new is None else new
    latest = watch.set_index('country_code')
    latest['Data as of'] = f'{debt.year.max()} (yearly)'
    latest['Monthly signs updated'] = ''
    for cc, row in new.iterrows():
        # The monthly data also covers countries and groups outside this project.
        if cc not in latest.index:
            continue
        # The signs that get a monthly value for this country. The others keep their yearly value.
        signs = []
        if pd.notna(row.get('reserves_usd')) and pd.notna(total_debt.get(cc)):
            latest.loc[cc, 'reserves_pct_of_debt'] = row['reserves_usd'] / total_debt[cc] * 100
            latest.loc[cc, 'reserves_change_2y'] = row['reserves_change_2y']
            if reserves_last.get(cc, 0) > 0:   # ponytail: imports stay at last year's level (no monthly imports data)
                latest.loc[cc, 'reserves_months_of_imports'] *= row['reserves_usd'] / reserves_last[cc]
            signs.append('reserves')
        if pd.notna(row.get('inflation_pct')):
            latest.loc[cc, 'inflation_pct'] = row['inflation_pct']
            signs.append('inflation')
        if signs:
            latest.loc[cc, 'Data as of'] = str(row['as_of'])
            latest.loc[cc, 'Monthly signs updated'] = ', '.join(signs)

    scored = latest['Risk 2026'].notna()   # countries already 5%+ overdue stay unscored
    # Column 1 of predict_proba is the score for 'falls behind'.
    latest.loc[scored, 'Risk 2026'] = model_1y.predict_proba(latest.loc[scored, features])[:, 1] * 100
    latest.loc[scored, 'Risk by 2027'] = model_2y.predict_proba(latest.loc[scored, features])[:, 1] * 100
    latest.loc[scored, 'Level (by 2027)'] = (latest.loc[scored, 'Risk by 2027'] / 100).map(
        lambda v: 'High (warning)' if v >= cutoff else 'Medium' if v >= cutoff / 2 else 'Low')
    # The yearly watchlist only has rates for the levels it uses, and a country can move to another level.
    in_use = watch.groupby('Level (by 2027)')['Past hit rate (%)'].first().to_dict()
    latest['Past hit rate (%)'] = latest['Level (by 2027)'].map(getattr(model_2y, 'past_hit_rates', in_use))
    for column, side in joblib.load(home / 'models/side_warnings.joblib').items():   # reserves / debt-payment warnings, all countries
        latest[column] = side['model'].predict_proba(latest[side['features']])[:, 1] * 100

    latest.reset_index()[watch.columns.tolist() + ['Data as of', 'Monthly signs updated']] \
        .to_csv(home / 'datasets/watchlist_latest.csv', index=False)
    done = latest['Monthly signs updated'] != ''
    print(f"{done.sum()} of {len(latest)} countries updated with monthly data "
          f"(latest month: {latest.loc[done, 'Data as of'].max()}); "
          f"{(latest['Level (by 2027)'] == 'High (warning)').sum()} warnings "
          f"(yearly data alone: {(watch['Level (by 2027)'] == 'High (warning)').sum()}).")
    export_powerbi.main(home)   # refresh the Power BI workbook from the new scores


if __name__ == '__main__':
    main()
