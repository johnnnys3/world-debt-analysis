"""Cleaning: the raw debt file + the income classifications -> debt_cleaned.

Uses today's raw files in datasets/, and copies of them with one thing broken. Never the snapshots:
the World Bank has revised that data, so it does not give the current debt_cleaned.csv.
"""
from pathlib import Path

import pandas as pd
import pytest

from pipeline import checks, cleaning

DATASETS = Path(__file__).parent.parent / 'capstone/datasets'
RAW_IDS = DATASETS / 'Developing_Countries_WB_Debt_2000_2026.csv'
RAW_OGHIST = DATASETS / 'OGHIST_2026_10_08.xlsx'
SHEET = 'Country Analytical History'
YEAR_ROW, FIRST_COUNTRY_ROW = 5, 6   # where the sheet keeps its calendar years and its first country


# The raw files as tables that a test can break. The debt file stays text, so no number changes on the way.
@pytest.fixture
def ids():
    return pd.read_csv(RAW_IDS, dtype=str, keep_default_na=False)


@pytest.fixture
def sheet():
    return pd.read_excel(RAW_OGHIST, sheet_name=SHEET, header=None)


@pytest.fixture
def clean(tmp_path):
    """Save the tables given (or use the real files) and clean them."""
    def run(ids=None, sheet=None):
        ids_path, oghist_path = RAW_IDS, RAW_OGHIST
        if ids is not None:
            ids_path = tmp_path / 'ids.csv'
            ids.to_csv(ids_path, index=False)
        if sheet is not None:
            oghist_path = tmp_path / 'oghist.xlsx'
            sheet.to_excel(oghist_path, sheet_name=SHEET, header=False, index=False)
        return cleaning.clean(ids_path, oghist_path)
    return run


def row_of(sheet, code):
    """The sheet row of a country."""
    return sheet.index[sheet[0] == code][0]


def column_of(sheet, year):
    """The sheet column of a calendar year."""
    return sheet.columns[sheet.loc[YEAR_ROW] == year][0]


# --- requirement 5: the published method ---

def test_todays_raw_files_give_the_current_cleaned_file(clean):
    assert clean().to_csv(index=False).encode() == (DATASETS / 'debt_cleaned.csv').read_bytes()


def test_the_order_of_the_raw_rows_does_not_matter(clean, ids):
    """The download is sorted by country code, the current file by country name."""
    ids = ids.sort_values(['ISO_Code', 'Year'], ascending=False)
    assert clean(ids=ids).to_csv(index=False).encode() == (DATASETS / 'debt_cleaned.csv').read_bytes()


def test_stray_spaces_do_not_split_a_country(clean, ids):
    """Gaps are filled per country, so 'Ghana ' and 'Ghana' must count as one."""
    odd = ids.Year.astype(int) % 2 == 1
    ids.loc[odd, ['Country', 'ISO_Code']] += ' '
    assert clean(ids=ids).to_csv(index=False).encode() == (DATASETS / 'debt_cleaned.csv').read_bytes()


def with_a_new_data_year(ids):
    """2026 becomes a real year (a copy of 2025), and 2027 holds the scheduled payments."""
    past, scheduled = ids[ids.Year <= '2025'], ids[ids.Year == '2026']
    return pd.concat([past, past[past.Year == '2025'].assign(Year='2026'), scheduled.assign(Year='2027')])


def test_a_new_data_year_is_kept_and_scheduled_years_are_not(clean, ids, sheet):
    """The notebook has 2025 written in. The module must read the data year from the file."""
    # Give the income sheet a 2026 column too: a copy of 2025 with the year in its header changed.
    sheet[len(sheet.columns)] = sheet[column_of(sheet, 2025)].replace({2025: 2026})
    cleaned = clean(ids=with_a_new_data_year(ids), sheet=sheet)
    assert cleaned.year.max() == 2026
    assert (cleaned.year == 2026).sum() == 120
    assert set(cleaned.data_status) == {'Actual'}


# --- requirement 6: stop on a bad debt file ---

def duplicate_row(ids):
    return pd.concat([ids, ids[(ids.ISO_Code == 'GHA') & (ids.Year == '2010')]])


def blank_code(ids):
    ids.loc[(ids.ISO_Code == 'GHA') & (ids.Year == '2010'), 'ISO_Code'] = ''
    return ids


def blank_name(ids):
    ids.loc[(ids.ISO_Code == 'GHA') & (ids.Year == '2010'), 'Country'] = '  '
    return ids


def country_without_values(ids):
    """Rows without any debt figures are dropped, so without a check Ghana would silently disappear."""
    ids.loc[ids.ISO_Code == 'GHA', ids.columns[7:]] = ''
    return ids


@pytest.mark.parametrize('fault, message', [
    (duplicate_row, 'GHA'), (blank_code, 'blank'), (blank_name, 'blank'), (country_without_values, 'GHA'),
])
def test_a_bad_debt_file_stops_the_run(clean, ids, fault, message):
    with pytest.raises(checks.CheckFailed, match=message):
        clean(ids=fault(ids))


# --- requirement 6: stop on an incomplete income sheet ---
# Gaps are filled with the nearest label, so without these checks a broken sheet gives wrong labels, not an error.

def no_countries(sheet):
    """Only the header rows are left."""
    return sheet.iloc[:FIRST_COUNTRY_ROW]


def country_missing(sheet):
    return sheet.drop(index=row_of(sheet, 'GHA'))


def country_twice(sheet):
    return pd.concat([sheet, sheet[sheet[0] == 'GHA']])


def country_never_labelled(sheet):
    """'..' is how the sheet writes 'no label'."""
    sheet.loc[row_of(sheet, 'GHA'), 2:] = '..'
    return sheet


def year_missing(sheet):
    return sheet.drop(columns=column_of(sheet, 2010))


def year_empty(sheet):
    sheet.loc[FIRST_COUNTRY_ROW:, column_of(sheet, 2025)] = '..'
    return sheet


def unknown_label(sheet):
    sheet.loc[row_of(sheet, 'GHA'), column_of(sheet, 2010)] = 'XX'
    return sheet


def header_moved(sheet):
    """An extra row on top, so nothing is in the row where the code looks for it."""
    return pd.concat([sheet.iloc[:1], sheet])


@pytest.mark.parametrize('fault, message', [
    (no_countries, 'OGHIST'), (country_missing, 'GHA'), (country_twice, 'GHA'), (country_never_labelled, 'GHA'),
    (year_missing, '2010'), (year_empty, '2025'), (unknown_label, 'XX'), (header_moved, 'OGHIST'),
])
def test_an_incomplete_income_sheet_stops_the_run(clean, sheet, fault, message):
    with pytest.raises(checks.CheckFailed, match=message):
        clean(sheet=fault(sheet))


@pytest.mark.parametrize('unlabelled, stops', [(4, False), (5, True)])
def test_a_few_missing_labels_are_filled_but_no_more_than_four(clean, sheet, unlabelled, stops):
    """Four is the most in any year since 2000. All of these had the same label in 2009 and 2010."""
    codes = ['ETH', 'KEN', 'AFG', 'BGD', 'BRA'][:unlabelled]
    sheet.loc[sheet[0].isin(codes), column_of(sheet, 2010)] = '..'
    if stops:
        with pytest.raises(checks.CheckFailed, match='2010'):
            clean(sheet=sheet)
    else:
        assert clean(sheet=sheet).to_csv(index=False).encode() == (DATASETS / 'debt_cleaned.csv').read_bytes()


def test_a_new_data_year_without_income_labels_stops_the_run(clean, ids):
    """The debt data can be a year ahead of the income sheet. Copying last year's labels would hide that."""
    with pytest.raises(checks.CheckFailed, match='2026'):
        clean(ids=with_a_new_data_year(ids))
