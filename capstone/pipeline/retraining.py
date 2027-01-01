"""Refit the published models and rebuild the watchlist. The same method as notebooks/Prediction.ipynb.

    result = retrain(debt, extra)   # debt: from cleaning.clean, extra: the five extra indicators
    result.datasets, result.models  # file name -> table or model

The model and its settings stay as published, so years can be compared. Only the warning cut-offs are
chosen again, with the notebook's rule. It saves nothing: publishing the result is up to the caller.
"""
from typing import NamedTuple

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import (ExtraTreesClassifier, HistGradientBoostingClassifier, RandomForestClassifier,
                              VotingClassifier)
from sklearn.impute import SimpleImputer
from sklearn.metrics import f1_score, roc_auc_score
from sklearn.pipeline import make_pipeline

from . import settings
from .checks import require

KEYS = ['country_code', 'year']
# The 21 warning signs. The order matters: the models expect their columns in it.
SIGNS = ['reserves_pct_of_debt', 'unpaid_pct_of_debt', 'debt_pct_of_gni', 'debt_payments_pct_of_exports',
         'short_term_debt_pct', 'avg_interest_new_loans_pct', 'bond_share', 'low_interest_debt_pct',
         'gni_growth', 'exports_growth', 'reserves_change_2y', 'unpaid_change_1y', 'debt_change_2y',
         'interest_change_1y', 'worst_overdue_past_5y', 'fell_behind_before', 'inflation_pct',
         'current_account_pct_gdp', 'real_gdp_growth_pct', 'political_stability', 'budget_balance_pct_gdp']
# The 6 numbers that the app's Quick check asks for.
QUICK_SIGNS = ['unpaid_pct_of_debt', 'unpaid_change_1y', 'fell_behind_before',
               'reserves_pct_of_debt', 'debt_pct_of_gni', 'avg_interest_new_loans_pct']
# The two questions, as the names of their answer columns (1 = yes).
ONE_YEAR, TWO_YEARS = 'falls_behind_next_year', 'falls_behind_within_2_years'

BEHIND = 5             # % overdue: from here a country is already behind, and gets no score
LAST_LEARN_YEAR = 2015   # the notebook tests on 2016 and later
BACKTEST = [2009, 2012, 2015, 2018, 2021]   # learn up to this year, predict the next three
# The candidates: 0.10, 0.15, and so on up to 0.70.
CUTOFFS = np.round(np.arange(0.10, 0.71, 0.05), 2)
LEVELS = ['Low', 'Medium', 'High (warning)']   # Medium starts at half the cut-off

# Watchlist column: the sign it is about, what counts as trouble next year, and its name on the dashboards.
SIDE_WARNINGS = {
    'Reserves risk 2026': ('reserves_months_of_imports', lambda s: s < 3, 'Reserves under 3 months of imports'),
    'Payments risk 2026': ('debt_payments_pct_of_exports', lambda s: s > 20, 'Debt payments over 20% of exports'),
}


class Result(NamedTuple):
    """What a retrain gives back: file name -> table, and file name -> model."""
    datasets: dict
    models: dict


def trees(min_cases):
    """Random forest + extra trees. min_cases: how many past cases each decision must rest on."""
    forest = RandomForestClassifier(n_estimators=300, class_weight='balanced_subsample',
                                    min_samples_leaf=min_cases, random_state=42)
    extra = ExtraTreesClassifier(n_estimators=300, class_weight='balanced',
                                 min_samples_leaf=min_cases, random_state=42)
    return VotingClassifier([('random_forest', make_pipeline(SimpleImputer(strategy='median'), forest)),
                             ('extra_trees', make_pipeline(SimpleImputer(strategy='median'), extra))], voting='soft')


MODEL, QUICK_MODEL = trees(5), trees(20)   # 20: smoother answers when someone types the numbers in
SIDE_MODEL = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, random_state=0)


def fit(model, data, signs, target):
    """A newly trained copy. The model passed in stays untrained, so it can be used again."""
    return clone(model).fit(data[signs], data[target])


def risk(model, data, signs):
    """The score of each row, from 0 to 1. Column 1 is the answer 'yes'."""
    return model.predict_proba(data[signs])[:, 1]


def add_signs(debt, extra):
    """One row per country and year, with the 21 warning signs and what happened in the next two years."""
    twice = extra.loc[extra.duplicated(KEYS), 'country_code']
    require(twice.empty, f'The extra indicators have the same country and year twice: {sorted(set(twice))}')
    gone = pd.MultiIndex.from_frame(debt[KEYS]).difference(pd.MultiIndex.from_frame(extra[KEYS]))
    require(gone.empty, f'The extra indicators have no row for {len(gone)} countries and years, such as {list(gone[:3])}')
    # Sorted, because the changes below need the years in order, and the forests pick their samples by row.
    df = debt.merge(extra, on=KEYS, how='left', validate='one_to_one').sort_values(['country', 'year'])

    def by_country(column):
        """Changes must stay within a country. Grouped again each time, because the columns are added one by one."""
        return df.groupby('country')[column]

    df['unpaid_pct_of_debt'] = (df['unpaid_principal_usd'] + df['unpaid_interest_usd']) / df['total_external_debt_usd'] * 100
    df['bond_share'] = df['bond_debt_usd'] / df['total_external_debt_usd'] * 100
    df['gni_growth'] = by_country('gni_usd').pct_change() * 100
    df['exports_growth'] = by_country('exports_usd').pct_change() * 100
    df['reserves_change_2y'] = by_country('foreign_reserves_usd').pct_change(2) * 100
    df['unpaid_change_1y'] = by_country('unpaid_pct_of_debt').diff()
    df['debt_change_2y'] = by_country('debt_pct_of_gni').diff(2)
    df['interest_change_1y'] = by_country('interest_payments_usd').pct_change() * 100
    df['worst_overdue_past_5y'] = by_country('unpaid_pct_of_debt').transform(
        lambda s: s.shift(1).rolling(5, min_periods=1).max())   # not counting this year
    df['fell_behind_before'] = (df['unpaid_change_1y'] >= 1).astype(int).groupby(df['country']).cummax()
    df = df.replace([np.inf, -np.inf], np.nan)   # a growth rate from zero

    # The answers: did the overdue share rise by 1 point or more?
    df['unpaid_next_year'] = by_country('unpaid_pct_of_debt').shift(-1)
    df['unpaid_in_2_years'] = by_country('unpaid_pct_of_debt').shift(-2)
    worst = df[['unpaid_next_year', 'unpaid_in_2_years']].max(axis=1)
    df[ONE_YEAR] = (df['unpaid_next_year'] - df['unpaid_pct_of_debt'] >= 1).astype(int)
    df[TWO_YEARS] = (worst - df['unpaid_pct_of_debt'] >= 1).astype(int)
    return df


def rolling_check(model, data, last_years, signs, target, gap=0):
    """Learn up to each year, then score the next three. One table per period.

    gap: years to leave out because their answer was not known yet (1 for the 2-year question).
    """
    for last in last_years:
        check = data[data['year'].between(last + 1, last + 3)]
        learned = fit(model, data[data['year'] <= last - gap], signs, target)
        yield check.assign(risk=risk(learned, check, signs))


def choose_cutoff(model, data, last_years, signs, target, gap=0):
    """The cut-off with the best F1, judged on the learning years only."""
    checks = pd.concat(rolling_check(model, data, last_years, signs, target, gap))
    return float(pd.Series({c: f1_score(checks[target], checks['risk'] >= c) for c in CUTOFFS}).idxmax())


def backtest(data, cutoff):
    """One row per test period of the 2-year question."""
    rows = []
    for check in rolling_check(MODEL, data, BACKTEST, SIGNS, TWO_YEARS, gap=1):
        warned, behind = check['risk'] >= cutoff, check[TWO_YEARS] == 1
        caught = (warned & behind).sum()
        rows.append({'Predict years': f"{check['year'].min()}–{check['year'].max()}",
                     'Fell behind': int(behind.sum()),
                     'Caught': int(caught),
                     'False alarms': int((warned & ~behind).sum()),
                     'Warnings right (%)': round(100 * caught / max(warned.sum(), 1)),
                     'AUC': roc_auc_score(check[TWO_YEARS], check['risk'])})
    table = pd.DataFrame(rows)
    empty = list(table.loc[table['AUC'].isna(), 'Predict years'])
    require(not empty, f'The backtest has no AUC for {empty}: nobody fell behind, or everybody did')
    auc = table['AUC'].mean()
    require(auc >= settings.MIN_BACKTEST_AUC,
            f'The average backtest AUC is {auc:.3f}; the limit is {settings.MIN_BACKTEST_AUC}')
    return table.round({'AUC': 2})   # after the check, or 0.796 would pass as 0.80


def levels(scores, cutoff):
    """scores: 0 to 1. A score on the line gets the higher level, as in the monthly refresh."""
    return pd.cut(scores, bins=[0, cutoff / 2, cutoff, np.inf], labels=LEVELS, right=False)


def past_hit_rates(data, cutoff):
    """How often countries at each level really fell behind within 2 years, in the test years."""
    learn = data[data['year'] < LAST_LEARN_YEAR]   # the answer for 2015 depends on the test years
    test = data[data['year'] > LAST_LEARN_YEAR]
    level = levels(pd.Series(risk(fit(MODEL, learn, SIGNS, TWO_YEARS), test, SIGNS), index=test.index), cutoff)
    return (test.groupby(level, observed=True)[TWO_YEARS].mean() * 100).round(0)


def side_warnings(df):
    """The two cash warnings: watchlist column -> the model and what the dashboards show about it."""
    saved = {}
    for column, (sign, in_trouble, name) in SIDE_WARNINGS.items():
        # The 21 signs plus this warning's own number, without repeating it if it is already one of them.
        signs = list(dict.fromkeys(SIGNS + [sign]))
        next_year = df.groupby('country')[sign].shift(-1)
        data = df[next_year.notna() & df[sign].notna()].assign(y=in_trouble(next_year).astype(int))
        learn, test = data[data['year'] <= LAST_LEARN_YEAR], data[data['year'] > LAST_LEARN_YEAR]
        test = test.assign(risk=risk(fit(SIDE_MODEL, learn, signs, 'y'), test, signs))
        new = test[~in_trouble(test[sign])]   # fine this year
        saved[column] = {'model': fit(SIDE_MODEL, data, signs, 'y'), 'features': signs, 'name': name,
                         'auc': roc_auc_score(test['y'], test['risk']),
                         'auc_new': roc_auc_score(new['y'], new['risk'])}
    return saved


def behind_rates(df):
    """What happened to countries that were already behind, by how much was overdue and whether it had risen."""
    behind = df[(df['unpaid_pct_of_debt'] >= BEHIND) & df['unpaid_in_2_years'].notna()]
    behind = behind.assign(
        band=pd.cut(behind['unpaid_pct_of_debt'], [BEHIND, 10, 20, np.inf], right=False, labels=['5–10%', '10–20%', '20%+']),
        trend=np.where(behind['unpaid_change_1y'] >= 1, 'Rose 1+ point', 'Flat or falling'),
        still_behind=behind['unpaid_in_2_years'] >= BEHIND)
    groups = behind.groupby(['band', 'trend'], observed=True)
    return pd.DataFrame({'Past cases': groups.size(),
                         'Still behind 2 yrs later (%)': (groups['still_behind'].mean() * 100).round(0),
                         'Got worse (%)': (groups[TWO_YEARS].mean() * 100).round(0)}).reset_index()


def watchlist(df, model_1y, model_2y, hit_rates, side):
    """One row per country: its signs in the data year and its scores. The column names stay as published."""
    now = df[df['year'] == df['year'].max()].set_index('country')
    watch = now[['country_code', 'region', 'income_group'] + SIGNS].copy()
    watch.insert(3, 'Overdue now (%)', now['unpaid_pct_of_debt'])
    scored = now[now['unpaid_pct_of_debt'] < BEHIND]
    watch['Risk 2026'] = pd.Series(risk(model_1y, scored, SIGNS) * 100, index=scored.index)
    watch['Risk by 2027'] = pd.Series(risk(model_2y, scored, SIGNS) * 100, index=scored.index)
    level = levels(watch['Risk by 2027'] / 100, model_2y.warning_cutoff)
    watch['Level (by 2027)'] = level.astype(object).where(level.notna(), 'Already behind (5%+ overdue)')
    watch['Past hit rate (%)'] = level.map(hit_rates).astype(float)
    for column, warning in side.items():   # all countries, also those already behind
        watch[column] = risk(warning['model'], now, warning['features']) * 100
    watch['reserves_months_of_imports'] = now['reserves_months_of_imports']   # needed for the monthly refresh
    return watch.reset_index()


def retrain(debt, extra):
    """The whole step: signs, cut-offs, backtest, final models and the watchlist."""
    df = add_signs(debt, extra)
    now = df[df['year'] == df['year'].max()]
    gone = sorted(set(df['country_code']) - set(now['country_code']))
    require(not gone, f'No row in the data year for {gone}')
    # A blank share would be shown as "Already behind".
    blank = now.loc[now['unpaid_pct_of_debt'].isna(), 'country_code']
    require(blank.empty, f'No overdue share in the data year for {sorted(blank)}')
    # Learn only from countries that were not yet behind, in years where we know what happened next.
    on_time = df[df['unpaid_pct_of_debt'] < BEHIND]
    data_1y = on_time[on_time['unpaid_next_year'].notna()]
    data_2y = on_time[on_time['unpaid_in_2_years'].notna()]

    cutoff = choose_cutoff(MODEL, data_2y[data_2y['year'] < LAST_LEARN_YEAR], [2005, 2008, 2011], SIGNS, TWO_YEARS, gap=1)
    periods = backtest(data_2y, cutoff)   # first, because it stops the run when the model cannot predict
    quick_cutoff = choose_cutoff(QUICK_MODEL, data_1y[data_1y['year'] <= LAST_LEARN_YEAR], [2006, 2009, 2012],
                                 QUICK_SIGNS, ONE_YEAR)

    # The final models learn from every year.
    model_1y, model_2y = fit(MODEL, data_1y, SIGNS, ONE_YEAR), fit(MODEL, data_2y, SIGNS, TWO_YEARS)
    # Saved with the model, for the monthly refresh and the app.
    model_2y.warning_cutoff = cutoff
    model_2y.past_hit_rates = {str(level): float(rate) for level, rate in past_hit_rates(data_2y, cutoff).items()}
    model_2y.base_rate = float(data_2y.loc[data_2y['year'] > LAST_LEARN_YEAR, TWO_YEARS].mean() * 100)
    side = side_warnings(df)
    return Result(
        datasets={'watchlist_2026.csv': watchlist(df, model_1y, model_2y, model_2y.past_hit_rates, side),
                  'model_backtest.csv': periods,
                  'behind_rates.csv': behind_rates(df)},
        models={'missed_payments_1_year.joblib': model_1y,
                'missed_payments_2_years.joblib': model_2y,
                'missed_payments_quick.joblib': {'model': fit(QUICK_MODEL, data_1y, QUICK_SIGNS, ONE_YEAR),
                                                 'features': QUICK_SIGNS, 'cutoff': quick_cutoff},
                'side_warnings.joblib': side})
