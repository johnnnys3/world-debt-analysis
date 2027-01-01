"""Retraining: debt_cleaned + the five extra indicators -> the watchlist, the backtest, the behind rates and the models.

Uses today's files in datasets/, and copies of them with one thing broken. Never the snapshots:
the World Bank has revised that data, so it does not give the current files.
"""
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

from pipeline import checks, cleaning, retraining

CAPSTONE = Path(__file__).parent.parent / 'capstone'
DATASETS = CAPSTONE / 'datasets'
ONE_YEAR, TWO_YEARS = 'missed_payments_1_year.joblib', 'missed_payments_2_years.joblib'
QUICK, SIDE = 'missed_payments_quick.joblib', 'side_warnings.joblib'


# Read once, because cleaning and training are slow. A test that breaks a table makes its own copy.
@pytest.fixture(scope='module')
def debt():
    return cleaning.clean(DATASETS / 'Developing_Countries_WB_Debt_2000_2026.csv', DATASETS / 'OGHIST_2026_10_08.xlsx')


@pytest.fixture(scope='module')
def extra():
    return pd.read_csv(DATASETS / 'world_bank_extra.csv')


@pytest.fixture(scope='module')
def result(debt, extra):
    """.datasets and .models: file name -> what goes in that file."""
    return retraining.retrain(debt, extra)


def as_file(table):
    """The table as it would be saved, to compare two trainings on one computer byte for byte."""
    return table.to_csv(index=False).encode()


# Scores may differ this much from the published ones, in points out of 100. The same training gives slightly other
# decimals on another kind of processor: up to 0.6 points between a Mac with an Apple chip and GitHub's computers.
CLOSE = 1.0


# --- requirement 5: the published method ---

def test_todays_files_give_the_current_watchlist(result):
    """Everything that is not a score must be exactly what was published."""
    new, old = result.datasets['watchlist_2026.csv'], pd.read_csv(DATASETS / 'watchlist_2026.csv')
    scores = [c for c in old if c.startswith(('Risk', 'Reserves risk', 'Payments risk'))]
    assert len(scores) == 4
    depends_on_scores = ['Level (by 2027)', 'Past hit rate (%)']
    exact = old.columns.drop(scores + depends_on_scores)
    assert list(new.columns) == list(old.columns)
    pd.testing.assert_frame_equal(new[exact], old[exact], check_dtype=False, rtol=1e-9)
    pd.testing.assert_frame_equal(new[scores], old[scores], check_exact=False, rtol=0, atol=CLOSE)
    # The level must fit the new score. That also covers a country right on the line, which may land on the other side.
    scored = new['Risk by 2027'].notna()
    fits = pd.cut(new.loc[scored, 'Risk by 2027'], [0, 25, 50, 101], right=False, labels=['Low', 'Medium', 'High (warning)'])
    assert new.loc[scored, 'Level (by 2027)'].tolist() == fits.tolist()
    assert set(new.loc[~scored, 'Level (by 2027)']) == {'Already behind (5%+ overdue)'}
    same = new['Level (by 2027)'] == old['Level (by 2027)']
    np.testing.assert_allclose(new.loc[same, 'Past hit rate (%)'], old.loc[same, 'Past hit rate (%)'], rtol=0, atol=2)


def test_todays_files_give_the_current_backtest(result):
    new, old = result.datasets['model_backtest.csv'], pd.read_csv(DATASETS / 'model_backtest.csv')
    exact = ['Predict years', 'Fell behind']
    assert new[exact].values.tolist() == old[exact].values.tolist()
    # One country on the line makes a difference: 2010-2012 has 9 false alarms on an Apple chip and 10 on an Intel one.
    for column, close in {'Caught': 1, 'False alarms': 1, 'Warnings right (%)': 5, 'AUC': 0.011}.items():
        np.testing.assert_allclose(new[column], old[column], rtol=0, atol=close, err_msg=column)


def test_todays_files_give_the_current_behind_rates(result):
    new, old = result.datasets['behind_rates.csv'], pd.read_csv(DATASETS / 'behind_rates.csv')
    assert list(new.columns) == list(old.columns)
    assert new.astype(str).values.tolist() == old.astype(str).values.tolist()   # only counted, so exact everywhere


def saved(name):
    """A model as it is published now."""
    return joblib.load(CAPSTONE / 'models' / name)


def test_retrained_models_score_like_the_saved_ones(result):
    """The app and the monthly refresh load these files, so what is inside must keep its shape too."""
    watch = pd.read_csv(DATASETS / 'watchlist_2026.csv')

    def same_scores(new, old):
        """Model files cannot be compared directly, so compare what they predict for all countries."""
        signs = watch[list(old.feature_names_in_)]
        np.testing.assert_allclose(new.predict_proba(signs), old.predict_proba(signs), rtol=0, atol=CLOSE / 100)

    assert set(result.models) == {ONE_YEAR, TWO_YEARS, QUICK, SIDE}
    for name in (ONE_YEAR, TWO_YEARS):
        same_scores(result.models[name], saved(name))

    quick, old_quick = result.models[QUICK], saved(QUICK)
    same_scores(quick['model'], old_quick['model'])
    assert (quick['features'], quick['cutoff']) == (old_quick['features'], old_quick['cutoff'])

    side, old_side = result.models[SIDE], saved(SIDE)
    assert list(side) == list(old_side)
    for column, old in old_side.items():
        same_scores(side[column]['model'], old['model'])
        assert list(side[column]) == list(old)
        assert (side[column]['features'], side[column]['name']) == (old['features'], old['name'])
        assert side[column]['auc'] == pytest.approx(old['auc'], abs=0.01)
        assert side[column]['auc_new'] == pytest.approx(old['auc_new'], abs=0.01)


def test_the_warning_cutoff_travels_with_the_2_year_model(result):
    """The monthly refresh needs it. Kept on the model, the two can never come from different rebuilds."""
    assert result.models[TWO_YEARS].warning_cutoff == 0.5


def test_the_rates_travel_with_the_2_year_model(result):
    """The app compares warnings with the average country, so both numbers must come from the same rebuild."""
    model, watch = result.models[TWO_YEARS], result.datasets['watchlist_2026.csv']
    assert round(model.base_rate, 1) == 8.5   # what app.py has written in today
    assert set(model.past_hit_rates) == {'Low', 'Medium', 'High (warning)'}
    shown = watch.dropna(subset='Past hit rate (%)')
    assert (shown['Level (by 2027)'].map(model.past_hit_rates) == shown['Past hit rate (%)']).all()


def test_a_different_cutoff_reaches_every_output(result, debt, extra, monkeypatch):
    """Today's cut-off is also the old fixed value, so only another one shows that nothing is written in."""
    monkeypatch.setattr(retraining, 'choose_cutoff', lambda *args, **kwargs: 0.3)
    new = retraining.retrain(debt, extra)
    assert new.models[TWO_YEARS].warning_cutoff == 0.3
    watch = new.datasets['watchlist_2026.csv'].dropna(subset='Risk by 2027')
    risk, level = watch['Risk by 2027'], watch['Level (by 2027)']
    assert ((level == 'High (warning)') == (risk >= 30)).all()
    assert ((level == 'Low') == (risk < 15)).all()
    caught = [r.datasets['model_backtest.csv']['Caught'].sum() for r in (new, result)]
    assert caught[0] > caught[1]   # a lower bar catches more


def test_a_score_on_the_line_gets_the_higher_level():
    """As in the backtest and the monthly refresh, so a refresh cannot change a level without a new score."""
    levels = retraining.levels(pd.Series([0, 0.149, 0.15, 0.299, 0.3, 1]), cutoff=0.3)
    assert list(levels) == ['Low', 'Low', 'Medium', 'Medium', 'High (warning)', 'High (warning)']


# --- requirement 9: the same data gives the same result ---

def test_the_order_of_the_rows_does_not_matter(result, debt, extra):
    """The forests pick their samples by row, so unsorted data would give other scores."""
    again = retraining.retrain(debt.sample(frac=1, random_state=1), extra.sample(frac=1, random_state=1))
    for name, table in result.datasets.items():
        assert as_file(again.datasets[name]) == as_file(table), name


# --- requirement 8: a new data year can be built and held ---

def test_a_new_data_year_is_scored(result, debt, extra):
    """The notebook has 2025 written in. Here 2026 is a copy of 2025, so nothing changed since the year before."""
    def add_2026(table):
        return pd.concat([table, table[table.year == 2025].assign(year=2026)])

    new = retraining.retrain(add_2026(debt), add_2026(extra)).datasets
    watch, today = new['watchlist_2026.csv'], result.datasets['watchlist_2026.csv']
    assert len(watch) == 120
    assert (watch.unpaid_change_1y.dropna() == 0).all()   # 2026 against 2025, not 2025 against 2024
    assert list(watch.columns) == list(today.columns)     # the names stay: the dashboards read them
    assert new['model_backtest.csv']['Predict years'].iloc[-1] == '2022–2024'   # one more year has a known answer


# --- requirement 6: stop on bad data ---

def country_missing(extra):
    """Ghana is gone."""
    return extra[extra.country_code != 'GHA']


def year_missing(extra):
    """The data year is gone for every country."""
    return extra[extra.year != 2025]


def row_twice(extra):
    """Would give Ghana two rows for 2010, and count it twice in the training."""
    return pd.concat([extra, extra[(extra.country_code == 'GHA') & (extra.year == 2010)]])


@pytest.mark.parametrize('fault, message', [(country_missing, 'GHA'), (year_missing, '2025'), (row_twice, 'GHA')])
def test_bad_extra_indicators_stop_the_run(debt, extra, fault, message):
    with pytest.raises(checks.CheckFailed, match=message):
        retraining.retrain(debt, fault(extra))


def test_a_model_that_cannot_predict_stops_the_run(debt, extra):
    """Overdue amounts dealt out at random: nothing is left to learn, so the backtest must fail its limit."""
    unpaid = ['unpaid_principal_usd', 'unpaid_interest_usd']
    broken = debt.copy()
    broken[unpaid] = debt[unpaid].sample(frac=1, random_state=1).to_numpy()
    with pytest.raises(checks.CheckFailed, match='AUC'):
        retraining.retrain(broken, extra)


def test_a_blank_overdue_amount_in_the_data_year_stops_the_run(debt, extra):
    """Without a check, Kenya would get no score and the label "Already behind"."""
    broken = debt.copy()
    broken.loc[(broken.country_code == 'KEN') & (broken.year == 2025), 'unpaid_interest_usd'] = np.nan
    with pytest.raises(checks.CheckFailed, match='KEN'):
        retraining.retrain(broken, extra)


def test_a_test_period_without_cases_stops_the_run(debt, extra):
    """Its AUC is blank, and an average skips blanks. Here the overdue amounts arrive as zeros from 2022."""
    broken = debt.copy()
    broken.loc[broken.year >= 2022, ['unpaid_principal_usd', 'unpaid_interest_usd']] = 0
    with pytest.raises(checks.CheckFailed, match='2022'):
        retraining.retrain(broken, extra)


def test_a_country_without_a_row_in_the_data_year_stops_the_run(debt, extra):
    """Without a check, Kenya would silently drop out of the watchlist."""
    with pytest.raises(checks.CheckFailed, match='KEN'):
        retraining.retrain(debt[(debt.country_code != 'KEN') | (debt.year < 2025)], extra)


def test_the_auc_limit_is_checked_before_rounding(debt, extra, monkeypatch):
    """0.796 is under the limit of 0.80, even though the table would show it as 0.80."""
    monkeypatch.setattr(retraining, 'roc_auc_score', lambda *args: 0.796)   # shown as 0.80
    with pytest.raises(checks.CheckFailed, match='0.796'):
        retraining.retrain(debt, extra)
