"""Build datasets/powerbi_data.xlsx: one sheet per table for the Power BI dashboard (guide: POWERBI.md).

Run:  python capstone/export_powerbi.py   (update_monthly.py also runs it at the end)
Numbers follow notebooks/Main.ipynb (what happened, why) and notebooks/Prediction.ipynb (watchlist, accuracy).
add_lookups() is shared with app.py so the app and Power BI show the same scores.
"""
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

HERE = Path(__file__).parent
SIDE_CUTOFF = 50   # side warnings: flagged when risk is 50+ (more likely than not)
SIDE_SIGN = {'Reserves risk 2026': 'reserves_months_of_imports', 'Payments risk 2026': 'debt_payments_pct_of_exports'}

FEATURES = {   # the 21 warning signs, in plain words
    'reserves_pct_of_debt': 'Cash saved, % of debt',
    'unpaid_pct_of_debt': 'Debt already overdue (%)',
    'debt_pct_of_gni': 'Debt vs economy (% of GNI)',
    'debt_payments_pct_of_exports': 'Exports spent on debt (%)',
    'short_term_debt_pct': 'Debt due within a year (%)',
    'avg_interest_new_loans_pct': 'Interest on new loans (%)',
    'bond_share': 'Bond debt (%)',
    'low_interest_debt_pct': 'Cheap debt (%)',
    'gni_growth': 'Economy growth (%)',
    'exports_growth': 'Export growth (%)',
    'reserves_change_2y': 'Change in cash saved, 2 yrs (%)',
    'unpaid_change_1y': 'Change in overdue debt, 1 yr (points)',
    'debt_change_2y': 'Change in debt vs economy, 2 yrs (points)',
    'interest_change_1y': 'Change in interest paid, 1 yr (%)',
    'worst_overdue_past_5y': 'Worst overdue, past 5 yrs (%)',
    'fell_behind_before': 'Fell behind before (1 = yes)',
    'inflation_pct': 'Inflation (%)',
    'current_account_pct_gdp': 'Money in minus money out (% of GDP)',
    'real_gdp_growth_pct': 'Growth after inflation (%)',
    'political_stability': 'Political stability (higher = more stable)',
    'budget_balance_pct_gdp': 'Budget balance (% of GDP)',
}

# Debt column -> lender name on the dashboards. Only government debt is recorded by lender.
LENDERS = {'bond_debt_usd': 'Bonds (investors)', 'multilateral_debt_usd': 'World Bank & other development lenders',
           'bilateral_debt_usd': 'Other governments', 'commercial_bank_debt_usd': 'Banks', 'imf_loans_usd': 'IMF'}
# Crisis years, which get their own colour in the yearly charts.
SHOCKS = {2008: '2008–09 financial crisis', 2009: '2008–09 financial crisis',
          2014: '2014–15 commodity crash', 2015: '2014–15 commodity crash', 2020: 'COVID'}


def add_lookups(watch, home=HERE):
    """Watchlist extras shared by app.py and Power BI.
    - Side-warning scores blanked when the country's own number is missing (the model would be guessing).
    - Countries already 5%+ overdue get historical rates from behind_rates.csv (Prediction.ipynb, Step 13)."""
    watch = watch.copy()
    for column, sign in SIDE_SIGN.items():
        watch.loc[watch[sign].isna(), column] = np.nan
    rates = pd.read_csv(home / 'datasets/behind_rates.csv').set_index(['band', 'trend'])
    is_behind = watch['Overdue now (%)'] >= 5
    # right=False: exactly 5% is in '5–10%', and exactly 10% is in '10–20%'. Must match the bands in behind_rates.csv.
    band = pd.cut(watch['Overdue now (%)'], [5, 10, 20, np.inf], right=False, labels=['5–10%', '10–20%', '20%+']).astype(str)
    trend = (watch['unpaid_change_1y'] >= 1).map({True: 'Rose 1+ point', False: 'Flat or falling'})
    # One looked-up row per country, in the order of the watchlist. Its index is (band, trend), so copy by position
    # (.values), and leave the rates blank for countries that are not behind.
    looked_up = rates.reindex(list(zip(band, trend)))
    watch['Still behind by 2027 (%)'] = looked_up['Still behind 2 yrs later (%)'].where(is_behind.values).values
    watch['Gets worse by 2027 (%)'] = looked_up['Got worse (%)'].where(is_behind.values).values
    watch['Past cases'] = looked_up['Past cases'].values
    watch['Situation'] = band + ' overdue, ' + trend.str.lower() + ' last year'
    return watch


def load_history(home=HERE):
    """debt_cleaned.csv + world_bank_extra.csv, with the extra columns the notebooks build."""
    debt = pd.read_csv(home / 'datasets/debt_cleaned.csv').sort_values(['country', 'year'])
    extra = pd.read_csv(home / 'datasets/world_bank_extra.csv')
    debt = debt.merge(extra, on=['country_code', 'year'], how='left')
    # World Bank records Mali's 2016-17 reserves at ~20x its whole economy: a recording error, so drop it.
    # ponytail: 5x GNI catches only that; real big savers (Lebanon, Botswana, Algeria) sit near 1x.
    bad = debt['foreign_reserves_usd'] > 5 * debt['gni_usd']
    debt.loc[bad, ['foreign_reserves_usd', 'reserves_pct_of_debt', 'reserves_months_of_imports']] = np.nan
    debt['unpaid_usd'] = debt['unpaid_principal_usd'] + debt['unpaid_interest_usd']
    debt['unpaid_pct_of_debt'] = debt['unpaid_usd'] / debt['total_external_debt_usd'] * 100
    by = debt.groupby('country')
    # Last year's and next year's overdue share of the same country.
    before, after = by['unpaid_pct_of_debt'].shift(1), by['unpaid_pct_of_debt'].shift(-1)
    # Main.ipynb Part 6: under 5% last year, up 2+ points, still up next year, and the dollars rose too
    debt['started_missing'] = ((before < 5) & (debt['unpaid_pct_of_debt'] - before >= 2)
                               & (after - before >= 2) & (debt['unpaid_usd'] > by['unpaid_usd'].shift(1)))
    debt['gni_growth'] = by['gni_usd'].pct_change() * 100
    debt['interest_growth'] = by['interest_payments_usd'].pct_change() * 100
    # Growth from zero gives infinity: treat it as missing.
    debt[['gni_growth', 'interest_growth']] = debt[['gni_growth', 'interest_growth']].replace([np.inf, -np.inf], np.nan)
    debt['bond_share'] = debt['bond_debt_usd'] / debt['total_external_debt_usd'] * 100
    return debt


def history_table(debt):
    """One row per country and year, with amounts in $ billion and names a reader understands."""
    bn = 1e9
    return pd.DataFrame({
        'country_code': debt['country_code'], 'Country': debt['country'], 'Year': debt['year'],
        'Income group (that year)': debt['income_group'],
        'Total debt ($bn)': debt['total_external_debt_usd'] / bn,
        'Government debt ($bn)': debt['public_debt_usd'] / bn,
        'Company debt ($bn)': debt['private_debt_usd'] / bn,
        'Short-term debt ($bn)': debt['short_term_debt_usd'] / bn,
        'Debt payments ($bn)': debt['total_debt_payments_usd'] / bn,
        'Interest paid ($bn)': debt['interest_payments_usd'] / bn,
        'Overdue debt ($bn)': debt['unpaid_usd'] / bn,
        'Debt forgiven ($bn)': -debt['debt_forgiven_usd'] / bn,   # stored negative; flipped so more = more forgiven
        'Reserves ($bn)': debt['foreign_reserves_usd'] / bn,
        'Exports ($bn)': debt['exports_usd'] / bn,
        'GNI ($bn)': debt['gni_usd'] / bn,
        'Debt (% of GNI)': debt['debt_pct_of_gni'],
        'Government debt (% of GNI)': debt['public_debt_usd'] / debt['gni_usd'] * 100,
        'Company debt (% of GNI)': debt['private_debt_usd'] / debt['gni_usd'] * 100,
        'Debt payments (% of exports)': debt['debt_payments_pct_of_exports'],
        'Overdue (% of debt)': debt['unpaid_pct_of_debt'],
        'Reserves (% of debt)': debt['reserves_pct_of_debt'],
        'Reserves (months of imports)': debt['reserves_months_of_imports'],
        'Short-term debt (% of debt)': debt['short_term_debt_pct'],
        'Cheap debt (% of debt)': debt['low_interest_debt_pct'],
        'Interest on new loans (%)': debt['avg_interest_new_loans_pct'],
        'Economy growth (%)': debt['gni_growth'],
        'Inflation (%)': debt['inflation_pct'],
        'Growth after inflation (%)': debt['real_gdp_growth_pct'],
        'Money in minus money out (% of GDP)': debt['current_account_pct_gdp'],
        'Budget balance (% of GDP)': debt['budget_balance_pct_gdp'],
        'Political stability': debt['political_stability'],
        'Started missing payments (1 = yes)': debt['started_missing'].astype(int),
    })


def lenders_table(debt):
    """Who governments owe, long format: one row per country, year and lender."""
    owed = debt[['country_code', 'year'] + list(LENDERS)].rename(columns=LENDERS)
    # What the five lenders do not explain. Rounding can make it slightly negative, so stop at zero.
    owed['Other'] = (debt['public_debt_usd'] - debt[list(LENDERS)].sum(axis=1)).clip(lower=0)
    long = owed.melt(['country_code', 'year'], var_name='Lender', value_name='Owed ($bn)')
    long['Owed ($bn)'] /= 1e9
    return long.rename(columns={'year': 'Year'})


def yearly_table(debt):
    """Typical (median) country per year, plus totals: the trend and shock lines (Main.ipynb Parts 1, 7, 10)."""
    by = debt.groupby('year')
    out = pd.DataFrame({
        'Typical debt (% of GNI)': by['debt_pct_of_gni'].median(),
        'Typical debt payments (% of exports)': by['debt_payments_pct_of_exports'].median(),
        'Typical economy growth (%)': by['gni_growth'].median(),
        'Typical interest growth (%)': by['interest_growth'].median(),
        'Total debt ($tn)': by['total_external_debt_usd'].sum() / 1e12,
        'Debt forgiven ($bn)': -by['debt_forgiven_usd'].sum() / 1e9,
        'Overdue debt ($bn)': by['unpaid_usd'].sum() / 1e9,
        'Countries paying 15%+ of exports': by['debt_payments_pct_of_exports'].apply(lambda s: (s > 15).sum()),
        'Countries started missing payments': by['started_missing'].sum(),
    })
    out.index.name = 'Year'
    out = out.reset_index()
    out.loc[out['Year'] == 2000, ['Typical economy growth (%)', 'Typical interest growth (%)']] = np.nan  # no year before
    out.insert(1, 'Shock', out['Year'].map(SHOCKS).fillna('No shock'))
    return out


def before_table(debt):
    """Each sign the year before a country started missing payments vs countries paying normally (Main.ipynb Part 6)."""
    signs = {'reserves_pct_of_debt': 'Cash saved (% of debt)', 'reserves_months_of_imports': 'Cash saved (months of imports)',
             'debt_payments_pct_of_exports': 'Debt payments (% of exports)', 'avg_interest_new_loans_pct': 'Interest on new loans (%)',
             'debt_pct_of_gni': 'Debt (% of GNI)', 'bond_share': 'Bond debt (% of debt)',
             'short_term_debt_pct': 'Debt due within a year (%)', 'gni_growth': 'Economy growth (%)', 'inflation_pct': 'Inflation (%)'}
    normal = (debt['unpaid_pct_of_debt'] < 5) & ~debt['started_missing']
    # Each country's signs one year earlier, on the row of the year itself.
    last_year = debt.groupby('country')[list(signs)].shift(1)
    rows = [{'Sign': name, 'Group': group, 'Typical value': value}
            for col, name in signs.items()
            for group, value in [('Countries about to fall behind', last_year.loc[debt['started_missing'], col].median()),
                                 ('Countries paying on time', debt.loc[normal, col].median())]]
    return pd.DataFrame(rows)


def ghana_table(debt):
    """Ghana vs other lower-middle-income Sub-Saharan countries, 2010+ (Main.ipynb Part 8)."""
    cols = {'debt_pct_of_gni': 'Debt (% of GNI)', 'debt_payments_pct_of_exports': 'Debt payments (% of exports)',
            'unpaid_pct_of_debt': 'Overdue (% of debt)'}
    recent = debt[debt['year'] >= 2010]
    ghana = recent[recent['country'] == 'Ghana'].set_index('year')[list(cols)].assign(Who='Ghana')
    peers = recent[(recent['region'] == 'Sub-Saharan Africa') & (recent['income_group'] == 'Lower middle income')
                   & (recent['country'] != 'Ghana')].groupby('year')[list(cols)].median().assign(Who='Similar countries (median)')
    return pd.concat([ghana, peers]).rename(columns=cols).rename_axis('Year').reset_index()


def charts_table(debt):
    """Main.ipynb's charts, precomputed in one long table: Chart, Year, Label, Part, Value.
    Each Power BI visual filters to one Chart, so the numbers are exactly the notebook's."""
    rows = []

    def add(chart, values, year=None, part=''):
        """Add one row per label. `values`: label -> value (dict or Series). `part`: the colour group in stacked charts."""
        for label, value in values.items():
            rows.append({'Chart': chart, 'Year': year, 'Label': label, 'Part': part, 'Value': value})

    # Intro: debt by income group (High income left out: 0-1 country a year)
    groups = debt[debt['income_group'] != 'High income'].groupby(['year', 'income_group'])['debt_pct_of_gni'].median()
    for (year, group), value in groups.items():
        add('Debt by income group', {group: value}, year)

    # Debt forgiveness 2002-2008
    period = debt[debt['year'].between(2002, 2008)]
    forgiven = -period.groupby('country')['debt_forgiven_usd'].sum() / 1e9
    add('Top 5 debt forgiven 2002–08', forgiven.nlargest(5))
    # Did debt fall more where more was forgiven? One row per country, one column per year.
    ratio = debt.pivot_table(index='country', columns='year', values='debt_pct_of_gni')
    compare = pd.DataFrame({'forgiven': forgiven, 'change': ratio[2008] - ratio[2002]}).dropna()
    big = compare['forgiven'] > 1
    add('Debt change 2002–08 by relief', {'Big relief (over $1bn)': compare.loc[big, 'change'].median(),
                                          'Little or none': compare.loc[~big, 'change'].median()})

    # The last decade (2016-2025)
    decade = debt[debt['year'] >= 2016]
    sums = decade.sum(numeric_only=True)
    add('When is it due? 2016–25', {'Short-term (due within a year)': sums['short_term_debt_usd'] / 1e9,
                                    'Long-term': sums['long_term_debt_usd'] / 1e9})
    add('Who borrowed it? 2016–25', {'Government (public)': sums['public_debt_usd'] / 1e9,
                                     'Companies (private)': sums['private_debt_usd'] / 1e9})
    # Who governments owe, over the whole decade.
    owed = sums[list(LENDERS)].rename(LENDERS) / 1e9
    owed['Other'] = sums['public_debt_usd'] / 1e9 - owed.sum()
    add('Who governments owe 2016–25', owed)

    # Ranked by the average of the yearly percentages, so every year counts the same.
    pct = decade.assign(public_pct=decade['public_debt_usd'] / decade['gni_usd'] * 100,
                        private_pct=decade['private_debt_usd'] / decade['gni_usd'] * 100)
    by_country = pct.groupby('country')
    mean_debt = by_country['debt_pct_of_gni'].mean()
    top10 = mean_debt.nlargest(10)
    add('Top 10 debt 2016–25', top10)
    add('Bottom 10 debt 2016–25', mean_debt.nsmallest(10))
    split = by_country[['public_pct', 'private_pct']].mean().loc[top10.index]
    add('Top 10: who borrowed', split['public_pct'], part='Government (public)')
    add('Top 10: who borrowed', split['private_pct'], part='Companies (private)')
    top_owed = decade[decade['country'].isin(top10.index)].groupby('country')[list(LENDERS) + ['public_debt_usd']].sum()
    # Each lender's share of government debt. 'Other' is what is left, and never below zero.
    mix = top_owed[list(LENDERS)].div(top_owed['public_debt_usd'], axis=0) * 100
    mix['Other'] = (100 - mix.sum(axis=1)).clip(lower=0)
    for col in mix.columns:
        add('Top 10: who governments owe', mix[col], part=LENDERS.get(col, col))
    add('Top 10 government debt 2016–25', by_country['public_pct'].mean().nlargest(10))
    add('Top 10 company debt 2016–25', by_country['private_pct'].mean().nlargest(10))

    by_region = pct.groupby('region')
    add('Debt by region 2016–25', by_region['debt_pct_of_gni'].mean())
    add('Region: who borrowed', by_region['public_pct'].mean(), part='Government (public)')
    add('Region: who borrowed', by_region['private_pct'].mean(), part='Companies (private)')
    add('Region: debt due within a year', by_region['short_term_debt_pct'].mean())

    # Short-term vs long-term debt (Main.ipynb Part 2)
    yearly = debt.groupby('year')[['short_term_debt_usd', 'long_term_debt_usd']].sum()
    for year, row in yearly.iterrows():
        add('Short vs long by year', {'Due within a year': row['short_term_debt_usd'] / 1e9}, year, 'Due within a year')
        add('Short vs long by year', {'Due later': row['long_term_debt_usd'] / 1e9}, year, 'Due later')
    due = decade.groupby('country')[['short_term_debt_usd', 'total_external_debt_usd', 'foreign_reserves_usd']].sum()
    share = (due['short_term_debt_usd'] / due['total_external_debt_usd'] * 100).nlargest(10)
    add('Top 10 short-term debt', share, part='Due within a year')
    add('Top 10 short-term debt', 100 - share, part='Due later')
    # Savings compared with the debt due within a year; ponytail: countries with no savings data are left out
    has_savings = decade.dropna(subset=['foreign_reserves_usd']).groupby('country')[['foreign_reserves_usd', 'short_term_debt_usd']].sum()
    add('Bottom 10 savings vs short-term debt',
        (has_savings['foreign_reserves_usd'] / has_savings['short_term_debt_usd'] * 100).nsmallest(10))

    # Missed payments: first year 2016-2024 each country started, top 10 by overdue share in 2025
    unpaid = debt.pivot_table(index='country', columns='year', values='unpaid_pct_of_debt')
    starters = debt[debt['started_missing'] & debt['year'].between(2016, 2024)].groupby('country')['year'].min()
    top_missing = unpaid.loc[starters.index, 2025].nlargest(10)
    add('Top 10 missing payments: overdue 2025', top_missing)

    # Step 4, one bar per country: savings the year before it started missing payments (first time, 2016-2024)
    # The rows are sorted by year, so first() starts from each country's earliest case. It takes the first value that
    # is not blank in each column, so if that case has no savings figure, a later case supplies it.
    saved = debt.groupby('country')['reserves_pct_of_debt'].shift(1)
    first = debt[debt['started_missing'] & debt['year'].between(2016, 2024)].assign(saved=saved).groupby('country').first()
    first = first.dropna(subset=['saved'])
    labels = first['country_code'].index + ' (fell behind ' + first['year'].astype(int).astype(str) + ')'
    add('Step 4 savings before falling behind', dict(zip(labels, first['saved'])), part='Savings the year before falling behind')
    normal = debt.loc[(debt['unpaid_pct_of_debt'] < 5) & ~debt['started_missing'], 'reserves_pct_of_debt'].median()
    add('Step 4 savings before falling behind', {'Typical country paying on time': normal}, part='Typical country paying on time')
    for year in range(2016, 2026):
        add('Top 10 missing payments: overdue over time', unpaid.loc[top_missing.index, year], year)

    # Export burden and cash, 2023-2025 average
    recent = debt[debt['year'].between(2023, 2025)].groupby('country')
    add('Top 10 export burden 2023–25', recent['debt_payments_pct_of_exports'].mean().nlargest(10))
    add('Bottom 10 reserves 2023–25', recent['reserves_pct_of_debt'].mean().nsmallest(10))

    # Diagnostic: Ghana next to well-known peers, 2023-2025 average
    peers = recent[['debt_pct_of_gni', 'debt_payments_pct_of_exports', 'unpaid_pct_of_debt']].mean().loc[
        ['Ghana', "Cote d'Ivoire", 'Nigeria', 'Kenya', 'Senegal', 'Zambia']]
    for col, name in {'debt_pct_of_gni': 'Debt size (% of GNI)', 'debt_payments_pct_of_exports': '% of exports spent on debt',
                      'unpaid_pct_of_debt': '% of debt overdue'}.items():
        add('Ghana and peers 2023–25', peers[col], part=name)

    # Main.ipynb Part 9 as grouped bars: countries grouped by one thing, typical (median) value of another, 2016-2025.
    # ponytail: each pattern rises or falls steadily, so sorting bars by value keeps the groups in order.
    per_country = debt[debt['year'] >= 2016].groupby('country')
    totals = per_country[['bond_debt_usd', 'total_external_debt_usd']].sum()
    avg = per_country[['avg_interest_new_loans_pct', 'debt_payments_pct_of_exports', 'debt_pct_of_gni', 'reserves_pct_of_debt']].mean()
    avg['bond'] = totals['bond_debt_usd'] / totals['total_external_debt_usd'] * 100
    for chart, by, bins, labels, value in [
            ('Interest by bond share', 'bond', [-1, 5, 20, 35, 101], ['Under 5%', '5–20%', '20–35%', 'Over 35%'], 'avg_interest_new_loans_pct'),
            ('Export burden by interest', 'avg_interest_new_loans_pct', [-1, 1, 2, 3, 4, 100],
             ['Under 1%', '1–2%', '2–3%', '3–4%', 'Over 4%'], 'debt_payments_pct_of_exports'),
            ('Savings by debt level', 'debt_pct_of_gni', [0, 30, 50, 70, 100, 10000],
             ['Under 30%', '30–50%', '50–70%', '70–100%', 'Over 100%'], 'reserves_pct_of_debt')]:
        add(chart, avg.groupby(pd.cut(avg[by], bins, labels=labels), observed=True)[value].median())

    # Headline numbers for the dashboard's card row (Chart = 'KPI', Label = card name)
    by_year = debt.groupby('year')
    add('KPI', {
        'Total debt 2025 ($tn)': debt.loc[debt['year'] == 2025, 'total_external_debt_usd'].sum() / 1e12,
        'Typical debt 2025 (% of GNI)': by_year['debt_pct_of_gni'].median()[2025],
        'Debt forgiven 2005–06 ($bn)': -debt.loc[debt['year'].isin([2005, 2006]), 'debt_forgiven_usd'].sum() / 1e9,
        'Countries spending 15%+ of exports on debt (2025)': (debt.loc[debt['year'] == 2025, 'debt_payments_pct_of_exports'] > 15).sum(),
        'Owed to bond investors (% of government debt)': owed['Bonds (investors)'] / owed.sum() * 100,
        'Long-term debt (%)': sums['long_term_debt_usd'] / (sums['short_term_debt_usd'] + sums['long_term_debt_usd']) * 100,
        'Borrowed by governments (%)': sums['public_debt_usd'] / (sums['public_debt_usd'] + sums['private_debt_usd']) * 100,
        'Countries with debt over 100% of GNI': (mean_debt > 100).sum(),
        'Countries that started missing payments (2016–24)': len(starters),
        'Debt overdue, 2025 ($bn)': debt.loc[debt['year'] == 2025, 'unpaid_usd'].sum() / 1e9,
        'Cash before falling behind (% of debt)': before_table(debt).set_index(['Sign', 'Group']).loc[
            ('Cash saved (% of debt)', 'Countries about to fall behind'), 'Typical value'],
        'Cash when paying normally (% of debt)': before_table(debt).set_index(['Sign', 'Group']).loc[
            ('Cash saved (% of debt)', 'Countries paying on time'), 'Typical value'],
    })

    out = pd.DataFrame(rows)
    out['Year'] = out['Year'].astype('Int64')
    return out


def countries_table(debt, home=HERE):
    """One row per country: the newest watchlist, warning flags, and averages from 2016 on."""
    latest = home / 'datasets/watchlist_latest.csv'   # written by update_monthly.py
    watch = add_lookups(pd.read_csv(latest if latest.exists() else home / 'datasets/watchlist_2026.csv'), home)
    watch['Missed-payment warning'] = (watch['Level (by 2027)'] == 'High (warning)').astype(int)
    watch['Reserves warning'] = (watch['Reserves risk 2026'] >= SIDE_CUTOFF).astype(int)
    watch['Payments warning'] = (watch['Payments risk 2026'] >= SIDE_CUTOFF).astype(int)
    watch['Warnings (of 3)'] = watch[['Missed-payment warning', 'Reserves warning', 'Payments warning']].sum(axis=1)
    watch['Level order'] = watch['Level (by 2027)'].map(   # Power BI "Sort by column" for Level
        {'High (warning)': 1, 'Medium': 2, 'Low': 3, 'Already behind (5%+ overdue)': 4})

    # 2016–2025 averages per country (Main.ipynb Part 9: who you borrow from)
    decade = debt[debt['year'] >= 2016].groupby('country_code')
    totals = decade[['bond_debt_usd', 'multilateral_debt_usd', 'total_external_debt_usd']].sum()
    avg = pd.DataFrame({
        '2016–25 bond share (%)': totals['bond_debt_usd'] / totals['total_external_debt_usd'] * 100,
        '2016–25 development-lender share (%)': totals['multilateral_debt_usd'] / totals['total_external_debt_usd'] * 100,
        '2016–25 interest on new loans (%)': decade['avg_interest_new_loans_pct'].mean(),
        '2016–25 debt payments (% of exports)': decade['debt_payments_pct_of_exports'].mean(),
        '2016–25 debt (% of GNI)': decade['debt_pct_of_gni'].mean(),
        '2016–25 reserves (% of debt)': decade['reserves_pct_of_debt'].mean(),
    })
    watch = watch.merge(avg, left_on='country_code', right_index=True, how='left')
    return watch.rename(columns={'country': 'Country', 'region': 'Region', 'income_group': 'Income group (2025)',
                                 'reserves_months_of_imports': 'Reserves (months of imports)', **FEATURES})


def accuracy_table(home=HERE):
    """How good each warning was on years the model had not seen. The cash warnings have one test period, not five."""
    backtest = pd.read_csv(home / 'datasets/model_backtest.csv').assign(Warning='Missed payments (by 2027)')
    side = joblib.load(home / 'models/side_warnings.joblib')
    side_rows = pd.DataFrame([{'Warning': s['name'], 'Predict years': '2016–2024 (test)', 'AUC': round(s['auc'], 2),
                               'AUC, countries fine this year': round(s['auc_new'], 2)} for s in side.values()])
    return pd.concat([backtest, side_rows], ignore_index=True)[
        ['Warning', 'Predict years', 'AUC', 'AUC, countries fine this year',
         'Fell behind', 'Caught', 'False alarms', 'Warnings right (%)']]


def main(home=HERE):
    """Write the workbook. `home`: the folder with datasets/ and models/ (the monthly refresh passes its staging copy)."""
    debt = load_history(home)
    # Sheet names are part of the Power BI model: renaming one breaks the refresh there.
    sheets = {
        'Countries': countries_table(debt, home),
        'History': history_table(debt),
        'Lenders': lenders_table(debt),
        'Yearly': yearly_table(debt),
        'Before falling behind': before_table(debt),
        'Ghana vs peers': ghana_table(debt),
        'Accuracy': accuracy_table(home),
        'Behind rates': pd.read_csv(home / 'datasets/behind_rates.csv'),
        'Charts': charts_table(debt),
    }
    out = home / 'datasets/powerbi_data.xlsx'
    with pd.ExcelWriter(out) as xl:
        for name, table in sheets.items():
            table.round(2).to_excel(xl, sheet_name=name, index=False)
    print(f"Wrote {out.name}: " + ', '.join(f'{n} ({len(t)})' for n, t in sheets.items()))


if __name__ == '__main__':
    main()
