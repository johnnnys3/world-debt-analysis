"""Monthly refresh: download -> build in staging -> check -> publish.

Runs on a copy of the real datasets and models, with a fake World Bank download.
"""
import shutil
from pathlib import Path

import pandas as pd
import pytest

import update_monthly
from pipeline import checks, monthly, publish, settings

CAPSTONE = Path(__file__).parent.parent / 'capstone'
TODAY = pd.Period('2026-12', 'M')
WATCHLIST = 'datasets/watchlist_latest.csv'
WORKBOOK = 'datasets/powerbi_data.xlsx'


def fake_fetch(newest, countries=None, reserves=5000.0):
    """Stand-in for the World Bank API: 36 months of data ending at `newest`."""
    codes = countries or pd.read_csv(CAPSTONE / 'datasets/watchlist_2026.csv')['country_code'].tolist()

    def fetch(code, start):
        value = reserves if code == 'TOTRESV' else 4.5
        return pd.DataFrame([{'country_code': c, 'month': newest - i, 'value': value}
                             for c in codes for i in range(36)])
    return fetch


@pytest.fixture
def home(tmp_path):
    live = tmp_path / 'capstone'
    for folder in ('datasets', 'models'):
        shutil.copytree(CAPSTONE / folder, live / folder)
    return live


@pytest.fixture
def staging(tmp_path):
    return tmp_path / 'staging'


def live_bytes(home):
    return {name: (home / name).read_bytes() for name in (WATCHLIST, WORKBOOK)}


def run(home, staging):
    monthly.download(staging)
    monthly.build(home, staging, today=TODAY)
    monthly.publish(home, staging)


# --- the whole refresh ---

def test_refresh_updates_watchlist_and_workbook(home, staging, monkeypatch):
    monkeypatch.setattr(update_monthly, 'fetch', fake_fetch(TODAY - 1))
    run(home, staging)
    watch = pd.read_csv(home / WATCHLIST)
    assert len(watch) == 120
    updated = watch[watch['Data as of'] == '2026-11']
    assert len(updated) == 120
    assert (updated['inflation_pct'] == 4.5).all()
    sheet = pd.read_excel(home / WORKBOOK, sheet_name='Countries')
    assert (sheet.set_index('Country').loc[updated['country'], 'Inflation (%)'] == 4.5).all()


def test_build_does_not_touch_live_files(home, staging, monkeypatch):
    monkeypatch.setattr(update_monthly, 'fetch', fake_fetch(TODAY - 1))
    before = live_bytes(home)
    monthly.download(staging)
    monthly.build(home, staging, today=TODAY)
    assert live_bytes(home) == before


def test_running_twice_gives_the_same_data(home, staging, monkeypatch):
    monkeypatch.setattr(update_monthly, 'fetch', fake_fetch(TODAY - 1))
    run(home, staging)
    first_csv = (home / WATCHLIST).read_bytes()
    first_sheets = pd.read_excel(home / WORKBOOK, sheet_name=None)
    run(home, staging)
    assert (home / WATCHLIST).read_bytes() == first_csv
    for name, sheet in pd.read_excel(home / WORKBOOK, sheet_name=None).items():
        pd.testing.assert_frame_equal(sheet, first_sheets[name])


@pytest.mark.parametrize('bad', [
    fake_fetch(TODAY - settings.MAX_MONTHLY_AGE - 1),       # stale
    fake_fetch(TODAY - 1, countries=['GHA', 'KEN']),        # almost every country missing
], ids=['stale', 'few countries'])
def test_bad_download_leaves_live_files_unchanged(home, staging, monkeypatch, bad):
    monkeypatch.setattr(update_monthly, 'fetch', bad)
    before = live_bytes(home)
    with pytest.raises(checks.CheckFailed):
        run(home, staging)
    assert live_bytes(home) == before


def test_failed_rebuild_cannot_be_published(home, staging, monkeypatch):
    """A good build, then a bad one in the same staging folder: the first one's approval must not carry over."""
    monkeypatch.setattr(update_monthly, 'fetch', fake_fetch(TODAY - 1))
    monthly.download(staging)
    monthly.build(home, staging, today=TODAY)
    before = live_bytes(home)
    rescore = update_monthly.main

    def lose_a_country(folder, signs):
        rescore(folder, signs)
        pd.read_csv(folder / WATCHLIST).iloc[1:].to_csv(folder / WATCHLIST, index=False)

    monkeypatch.setattr(update_monthly, 'main', lose_a_country)
    with pytest.raises(checks.CheckFailed, match='missing'):
        monthly.build(home, staging, today=TODAY)
    with pytest.raises(checks.CheckFailed, match='has not passed'):
        monthly.publish(home, staging)
    assert live_bytes(home) == before


# --- the checks ---

def monthly_signs(reserves_month, inflation_month):
    return pd.DataFrame({'reserves_usd': 1.0, 'reserves_as_of': reserves_month,
                         'inflation_pct': 1.0, 'inflation_as_of': inflation_month}, index=[f'C{i}' for i in range(60)])


STALE = TODAY - settings.MAX_MONTHLY_AGE - 1


def test_fresh_signs_pass():
    checks.check_monthly_signs(monthly_signs(TODAY, TODAY), TODAY)


@pytest.mark.parametrize('signs, message', [
    (monthly_signs([STALE] * 59 + [TODAY], TODAY), 'reserves_usd is 9 months old'),
    (monthly_signs(STALE, TODAY), 'reserves_usd is 9 months old'),
    (monthly_signs(TODAY, STALE), 'inflation_pct is 9 months old'),
    (monthly_signs(TODAY, TODAY).drop(columns=['reserves_usd', 'reserves_as_of']), 'Only 0 countries have monthly reserves_usd'),
], ids=['one fresh country', 'only reserves stale', 'only inflation stale', 'no reserves at all'])
def test_bad_signs_are_rejected(signs, message):
    with pytest.raises(checks.CheckFailed, match=message):
        checks.check_monthly_signs(signs, TODAY)


@pytest.fixture
def watch():
    return pd.read_csv(CAPSTONE / WATCHLIST)


def test_good_watchlist_passes(watch):
    checks.check_watchlist(watch, previous=watch)


@pytest.mark.parametrize('break_it, message', [
    (lambda w: w.iloc[1:], 'missing'),
    (lambda w: pd.concat([w, w.iloc[:1]]), 'duplicate'),
    (lambda w: w.assign(**{'Risk 2026': 101.0}), 'between 0 and 100'),
    (lambda w: w.assign(inflation_pct=float('nan')), 'inflation_pct'),
], ids=['country gone', 'duplicate country', 'score out of range', 'column emptied'])
def test_bad_watchlist_is_rejected(watch, break_it, message):
    with pytest.raises(checks.CheckFailed, match=message):
        checks.check_watchlist(break_it(watch), previous=watch)


# --- publishing ---

def test_failed_publish_restores_every_file(tmp_path, monkeypatch):
    live, staged = tmp_path / 'live', tmp_path / 'staged'
    for folder, text in ((live, 'old'), (staged, 'new')):
        folder.mkdir()
        for name in ('a.csv', 'b.csv'):
            (folder / name).write_text(text)
    real_replace = publish.os.replace

    def fail_on_second(src, dst):
        if Path(dst) == live / 'b.csv' and Path(src).read_text() == 'new':
            raise OSError('disk full')
        return real_replace(src, dst)

    monkeypatch.setattr(publish.os, 'replace', fail_on_second)
    with pytest.raises(OSError, match='disk full'):
        publish.publish_files(staged, live, ['a.csv', 'b.csv'])
    assert [(live / n).read_text() for n in ('a.csv', 'b.csv')] == ['old', 'old']
    assert sorted(p.name for p in live.iterdir()) == ['a.csv', 'b.csv']   # no leftovers
