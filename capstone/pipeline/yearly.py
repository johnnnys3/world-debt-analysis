"""Yearly sources: download them, keep a snapshot of each change, and say whether a rebuild is due.

    python -m pipeline.yearly download   # World Bank -> snapshots/<source>/<UTC time>.csv or .xlsx

Run from capstone/. Takes about a minute, or longer when the World Bank is slow. It never touches datasets/ or models/.
"""
import argparse
import http.client
import io
import json
import os
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from .checks import CheckFailed, require

HOME = Path(__file__).parent.parent
API = 'https://api.worldbank.org/v2'
OGHIST_URL = 'https://ddh-openapi.worldbank.org/resources/DR0095334/download'
OGHIST_SHEET = 'Country Analytical History'   # the sheet the cleaning step reads
FIRST_YEAR = 2000
SUFFIX = {'extra': '.csv', 'ids': '.csv', 'oghist': '.xlsx'}   # source: the file type of its snapshots

# Column -> World Bank series, in the column order of the debt file. See docs/ids-columns.md.
IDS_SERIES = {
    'Ext_Debt_Total_USD': 'DT.DOD.DECT.CD',
    'Ext_Debt_Public_PPG_USD': 'DT.DOD.DPPG.CD',
    'Ext_Debt_Private_PNG_USD': 'DT.DOD.DPNG.CD',
    'Short_Term_Debt_USD': 'DT.DOD.DSTC.CD',
    'IMF_Credit_USD': 'DT.DOD.DIMF.CD',
    'Debt_Multilateral_USD': 'DT.DOD.MLAT.CD',
    'Debt_Bilateral_USD': 'DT.DOD.BLAT.CD',
    'Debt_Bonds_USD': 'DT.DOD.PBND.CD',
    'Debt_Commercial_Banks_USD': 'DT.DOD.PCBK.CD',
    'Debt_IDA_USD': 'DT.DOD.MIDA.CD',
    'Ext_Debt_pct_GNI': 'DT.DOD.DECT.GN.ZS',
    'Ext_Debt_pct_Exports': 'DT.DOD.DECT.EX.ZS',
    'Concessional_Debt_pct_Total': 'DT.DOD.ALLC.ZS',
    'Short_Term_pct_Total': 'DT.DOD.DSTC.ZS',
    'Debt_Service_Total_USD': 'DT.TDS.DECT.CD',
    'Debt_Service_pct_Exports': 'DT.TDS.DECT.EX.ZS',
    'Debt_Service_pct_GNI': 'DT.TDS.DECT.GN.ZS',
    'Interest_Payments_USD': 'DT.INT.DECT.CD',
    'Interest_Public_PPG_USD': 'DT.INT.DPPG.CD',
    'Principal_Public_PPG_USD': 'DT.AMT.DPPG.CD',
    'Principal_Repayments_LT_USD': 'DT.AMT.DLTF.CD',
    'Disbursements_LT_USD': 'DT.DIS.DLTF.CD',
    'Net_Debt_Flows_USD': 'DT.NFL.DECT.CD',
    'New_Commitments_PPG_USD': 'DT.COM.DPPG.CD',
    'Avg_Interest_New_Commitments_pct': 'DT.INR.DPPG',
    'Avg_Maturity_New_Commitments_yrs': 'DT.MAT.DPPG',
    'Grace_Period_New_Commitments_yrs': 'DT.GPA.DPPG',
    'Grant_Element_New_Commitments_pct': 'DT.GRE.DPPG',
    'Principal_Arrears_LT_USD': 'DT.AXA.DLXF.CD',
    'Interest_Arrears_LT_USD': 'DT.IXA.DLXF.CD',
    'Debt_Forgiveness_USD': 'DT.DFR.DPPG.CD',
    'Reserves_USD': 'FI.RES.TOTL.CD',
    'Reserves_pct_Ext_Debt': 'FI.RES.TOTL.DT.ZS',
    'Reserves_Months_Imports': 'FI.RES.TOTL.MO',
    'USD_Share_of_Debt_pct': 'DT.CUR.USDL.ZS',
    'Euro_Share_of_Debt_pct': 'DT.CUR.EURO.ZS',
    'Remittances_USD': 'BX.TRF.PWKR.CD.DT',
    'FDI_Inflows_USD': 'BX.KLT.DINV.CD.DT',
    'GNI_USD': 'NY.GNP.MKTP.CD',
    'Exports_GS_USD': 'BX.GSR.TOTL.CD',
}
EXTRA_SERIES = {
    'inflation_pct': 'FP.CPI.TOTL.ZG',
    'current_account_pct_gdp': 'BN.CAB.XOKA.GD.ZS',
    'real_gdp_growth_pct': 'NY.GDP.MKTP.KD.ZG',
    'political_stability': 'GOV_WGI_PV.EST',
    'budget_balance_pct_gdp': 'GC.NLD.TOTL.GD.ZS',
}


# --- downloading ---

def get(url):
    """The only place that uses the network. One failed request should not waste the other 45."""
    # The OGHIST server refuses Python's default client name.
    request = urllib.request.Request(url, headers={'User-Agent': 'data-pipeline/1.0'})
    # About 3.5 minutes of waiting in all: after a computer wakes up, the network needs time to come back.
    for wait in (5, 20, 60, 120, None):
        try:
            return urllib.request.urlopen(request, timeout=180).read()
        except (OSError, http.client.HTTPException):   # refused, timed out, or cut off halfway
            if wait is None:
                raise
            time.sleep(wait)


def get_rows(url, rows_in):
    """Every page of one address. `rows_in` splits a reply into its page details and its rows."""
    rows, page = [], 1
    while True:
        meta, part = rows_in(json.loads(get(f'{url}&page={page}')))
        rows += part
        if page >= int(meta['pages']):
            break
        page += 1
    require(len(rows) == int(meta['total']), f'Download is incomplete: {len(rows)} of {meta["total"]} rows from {url}')
    return rows


def ids_reply(reply):
    """For get_rows: how the debt database packs a page."""
    return reply, reply['source']['data']


def plain_reply(reply):
    """For get_rows: how the other World Bank addresses pack a page, as [page details, rows]."""
    return reply[0], reply[1]


def to_table(columns, countries, index_names):
    """{column: {(country, year): value}} -> one row per country and year, for our countries only."""
    table = pd.DataFrame({name: pd.Series(values, dtype=float) for name, values in columns.items()})
    table.index.names = index_names
    table = table[table.index.isin(countries, level=0)].sort_index()
    for name in table:
        gone = set(countries) - {country for country, _ in columns[name]}
        require(not gone, f'{name} has no rows for {sorted(gone)}')
        require(table[name].notna().any(), f'{name} came back empty')
    return table


def fetch_ids(countries):
    """The debt file: one row per country and year, from 2000 to the year after the data year."""
    def series(code):
        """One series as {(country, year): value}."""
        rows = get_rows(f'{API}/sources/6/country/all/series/{code}/counterpart-area/WLD/time/all/data'
                        '?format=json&per_page=20000', ids_reply)
        values = {}
        for row in rows:
            # Each row lists what it is about, such as Country = GHA and Time = YR2025.
            key = {v['concept']: v['id'] for v in row['variable']}
            values[key['Country'], int(key['Time'].removeprefix('YR'))] = row['value']
        return values

    # Names, regions and groups come from a separate list of countries.
    info = {c['id']: c for c in get_rows(f'{API}/country?format=json&per_page=400', plain_reply)}
    gone = set(countries) - set(info)
    require(not gone, f'Countries missing from the World Bank list: {sorted(gone)}')
    # Five series at a time, because 40 one after another is slow.
    with ThreadPoolExecutor(5) as pool:
        columns = dict(zip(IDS_SERIES, pool.map(series, IDS_SERIES.values())))
    table = to_table(columns, countries, ['ISO_Code', 'Year']).reset_index()

    # The data year is the last one with real debt totals. Later years hold only payments that are already scheduled.
    data_year = table.loc[table['Ext_Debt_Total_USD'].notna(), 'Year'].max()
    table = table[table['Year'].between(FIRST_YEAR, data_year + 1)].reset_index(drop=True)
    table['Data_Status'] = 'Actual'
    table.loc[table['Year'] > data_year, 'Data_Status'] = 'Scheduled (future debt service)'
    country = table['ISO_Code'].map(info)
    table['Country'] = country.map(lambda c: c['name'].strip())
    for column, field in {'Region': 'region', 'Income_Group': 'incomeLevel', 'Lending_Type': 'lendingType'}.items():
        table[column] = country.map(lambda c: c[field]['value'].strip())
    return table[['Country', 'ISO_Code', 'Region', 'Income_Group', 'Lending_Type', 'Year', 'Data_Status', *IDS_SERIES]]


def fetch_extra(countries, last_year):
    """The five extra indicators: one row per country and year."""
    columns = {}
    for name, code in EXTRA_SERIES.items():
        source = '&source=3' if code.startswith('GOV_WGI') else ''   # governance data is in its own database
        rows = get_rows(f'{API}/country/all/indicator/{code}?format=json&date={FIRST_YEAR}:{last_year}'
                        f'&per_page=20000{source}', plain_reply)
        columns[name] = {(r['countryiso3code'], int(r['date'])): r['value'] for r in rows}
    return to_table(columns, countries, ['country_code', 'year']).reset_index()


def oghist_sheets(content):
    """The cells of every sheet. The file's bytes also change when it is only saved again."""
    try:
        sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, header=None)
    except Exception as error:   # the reader raises many kinds of error on a file that is not a workbook
        require(False, f'OGHIST is not a readable workbook: {error}')
    require(OGHIST_SHEET in sheets, f'OGHIST has no sheet called {OGHIST_SHEET}')
    return sheets


# --- snapshots ---

def latest(home):
    """{source: its newest snapshot}. The names are UTC times, so the last name is the newest.
    They start with a digit, which leaves out the lock file Excel makes next to an open workbook."""
    found = {source: sorted((Path(home) / 'snapshots' / source).glob(f'[0-9]*{suffix}')) for source, suffix in SUFFIX.items()}
    return {source: paths[-1] for source, paths in found.items() if paths}


def same_content(source, old, new):
    """Is the data the same? Workbooks are compared by their cells, because saving one again changes its bytes."""
    if source != 'oghist':
        return old == new   # our own CSV: always the same order and format
    before, after = oghist_sheets(old), oghist_sheets(new)
    return before.keys() == after.keys() and all(before[name].equals(after[name]) for name in before)


def write(path, content, commit):
    """Write under a name of its own first, so an unfinished or overlapping write never looks like a finished file.

    `commit` gives the file its real name in one step: os.replace overwrites, os.link fails if the name is taken.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f'{path.name}.{uuid.uuid4().hex}.part')
    try:
        part.write_bytes(content)
        commit(part, path)
    finally:
        part.unlink(missing_ok=True)


def download(home, now=None):
    """Fetch all three sources, then save the ones that changed. Returns the new snapshots."""
    home, now = Path(home), now or pd.Timestamp.now(tz='UTC')
    countries = pd.read_csv(home / 'datasets/watchlist_2026.csv')['country_code'].tolist()
    ids = fetch_ids(countries)
    data_year = ids.loc[ids['Data_Status'] == 'Actual', 'Year'].max()
    content = {'ids': ids.to_csv(index=False).encode(),
               'extra': fetch_extra(countries, data_year).to_csv(index=False).encode(),
               'oghist': get(OGHIST_URL)}
    oghist_sheets(content['oghist'])   # stops here if it is not the workbook we expect

    # Nothing is saved until every source has arrived and looks complete.
    before, new = latest(home), {}
    for source, data in content.items():
        if source in before and same_content(source, before[source].read_bytes(), data):
            continue
        path = home / 'snapshots' / source / f'{now.tz_convert("UTC"):%Y%m%dT%H%M%SZ}{SUFFIX[source]}'
        try:
            write(path, data, commit=os.link)
        except FileExistsError:   # another download started in the same second
            raise CheckFailed(f'{path} already exists, and snapshots are never overwritten') from None
        new[source] = path
    return new


# --- is a rebuild due? ---

def changed(home):
    """Sources whose newest snapshot differs from the one in the last rebuild. A failed rebuild marks nothing, so it stays due."""
    record = Path(home) / 'snapshots/rebuilt.json'
    rebuilt = json.loads(record.read_text()) if record.exists() else {}

    def is_new(source, path):
        """Does this snapshot hold other data than the one used in the last rebuild?"""
        used = path.with_name(rebuilt[source]) if source in rebuilt else None
        if used is None or not used.exists():
            return True
        # Another name can still be the same data: a change that was undone again.
        return used != path and not same_content(source, used.read_bytes(), path.read_bytes())

    return [source for source, path in latest(home).items() if is_new(source, path)]


def mark_rebuilt(home, used):
    """Call after a successful rebuild, with the snapshots it read (from `latest`)."""
    record = json.dumps({s: Path(p).name for s, p in used.items()}, indent=2).encode()
    write(Path(home) / 'snapshots/rebuilt.json', record, commit=os.replace)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('step', choices=['download'])
    parser.parse_args()
    for source, path in download(HOME).items():
        print(f'New snapshot of {source}: {path}')
    print('Changed since the last rebuild:', ', '.join(changed(HOME)) or 'nothing')
