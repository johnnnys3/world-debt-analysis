"""Yearly rebuild: snapshots -> clean and retrain in staging -> check -> publish a revision, hold a new data year.

The snapshots here are made from today's files in datasets/, with one thing changed. Never the real ones in
capstone/snapshots/: the World Bank has revised that data. Training is slow, so only the tests that need it train.
"""
import io
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import joblib
import numpy as np
import openpyxl
import pandas as pd
import pytest

from pipeline import checks, monthly, publish, rebuild, retraining, yearly

CAPSTONE = Path(__file__).parent.parent / 'capstone'
IDS, EXTRA = 'datasets/Developing_Countries_WB_Debt_2000_2026.csv', 'datasets/world_bank_extra.csv'
OGHIST = 'datasets/OGHIST_2026_10_08.xlsx'
# Everything that must change together. The raw files too: export_powerbi reads the extra indicators from there.
PUBLISHED = {IDS, EXTRA, OGHIST, 'datasets/debt_cleaned.csv', 'datasets/watchlist_2026.csv',
             'datasets/model_backtest.csv', 'datasets/behind_rates.csv',
             'datasets/watchlist_latest.csv', 'datasets/powerbi_data.xlsx',
             'models/missed_payments_1_year.joblib', 'models/missed_payments_2_years.joblib',
             'models/missed_payments_quick.joblib', 'models/side_warnings.joblib'}
BUDGET = 'budget_balance_pct_gdp'


# --- a throwaway project with its own snapshots ---

@pytest.fixture(scope='module')
def ids():
    return pd.read_csv(CAPSTONE / IDS)


@pytest.fixture(scope='module')
def extra(ids):
    """As the yearly download saves it: only our 120 countries."""
    table = pd.read_csv(CAPSTONE / EXTRA)
    return table[table.country_code.isin(ids.ISO_Code) & (table.year <= 2025)].reset_index(drop=True)


def snapshot(home, day, **sources):
    """Save one snapshot per source given, named like the real ones."""
    for source, content in sources.items():
        content = content.to_csv(index=False).encode() if isinstance(content, pd.DataFrame) else content
        path = home / 'snapshots' / source / f'202612{day:02}T000000Z{yearly.SUFFIX[source]}'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


@pytest.fixture
def home(tmp_path, ids, extra):
    """The live files, and a first set of snapshots that the last rebuild already used."""
    live = tmp_path / 'capstone'
    for folder in ('datasets', 'models'):
        shutil.copytree(CAPSTONE / folder, live / folder)
    snapshot(live, 1, ids=ids, extra=extra, oghist=(CAPSTONE / OGHIST).read_bytes())
    yearly.mark_rebuilt(live, yearly.latest(live))
    return live


@pytest.fixture
def staging(tmp_path):
    return tmp_path / 'staging'


@pytest.fixture
def no_training(monkeypatch):
    """Skip the slow part: hand back today's watchlist and models. `.extra` is what the training was given."""
    def fake(debt, extra):
        fake.extra = extra
        return retraining.Result(
            datasets={n: pd.read_csv(CAPSTONE / 'datasets' / n)
                      for n in ('watchlist_2026.csv', 'model_backtest.csv', 'behind_rates.csv')},
            models={p.name: joblib.load(p) for p in (CAPSTONE / 'models').glob('*.joblib')})

    monkeypatch.setattr(rebuild, 'retrain', fake)
    return fake


def files(home):
    """The contents of every live file, to prove what changed. macOS adds .DS_Store by itself, so leave it out."""
    return {p.relative_to(home).as_posix(): p.read_bytes()
            for folder in ('datasets', 'models') for p in (home / folder).iterdir() if p.name != '.DS_Store'}


def run(home, staging):
    """Build and publish, as Airflow does. Returns what publish() returns."""
    rebuild.build(home, staging)
    return rebuild.publish(home, staging)


def edit(table, column, value, country, years, key='country_code', year='year'):
    """A copy with one column changed for one country, in the given years."""
    table = table.copy()
    table.loc[(table[key] == country) & table[year].isin(years), column] = value
    return table


def ghana_revised(ids):
    """A small, believable revision: Ghana's 2024 GNI goes up by 5%."""
    old = ids.loc[(ids.ISO_Code == 'GHA') & (ids.Year == 2024), 'GNI_USD'].item()
    return edit(ids, 'GNI_USD', old * 1.05, 'GHA', [2024], 'ISO_Code', 'Year')


# --- requirements 4, 7 and 9 ---

def test_nothing_changed_means_no_rebuild(home, staging, monkeypatch):
    """Most months. It must not even start the slow training."""
    monkeypatch.setattr(rebuild, 'retrain', lambda *args: pytest.fail('retrained without a change'))
    before = files(home)
    assert run(home, staging) == 'unchanged'
    assert files(home) == before


def test_a_revision_goes_live_and_a_second_rebuild_gives_the_same_data(home, staging, ids):
    """With real training. The whole set must fit together, not only the file with the changed value."""
    snapshot(home, 2, ids=ghana_revised(ids))
    before = files(home)
    rebuild.build(home, staging)
    assert files(home) == before   # building touches nothing live
    assert rebuild.publish(home, staging) == 'published'

    debt = pd.read_csv(home / 'datasets/debt_cleaned.csv').set_index(['country_code', 'year'])
    old = pd.read_csv(CAPSTONE / 'datasets/debt_cleaned.csv').set_index(['country_code', 'year'])
    assert debt.at[('GHA', 2024), 'gni_usd'] == pytest.approx(old.at[('GHA', 2024), 'gni_usd'] * 1.05)
    assert yearly.changed(home) == []
    assert run(home, staging) == 'unchanged'

    first = files(home)
    (home / 'snapshots/rebuilt.json').unlink()   # forget the rebuild, so it is done again
    assert run(home, staging) == 'published'
    again = files(home)
    for name in PUBLISHED:
        if name.endswith('.csv'):
            assert again[name] == first[name], name
    sheets = pd.read_excel(io.BytesIO(first['datasets/powerbi_data.xlsx']), sheet_name=None)
    for name, sheet in pd.read_excel(home / 'datasets/powerbi_data.xlsx', sheet_name=None).items():
        pd.testing.assert_frame_equal(sheet, sheets[name])


# --- the range check: impossible values are blanked, up to 10 ---

def somalia_in_shillings(extra):
    """What the World Bank did on 16 December 2026: 8 years in the wrong currency."""
    broken = extra.copy()
    somalia = (broken.country_code == 'SOM') & broken.year.between(2017, 2024)
    broken.loc[somalia, BUDGET] = 26000.0   # not a multiple of the live values: those are blank since that revision
    return broken


def test_impossible_values_are_blank_everywhere(home, staging, extra, no_training, capsys):
    snapshot(home, 2, extra=somalia_in_shillings(extra))
    assert run(home, staging) == 'published'
    for table in (no_training.extra, pd.read_csv(home / EXTRA)):   # what the models learn from, what Power BI shows
        table = table.set_index(['country_code', 'year'])[BUDGET]
        assert table['SOM'].isna().all()
        assert table.drop('SOM').notna().sum() == extra[extra.country_code != 'SOM'][BUDGET].notna().sum()
    log = capsys.readouterr().out
    assert all(f'SOM {year}' in log for year in range(2017, 2025))   # nothing is dropped in silence


def test_todays_extremes_are_possible(extra):
    """Timor-Leste's oil money: a real budget surplus of 239% of GDP."""
    kept, blanked = checks.blank_impossible(extra)
    pd.testing.assert_frame_equal(kept, extra)
    assert len(blanked) == 0


@pytest.mark.parametrize('column, low, high', [
    (BUDGET, -100, 400), ('current_account_pct_gdp', -100, 400), ('real_gdp_growth_pct', -100, 150),
    ('inflation_pct', -50, 1000), ('political_stability', -4, 4)])
def test_each_indicator_has_its_own_limits(extra, column, low, high):
    """The limits themselves are allowed; anything past them is not."""
    rows = extra.head(4).assign(**{column: [low, high, low - 0.1, high + 0.1]})
    kept, blanked = checks.blank_impossible(rows)
    assert kept[column].notna().tolist() == [True, True, False, False]
    assert len(blanked) == 2


def test_more_than_10_impossible_values_stop_the_run(extra):
    """Up to 10 are blanked and listed in the log. More than that suggests the source itself is broken."""
    assert len(checks.blank_impossible(edit(extra, BUDGET, 9999, 'GHA', range(2001, 2011)))[1]) == 10
    with pytest.raises(checks.CheckFailed, match='11'):
        checks.blank_impossible(edit(extra, BUDGET, 9999, 'GHA', range(2001, 2012)))


# --- requirement 6: compare with the last rebuild, and stop on bad data ---

KEYS = ['country_code', 'year']


def lose(table, column, share):
    """A copy in which this share of the column's filled values is blank."""
    table = table.copy()
    filled = table.index[table[column].notna()]
    table.loc[filled[:round(len(filled) * share)], column] = np.nan
    return table


def move(table, column, share, factor=1.2):
    """A copy in which this share of the values is multiplied by `factor`. Zeros are skipped: they would not move."""
    table = table.copy()
    filled = table.index[table[column].notna() & (table[column] != 0)]
    table.loc[filled[:round(len(filled) * share)], column] *= factor
    return table


@pytest.mark.parametrize('change', [
    lambda t: lose(t, 'inflation_pct', 0.04),
    lambda t: move(t, 'inflation_pct', 0.09),
    lambda t: move(t, 'inflation_pct', 1, factor=1.05),   # every value moved, but only a little
    lambda t: pd.concat([t, t[t.year == 2025].assign(year=2026)]),
    # 9.9% of all values moved. The lost ones still count as existing values.
    lambda t: move(lose(t, 'inflation_pct', 0.049), 'inflation_pct', 0.104),
], ids=['4% lost', '9% moved', 'small moves', 'a year added', 'some lost and some moved'])
def test_a_normal_revision_passes(extra, change):
    checks.check_revision(change(extra), extra, KEYS)


@pytest.mark.parametrize('change, message', [
    (lambda t: lose(t, 'inflation_pct', 0.06), 'inflation_pct lost'),
    (lambda t: move(t, 'inflation_pct', 0.11), 'inflation_pct moved'),
    (lambda t: t[t.country_code != 'GHA'], 'GHA'),
    (lambda t: t[t.year != 2025], '2025'),   # only 4% of the values, so the 5% rule alone would miss it
    (lambda t: t.drop(columns='inflation_pct'), 'inflation_pct'),
    # A full new year must not hide what older years lost.
    (lambda t: pd.concat([lose(t, 'inflation_pct', 0.06), t[t.year == 2024].assign(year=2026),
                          t[t.year == 2024].assign(year=2027)]), 'inflation_pct lost'),
    # The rows are there but the cells are blank: 4% of the column, and the whole latest year on the dashboards.
    (lambda t: t.assign(inflation_pct=t.inflation_pct.mask(t.year == 2025)), r'inflation_pct lost most .*2025'),
], ids=['6% lost', '11% moved', 'country gone', 'last year gone', 'column gone', 'loss hidden by new years',
        'last year blank'])
def test_a_suspicious_revision_is_rejected(extra, change, message):
    with pytest.raises(checks.CheckFailed, match=message):
        checks.check_revision(change(extra), extra, KEYS)


def bad_ids(ids, extra):
    """11% of one debt column moved, which is over the limit of 10%."""
    return {'ids': move(ids, 'GNI_USD', 0.11)}


def bad_extra(ids, extra):
    """6% of one indicator lost, which is over the limit of 5%."""
    return {'extra': lose(extra, 'inflation_pct', 0.06)}


@pytest.mark.parametrize('bad', [bad_ids, bad_extra])
def test_bad_data_leaves_live_files_unchanged(home, staging, ids, extra, no_training, bad):
    """The build stops, nothing can be published, and the rebuild stays due."""
    snapshot(home, 2, **bad(ids, extra))
    before = files(home)
    with pytest.raises(checks.CheckFailed, match='moved|lost'):
        rebuild.build(home, staging)
    with pytest.raises(checks.CheckFailed, match='has not passed'):
        rebuild.publish(home, staging)
    assert files(home) == before
    assert yearly.changed(home) == list(bad(ids, extra))   # still due, and never the new baseline


def test_the_yearly_watchlist_is_checked_too(home, staging, ids, monkeypatch, no_training):
    """The input can be fine while the training loses a country."""
    def one_country_short(debt, extra):
        result = no_training(debt, extra)
        result.datasets['watchlist_2026.csv'] = result.datasets['watchlist_2026.csv'].iloc[1:]
        return result

    monkeypatch.setattr(rebuild, 'retrain', one_country_short)
    snapshot(home, 2, ids=ghana_revised(ids))
    with pytest.raises(checks.CheckFailed, match='missing from the watchlist'):
        rebuild.build(home, staging)


def test_more_countries_already_behind_is_not_lost_data(home, staging, ids, monkeypatch, no_training):
    """They get no score on purpose, so blank scores must not count as lost values."""
    def ten_more_behind(debt, extra):
        result = no_training(debt, extra)
        watch = result.datasets['watchlist_2026.csv']
        rows = watch.index[watch['Risk 2026'].notna()][:10]
        watch.loc[rows, ['Risk 2026', 'Risk by 2027', 'Past hit rate (%)']] = np.nan
        watch.loc[rows, 'Level (by 2027)'] = 'Already behind (5%+ overdue)'
        return result

    monkeypatch.setattr(rebuild, 'retrain', ten_more_behind)
    snapshot(home, 2, ids=ghana_revised(ids))
    assert run(home, staging) == 'published'


# --- requirement 10: all files or none ---

def test_the_whole_set_is_published_together(home, staging, ids, monkeypatch, no_training):
    """A file left out would stay from the previous rebuild, next to new ones."""
    published = []
    monkeypatch.setattr(rebuild, 'publish_files', lambda staged, live, names: published.append(set(names)))
    snapshot(home, 2, ids=ghana_revised(ids))
    run(home, staging)
    assert published == [PUBLISHED]   # in one call, so one failure undoes them all


def test_a_failure_while_publishing_restores_everything(home, staging, ids, monkeypatch, no_training):
    """The worst moment to fail: every file but the last is already swapped."""
    snapshot(home, 2, ids=ghana_revised(ids))
    rebuild.build(home, staging)
    before, real_replace, swapped = files(home), publish.os.replace, []

    def fail_on_the_last(src, dst):
        if str(src).endswith('.new'):
            swapped.append(dst)
            if len(swapped) == len(PUBLISHED):
                raise OSError('disk full')
        return real_replace(src, dst)

    monkeypatch.setattr(publish.os, 'replace', fail_on_the_last)
    with pytest.raises(OSError, match='disk full'):
        rebuild.publish(home, staging)
    assert files(home) == before
    assert yearly.changed(home) == ['ids']   # so the next run tries again


def test_an_old_rebuild_cannot_replace_a_newer_one(home, staging, tmp_path, ids, extra, no_training):
    """Someone re-runs the publish step of last month's failed run."""
    snapshot(home, 2, ids=ghana_revised(ids))
    rebuild.build(home, staging)
    snapshot(home, 3, extra=edit(extra, 'inflation_pct', 5.0, 'GHA', [2024]))
    assert run(home, tmp_path / 'newer') == 'published'
    before = files(home)
    with pytest.raises(checks.CheckFailed, match='newer'):
        rebuild.publish(home, staging)
    assert files(home) == before


# --- requirement 8: a new data year waits for approval ---

def release_2026(home, day, ids, extra):
    """A simulated release: 2026 is a copy of 2025, in all three sources."""
    actual = ids[ids.Year <= 2025]
    new = pd.concat([actual, actual[actual.Year == 2025].assign(Year=2026), ids[ids.Year == 2026].assign(Year=2027)])
    book = openpyxl.load_workbook(CAPSTONE / OGHIST)
    sheet = book[yearly.OGHIST_SHEET]
    # Excel counts rows from 1, so this is the row that pandas calls 5. Put 2026 in the column after 2025.
    last = max(c.column for c in sheet[6] if c.value == 2025)
    for row in range(6, sheet.max_row + 1):
        sheet.cell(row, last + 1).value = 2026 if row == 6 else sheet.cell(row, last).value
    content = io.BytesIO()
    book.save(content)
    snapshot(home, day, ids=new, extra=pd.concat([extra, extra[extra.year == 2025].assign(year=2026)]),
             oghist=content.getvalue())


def test_a_new_data_year_waits_until_it_is_approved(home, staging, ids, extra, no_training):
    release_2026(home, 2, ids, extra)
    before = files(home)
    for _ in range(2):   # this month and the next
        assert run(home, staging) == 'held'
        assert files(home) == before
        assert pd.read_csv(staging / 'datasets/debt_cleaned.csv').year.max() == 2026   # there to look at
    assert set(yearly.changed(home)) == {'ids', 'extra', 'oghist'}

    rebuild.approve(home, 2026)
    assert files(home) == before   # approving publishes nothing: the next run does, after the checks
    assert run(home, staging) == 'published'
    assert pd.read_csv(home / 'datasets/debt_cleaned.csv').year.max() == 2026


def test_a_sign_that_is_late_for_the_new_year_does_not_block_it(home, staging, ids, extra, no_training):
    """Budget balances arrive a year late: blank in the newest year, filled in by later revisions."""
    live = pd.read_csv(home / 'datasets/watchlist_2026.csv')
    live.assign(**{BUDGET: -3.0}).to_csv(home / 'datasets/watchlist_2026.csv', index=False)
    release_2026(home, 2, ids, extra)
    assert run(home, staging) == 'held'


def test_an_old_approval_does_not_cover_a_later_year(home, staging, ids, extra, no_training):
    """Each new data year needs its own yes, because each one needs new dashboard labels."""
    release_2026(home, 2, ids, extra)
    (home / 'snapshots/approved_year').write_text('2025')
    assert run(home, staging) == 'held'


@pytest.mark.parametrize('year', [2025, 2027])
def test_only_the_waiting_year_can_be_approved(home, staging, ids, extra, no_training, year):
    """2025 is already live, and 2027 has no data yet."""
    release_2026(home, 2, ids, extra)
    with pytest.raises(checks.CheckFailed, match='2026'):
        rebuild.approve(home, year)
    assert run(home, staging) == 'held'


def test_a_held_year_ends_the_command_with_99(home, staging, ids, extra, no_training, monkeypatch, capsys):
    """Airflow shows exit code 99 as skipped, and the monthly refresh goes on."""
    monkeypatch.setattr(rebuild, 'HOME', home)
    release_2026(home, 2, ids, extra)
    rebuild.main(['build', '--staging', str(staging)])
    with pytest.raises(SystemExit) as stop:
        rebuild.main(['publish', '--staging', str(staging)])
    assert stop.value.code == 99
    assert 'approve 2026' in capsys.readouterr().out   # the log says what to do


# --- a monthly and a yearly publish at the same time ---

@pytest.fixture
def both_ready(home, tmp_path, ids, no_training):
    """A checked monthly refresh and a checked revision, both built from the same live files."""
    refresh, revision = tmp_path / 'refresh', tmp_path / 'revision'
    for folder in ('datasets', 'models'):
        shutil.copytree(home / folder, refresh / folder)
    (refresh / 'CHECKED').touch()
    snapshot(home, 2, ids=ghana_revised(ids))
    rebuild.build(home, revision)
    return {monthly: refresh, rebuild: revision}


def overlap(home, monkeypatch, staged, first, second):
    """Stop `first` just before its swap, start `second` and check that it waits. Returns the result of `second`."""
    swapping, entering, go_on = threading.Event(), threading.Event(), threading.Event()
    real_lock = second.publish_lock

    def slow_swap(*args):
        swapping.set()
        assert go_on.wait(30)
        publish.publish_files(*args)

    def announced_lock(home):
        entering.set()
        return real_lock(home)

    monkeypatch.setattr(first, 'publish_files', slow_swap)
    monkeypatch.setattr(second, 'publish_lock', announced_lock)
    with ThreadPoolExecutor() as pool:
        one = pool.submit(first.publish, home, staged[first])
        try:
            assert swapping.wait(30)
            two = pool.submit(second.publish, home, staged[second])
            assert entering.wait(30)   # it has reached the lock, so a slow start cannot look like waiting
            with pytest.raises(TimeoutError):   # still waiting for the first one
                two.result(timeout=1)
        finally:
            go_on.set()
        one.result()
    return two


def test_a_monthly_publish_waits_for_the_yearly_one_and_then_stops(home, monkeypatch, both_ready):
    late = overlap(home, monkeypatch, both_ready, first=rebuild, second=monthly)
    with pytest.raises(checks.CheckFailed, match='yearly data changed'):
        late.result()


def test_a_yearly_publish_waits_until_the_monthly_one_has_swapped(home, monkeypatch, both_ready):
    expected = {name: (both_ready[rebuild] / name).read_bytes() for name in PUBLISHED}
    late = overlap(home, monkeypatch, both_ready, first=monthly, second=rebuild)
    assert late.result() == 'published'
    assert {name: (home / name).read_bytes() for name in PUBLISHED} == expected   # one matching set
