"""Yearly sources: download -> keep a snapshot if the content changed -> say whether a rebuild is due.

Everything except the live tests uses a small fake World Bank, so no internet is needed.
"""
import http.client
import io
import json
import re
import urllib.error
import zlib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import update_monthly
from pipeline import checks, yearly

PROJECT = Path(__file__).parent.parent
RAW_IDS = PROJECT / 'capstone/datasets/Developing_Countries_WB_Debt_2000_2026.csv'
RAW_EXTRA = PROJECT / 'capstone/datasets/world_bank_extra.csv'
# Column -> World Bank series, read from the table in the docs, so the docs and the code cannot drift apart.
IDS_SERIES = dict(re.findall(r'^\| `(\w+)` \| `([\w.]+)` \|$', (PROJECT / 'docs/ids-columns.md').read_text(), re.M))
# Written out here on purpose: importing the codes from yearly.py would hide a mix-up.
EXTRA_SERIES = {'inflation_pct': 'FP.CPI.TOTL.ZG', 'current_account_pct_gdp': 'BN.CAB.XOKA.GD.ZS',
                'real_gdp_growth_pct': 'NY.GDP.MKTP.KD.ZG', 'political_stability': 'GOV_WGI_PV.EST',
                'budget_balance_pct_gdp': 'GC.NLD.TOTL.GD.ZS'}
OURS = ['GHA', 'KEN', 'LKA']
SOURCES = ['extra', 'ids', 'oghist']
SCHEDULED = ['DT.TDS.DECT.CD', 'DT.INT.DPPG.CD', 'DT.AMT.DPPG.CD']   # the only series with values after the data year


class FakeWorldBank:
    """Answers the same addresses, in the same shapes, as the real one. Tests change its attributes."""

    def __init__(self):
        self.data_year = 2025
        self.countries = ['EAP', *OURS]   # EAP is an aggregate, which must be left out
        self.revised = {}                 # (series, country, year) -> new value
        self.empty_series = None
        self.lose_last_page = False
        self.reverse = False              # same rows, other order
        self.income_group = 'LM'
        self.saved_at = pd.Timestamp('2026-10-08')
        self.oghist_is_html = False

    def value(self, series, country, year):
        """A number that is always the same for the same series, country and year, and differs between series.
        So a test can tell when a column was filled from the wrong series."""
        if series == self.empty_series or (year > self.data_year and series not in SCHEDULED):
            return None
        return self.revised.get((series, country, year), zlib.crc32(f'{series}{country}'.encode()) % 1000 + year / 10000)

    def get(self, url):
        """Stand-in for yearly.get: address in, bytes out."""
        if 'DR0095334' in url:
            return b'<html>Sorry</html>' if self.oghist_is_html else self.oghist()
        if '/sources/6/' in url:
            return self.ids(re.search(r'/series/([\w.]+)/', url)[1], int(re.search(r'[?&]page=(\d+)', url)[1]))
        if '/indicator/' in url:
            return self.indicator(url)
        # The country list. The real one has stray spaces after some regions.
        return json.dumps([{'page': 1, 'pages': 1, 'total': len(self.countries)}, [
            {'id': c, 'name': f'Name of {c}', 'region': {'value': 'Some Region '},
             'incomeLevel': {'value': 'Low income'}, 'lendingType': {'value': 'IDA'}} for c in self.countries]]).encode()

    def ids(self, series, page):
        """One page of the debt database. The years run past the ones we keep, as in the real reply."""
        rows = [{'variable': [{'concept': 'Country', 'id': c, 'value': f'Name of {c}'},
                              {'concept': 'Time', 'id': f'YR{y}', 'value': str(y)},
                              {'concept': 'Series', 'id': series, 'value': series}],
                 'value': self.value(series, c, y)} for c in self.countries for y in range(1999, 2034)]
        rows = rows[::-1] if self.reverse else rows
        half = len(rows) // 2             # always two pages, so reading only the first one fails
        part = rows[:half] if page == 1 else [] if self.lose_last_page else rows[half:]
        return json.dumps({'page': page, 'pages': 2, 'total': len(rows),
                           'source': {'id': '6', 'data': part}}).encode()

    def indicator(self, url):
        """One of the five extra indicators."""
        series = re.search(r'/indicator/([\w.]+)', url)[1]
        assert ('source=3' in url) == series.startswith('GOV_WGI')   # governance data is in its own database
        first, last = map(int, re.search(r'date=(\d+):(\d+)', url).groups())
        rows = [{'countryiso3code': c, 'date': str(y), 'value': self.value(series, c, y)}
                for c in self.countries for y in range(first, last + 1)]
        return json.dumps([{'page': 1, 'pages': 1, 'total': len(rows)}, rows]).encode()

    def oghist(self):
        """A tiny income workbook. `saved_at` changes its bytes but not its cells."""
        book = io.BytesIO()
        with pd.ExcelWriter(book, engine='openpyxl') as writer:
            pd.DataFrame([['GHA', 'Ghana', self.income_group]]).to_excel(
                writer, sheet_name='Country Analytical History', header=False, index=False)
            writer.book.properties.creator = str(self.saved_at)   # changes the bytes, not the content
        return book.getvalue()


@pytest.fixture
def bank(monkeypatch):
    """Put the fake in place of the only function that uses the network."""
    fake = FakeWorldBank()
    monkeypatch.setattr(yearly, 'get', fake.get)
    return fake


# A project folder with three countries and no snapshots yet.
@pytest.fixture
def home(tmp_path):
    (tmp_path / 'datasets').mkdir()
    pd.DataFrame({'country_code': OURS}).to_csv(tmp_path / 'datasets/watchlist_2026.csv', index=False)
    return tmp_path


def download(home, day):
    """A download on this day of December 2026."""
    yearly.download(home, now=pd.Timestamp(f'2026-12-{day:02}', tz='UTC'))


# Every file under snapshots/ with its contents, grouped by source. Leftover temporary files would show up too.
def saved(home):
    files = sorted(p for p in (home / 'snapshots').rglob('*') if p.is_file() and p.parent.name in SOURCES)
    return {source: {p.name: p.read_bytes() for p in files if p.parent.name == source} for source in SOURCES}


def count(home):
    """The number of snapshots per source."""
    return {source: len(files) for source, files in saved(home).items()}


# --- requirements 1 and 2: the downloads look like today's files ---

def test_ids_has_the_same_layout_as_the_current_file(home, bank):
    download(home, 1)
    ids = pd.read_csv(yearly.latest(home)['ids'])
    assert list(ids.columns) == list(pd.read_csv(RAW_IDS, nrows=0).columns)   # all 47, same order
    # One row per country and year: ours only, 2000 to the year after the data year.
    assert not ids.duplicated(['ISO_Code', 'Year']).any()
    assert set(zip(ids.ISO_Code, ids.Year)) == {(c, y) for c in OURS for y in range(2000, 2027)}
    assert set(ids[ids.Year <= 2025].Data_Status) == {'Actual'}
    assert set(ids[ids.Year == 2026].Data_Status) == {'Scheduled (future debt service)'}
    assert set(ids.Region) == {'Some Region'}   # stray space removed


def test_every_ids_column_comes_from_its_documented_series(home, bank):
    download(home, 1)
    ids = pd.read_csv(yearly.latest(home)['ids'])
    assert len(IDS_SERIES) == 40
    for column, series in IDS_SERIES.items():
        expected = [bank.value(series, c, y) for c, y in zip(ids.ISO_Code, ids.Year)]
        np.testing.assert_allclose(ids[column], np.array(expected, dtype=float), err_msg=column)


def test_a_new_data_year_is_picked_up(home, bank):
    """No year is written in: the data year is the last one with real debt totals."""
    bank.data_year = 2026
    download(home, 1)
    ids = pd.read_csv(yearly.latest(home)['ids'])
    assert set(ids[ids.Year == 2026].Data_Status) == {'Actual'}
    assert ids.Year.max() == 2027
    assert pd.read_csv(yearly.latest(home)['extra']).year.max() == 2026


def test_extra_indicators_have_the_same_columns_as_today(home, bank):
    download(home, 1)
    extra = pd.read_csv(yearly.latest(home)['extra'])
    assert list(extra.columns) == list(pd.read_csv(RAW_EXTRA, nrows=0).columns)
    assert set(zip(extra.country_code, extra.year)) == {(c, y) for c in OURS for y in range(2000, 2026)}
    for column, series in EXTRA_SERIES.items():
        expected = [bank.value(series, c, y) for c, y in zip(extra.country_code, extra.year)]
        np.testing.assert_allclose(extra[column], expected, err_msg=column)


def test_oghist_is_kept_exactly_as_downloaded(home, bank):
    download(home, 1)
    path = yearly.latest(home)['oghist']
    assert pd.read_excel(path, sheet_name='Country Analytical History', header=None).iloc[0, 2] == 'LM'
    assert path.suffix == '.xlsx'


def test_a_dropped_connection_is_tried_again(monkeypatch):
    """The first reply breaks off halfway, and the second one is complete."""
    replies = [http.client.IncompleteRead(b'half'), b'whole']

    class Reply:
        def read(self):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

    monkeypatch.setattr(yearly.urllib.request, 'urlopen', lambda *args, **kwargs: Reply())
    monkeypatch.setattr(yearly.time, 'sleep', lambda seconds: None)
    assert yearly.get('https://example.org') == b'whole'


@pytest.mark.parametrize('download', [
    lambda: yearly.get('https://example.org'),
    lambda: update_monthly.fetch('TOTRESV', '2026M01'),
], ids=['yearly', 'monthly'])
def test_downloads_wait_for_the_network_after_the_mac_wakes(monkeypatch, download):
    """On 1 January 2027 the network came back too late, and three runs of the step failed."""
    waited = []

    def urlopen(*args, **kwargs):
        if sum(waited) < 180:   # no network in the first three minutes
            raise urllib.error.URLError('nodename nor servname provided, or not known')
        return io.BytesIO(b'[{"pages": 1}, []]')

    monkeypatch.setattr(yearly.urllib.request, 'urlopen', urlopen)
    monkeypatch.setattr(yearly.time, 'sleep', waited.append)
    download()


def test_a_download_gives_up_in_the_end(monkeypatch):
    def urlopen(*args, **kwargs):
        raise urllib.error.URLError('no network')

    monkeypatch.setattr(yearly.urllib.request, 'urlopen', urlopen)
    monkeypatch.setattr(yearly.time, 'sleep', lambda seconds: None)
    with pytest.raises(urllib.error.URLError, match='no network'):
        yearly.get('https://example.org')


# --- requirement 3: a snapshot for every change, and only for a change ---

def test_unchanged_download_adds_nothing(home, bank):
    download(home, 1)
    first = saved(home)
    assert count(home) == {'extra': 1, 'ids': 1, 'oghist': 1}
    # The same content, but in another order and with the workbook saved again.
    bank.reverse, bank.saved_at = True, pd.Timestamp('2026-12-02')
    download(home, 2)
    assert saved(home) == first


@pytest.mark.parametrize('source, change', [
    ('ids', {'revised': {('DT.DOD.DECT.CD', 'GHA', 2025): 1.0}}),
    ('extra', {'revised': {('FP.CPI.TOTL.ZG', 'GHA', 2025): 1.0}}),
    ('oghist', {'income_group': 'UM'}),
], ids=['ids', 'extra', 'oghist'])
def test_a_change_adds_one_snapshot_for_that_source_only(home, bank, source, change):
    download(home, 1)
    first = saved(home)
    vars(bank).update(change)
    download(home, 2)
    assert count(home) == {s: 2 if s == source else 1 for s in SOURCES}
    # The first snapshots are still there, byte for byte.
    assert all(saved(home)[s][name] == content for s in SOURCES for name, content in first[s].items())


def test_a_change_that_is_undone_is_a_new_snapshot(home, bank):
    """Compare with the latest snapshot, not with all of them."""
    for day, group in enumerate(['LM', 'UM', 'LM'], start=1):
        bank.income_group = group
        download(home, day)
    assert count(home)['oghist'] == 3


def test_two_changes_on_one_day_do_not_overwrite_each_other(home, bank):
    """The file names include the time, not only the date."""
    yearly.download(home, now=pd.Timestamp('2026-12-01 09:00', tz='UTC'))
    bank.income_group = 'UM'
    yearly.download(home, now=pd.Timestamp('2026-12-01 10:00', tz='UTC'))
    assert count(home)['oghist'] == 2


@pytest.mark.parametrize('moment', ['before', 'after'])
def test_two_downloads_in_the_same_second_keep_the_first_snapshot(home, bank, monkeypatch, moment):
    """A whole second download runs just before or just after the first one writes its temporary file."""
    real_write, other_run = Path.write_bytes, []

    def overlapping_write(path, content):
        if moment == 'after':
            real_write(path, content)
        if not other_run:
            other_run.append('started')
            bank.revised = {('DT.DOD.DECT.CD', 'GHA', 2025): 1.0}   # the two runs see different data
            download(home, 1)
            # Leave out the first run's own temporary file, which must be gone by the end.
            other_run.append({source: {name: content for name, content in files.items() if not name.endswith('.part')}
                              for source, files in saved(home).items()})
        if moment == 'before':
            real_write(path, content)

    monkeypatch.setattr(Path, 'write_bytes', overlapping_write)
    with pytest.raises(checks.CheckFailed, match='never overwritten'):
        download(home, 1)
    assert saved(home) == other_run[1]   # byte for byte, and no temporary files left
    assert count(home) == {'extra': 1, 'ids': 1, 'oghist': 1}


@pytest.mark.parametrize('fault, message', [
    ({'countries': ['EAP', 'GHA', 'KEN']}, 'LKA'),
    ({'empty_series': 'FI.RES.TOTL.CD'}, 'Reserves_USD'),
    ({'empty_series': 'FP.CPI.TOTL.ZG'}, 'inflation_pct'),
    ({'lose_last_page': True}, 'incomplete'),
    ({'oghist_is_html': True}, 'OGHIST'),
], ids=['country gone', 'empty ids series', 'empty extra indicator', 'page lost', 'not a workbook'])
def test_a_broken_download_saves_nothing(home, bank, fault, message):
    """One bad source stops all three, so a snapshot set never mixes good and missing downloads."""
    vars(bank).update(fault)
    with pytest.raises(checks.CheckFailed, match=message):
        download(home, 1)
    assert count(home) == {'extra': 0, 'ids': 0, 'oghist': 0}


# --- requirement 4: rebuild only when something changed since the last rebuild ---

def test_two_runs_on_the_same_data_need_one_rebuild(home, bank):
    rebuilds = 0
    for day in (1, 2):
        download(home, day)
        if yearly.changed(home):
            rebuilds += 1
            yearly.mark_rebuilt(home, yearly.latest(home))
    assert rebuilds == 1


def test_a_failed_rebuild_is_tried_again(home, bank):
    """The change is already in a snapshot, so the next download finds nothing new. It must still count."""
    download(home, 1)
    yearly.mark_rebuilt(home, yearly.latest(home))
    bank.income_group = 'UM'
    download(home, 2)
    assert yearly.changed(home) == ['oghist']   # the rebuild fails here, so nothing is marked
    download(home, 3)
    assert yearly.changed(home) == ['oghist']


def test_a_change_undone_before_the_rebuild_needs_none(home, bank):
    """The newest snapshot has another name than the one used last, but the same data."""
    download(home, 1)
    yearly.mark_rebuilt(home, yearly.latest(home))
    for day, group in ((2, 'UM'), (3, 'LM')):
        bank.income_group = group
        download(home, day)
    assert yearly.changed(home) == []


def test_an_open_excel_file_is_not_a_snapshot(home, bank):
    download(home, 1)
    path = yearly.latest(home)['oghist']
    path.with_name(f'~${path.name}').write_bytes(b'lock')   # Excel makes this while the workbook is open
    assert yearly.latest(home)['oghist'] == path


# --- the real World Bank (python -m pytest -m live) ---

@pytest.mark.live
def test_real_ids_matches_the_current_file():
    """Requirement 1. It will rightly fail once the World Bank revises these years."""
    raw = pd.read_csv(RAW_IDS).query('Year <= 2025').set_index(['ISO_Code', 'Year']).sort_index()
    pull = yearly.fetch_ids(sorted(set(raw.index.get_level_values(0)))).query('Year <= 2025')
    pull = pull.set_index(['ISO_Code', 'Year']).sort_index()
    assert raw.index.equals(pull.index) and len(raw) == 120 * 26
    for column in raw.columns:
        if column in IDS_SERIES:   # equal_nan: the blanks must be in the same places
            np.testing.assert_allclose(pull[column].astype(float), raw[column], rtol=1e-4, equal_nan=True, err_msg=column)
        else:
            assert (pull[column] == raw[column].str.strip()).all(), column


@pytest.mark.live
def test_real_extra_indicators_download():
    """Layout and coverage only: the World Bank revises these values during the year."""
    countries = pd.read_csv(PROJECT / 'capstone/datasets/watchlist_2026.csv')['country_code'].tolist()
    extra = yearly.fetch_extra(countries, 2025)
    assert list(extra.columns) == ['country_code', 'year', *EXTRA_SERIES]
    assert len(extra) == 120 * 26
    current = pd.read_csv(RAW_EXTRA).query('country_code in @countries')
    assert (extra.notna().sum() >= current.notna().sum() * 0.95).all()


@pytest.mark.live
def test_real_oghist_downloads():
    """The server refuses some clients, which the fake World Bank cannot show."""
    assert yearly.OGHIST_SHEET in yearly.oghist_sheets(yearly.get(yearly.OGHIST_URL))
