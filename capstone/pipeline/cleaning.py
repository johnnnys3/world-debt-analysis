"""Clean the raw debt file and add the historical income groups. The same method as notebooks/Cleaning.ipynb.

    debt = clean(ids_path, oghist_path)   # one row per country and year

It only reads. Saving and publishing the result is up to the caller.
"""
from pathlib import Path

import numpy as np
import pandas as pd

from . import settings
from .checks import require
from .yearly import OGHIST_SHEET, oghist_sheets

# Read as text, and stripped of stray spaces.
TEXT = ['Country', 'ISO_Code', 'Region', 'Income_Group', 'Lending_Type', 'Data_Status']
# A row with none of these has no debt data at all.
CORE = ['Ext_Debt_Total_USD', 'Short_Term_Debt_USD', 'Interest_Payments_USD', 'IMF_Credit_USD']
# Blank here means the country has none of this debt.
ZERO = ['Debt_Bonds_USD', 'Ext_Debt_Private_PNG_USD', 'Debt_Commercial_Banks_USD', 'Debt_IDA_USD', 'Debt_Forgiveness_USD']
# Amounts where a gap of up to two years is filled with a straight line.
INTERPOLATE = ['Ext_Debt_Total_USD', 'Ext_Debt_Public_PPG_USD', 'Short_Term_Debt_USD',
               'Debt_Multilateral_USD', 'Debt_Bilateral_USD', 'Debt_Service_Total_USD',
               'Interest_Payments_USD', 'Interest_Public_PPG_USD', 'Principal_Public_PPG_USD',
               'Principal_Repayments_LT_USD', 'GNI_USD', 'Exports_GS_USD',
               'Reserves_USD', 'Remittances_USD', 'FDI_Inflows_USD']
# Ratio: the two amounts it is made of, for years where the World Bank left the ratio blank.
RATIOS = {'Ext_Debt_pct_GNI': ('Ext_Debt_Total_USD', 'GNI_USD'),
          'Ext_Debt_pct_Exports': ('Ext_Debt_Total_USD', 'Exports_GS_USD'),
          'Debt_Service_pct_GNI': ('Debt_Service_Total_USD', 'GNI_USD'),
          'Debt_Service_pct_Exports': ('Debt_Service_Total_USD', 'Exports_GS_USD'),
          'Reserves_pct_Ext_Debt': ('Reserves_USD', 'Ext_Debt_Total_USD')}

NAMES = {
    'Country': 'country',
    'ISO_Code': 'country_code',
    'Region': 'region',
    'Income_Group': 'income_group',
    'Lending_Type': 'lending_type',
    'Year': 'year',
    'Data_Status': 'data_status',
    # Debt amounts (USD)
    'Ext_Debt_Total_USD': 'total_external_debt_usd',
    'Ext_Debt_Public_PPG_USD': 'public_debt_usd',
    'Ext_Debt_Private_PNG_USD': 'private_debt_usd',
    'Short_Term_Debt_USD': 'short_term_debt_usd',
    'IMF_Credit_USD': 'imf_loans_usd',
    'Debt_Multilateral_USD': 'multilateral_debt_usd',
    'Debt_Bilateral_USD': 'bilateral_debt_usd',
    'Debt_Bonds_USD': 'bond_debt_usd',
    'Debt_Commercial_Banks_USD': 'commercial_bank_debt_usd',
    'Debt_IDA_USD': 'ida_debt_usd',
    # Debt ratios (%)
    'Ext_Debt_pct_GNI': 'debt_pct_of_gni',
    'Ext_Debt_pct_Exports': 'debt_pct_of_exports',
    'Concessional_Debt_pct_Total': 'low_interest_debt_pct',
    'Short_Term_pct_Total': 'short_term_debt_pct',
    # Debt payments
    'Debt_Service_Total_USD': 'total_debt_payments_usd',
    'Debt_Service_pct_Exports': 'debt_payments_pct_of_exports',
    'Debt_Service_pct_GNI': 'debt_payments_pct_of_gni',
    'Interest_Payments_USD': 'interest_payments_usd',
    'Interest_Public_PPG_USD': 'interest_on_public_debt_usd',
    'Principal_Public_PPG_USD': 'principal_paid_public_debt_usd',
    'Principal_Repayments_LT_USD': 'long_term_principal_repaid_usd',
    # New borrowing and flows
    'Disbursements_LT_USD': 'new_loan_money_received_usd',
    'Net_Debt_Flows_USD': 'net_debt_flows_usd',
    'New_Commitments_PPG_USD': 'new_loans_signed_usd',
    'Avg_Interest_New_Commitments_pct': 'avg_interest_new_loans_pct',
    'Avg_Maturity_New_Commitments_yrs': 'avg_repayment_period_new_loans_yrs',
    'Grace_Period_New_Commitments_yrs': 'avg_grace_period_new_loans_yrs',
    'Grant_Element_New_Commitments_pct': 'grant_element_new_loans_pct',
    # Arrears and relief
    'Principal_Arrears_LT_USD': 'unpaid_principal_usd',
    'Interest_Arrears_LT_USD': 'unpaid_interest_usd',
    'Debt_Forgiveness_USD': 'debt_forgiven_usd',
    # Reserves and currency
    'Reserves_USD': 'foreign_reserves_usd',
    'Reserves_pct_Ext_Debt': 'reserves_pct_of_debt',
    'Reserves_Months_Imports': 'reserves_months_of_imports',
    'USD_Share_of_Debt_pct': 'debt_in_usd_pct',
    'Euro_Share_of_Debt_pct': 'debt_in_euro_pct',
    # Economy
    'Remittances_USD': 'remittances_usd',
    'FDI_Inflows_USD': 'foreign_investment_inflows_usd',
    'GNI_USD': 'gni_usd',
    'Exports_GS_USD': 'exports_usd',
}

# How the income sheet is laid out, and what its codes mean.
YEAR_ROW, FIRST_COUNTRY_ROW = 5, 6
INCOME_GROUPS = {'L': 'Low income', 'LM': 'Lower middle income', 'LM*': 'Lower middle income',   # * is a footnote
                 'UM': 'Upper middle income', 'H': 'High income'}
NO_LABEL = '..'


def clean_debt(raw):
    """The debt figures: keep the real years, fill the gaps that can be filled, and rename the columns."""
    # Strip first: 'Ghana ' and 'Ghana' are one country, and a name of only spaces is blank.
    raw = raw.assign(**{column: raw[column].str.strip().replace('', np.nan) for column in TEXT})
    keys = raw[['Country', 'ISO_Code', 'Year']]
    require(keys.notna().all(axis=None), 'The debt file has a blank country, country code or year')
    twice = keys.loc[raw.duplicated(['ISO_Code', 'Year']), 'ISO_Code']
    require(twice.empty, f'The debt file has the same country and year twice: {sorted(set(twice))}')

    # Later years hold only payments that are already scheduled.
    debt = raw[raw['Data_Status'] == 'Actual'].sort_values(['Country', 'Year'])
    # Timor-Leste had no debt before 2012, so its blanks are zeros.
    timor = (debt['ISO_Code'] == 'TLS') & (debt['Year'] < 2012)
    # The first 7 columns say which row it is; the rest are figures.
    figures = debt.columns[7:]
    debt.loc[timor, figures] = debt.loc[timor, figures].fillna(0)
    debt = debt.dropna(subset=CORE, how='all')
    # Syria has no debt total before 2008.
    debt = debt[~((debt['ISO_Code'] == 'SYR') & (debt['Year'] < 2008))].copy()
    gone = set(raw['ISO_Code']) - set(debt['ISO_Code'])
    require(not gone, f'The debt file has no debt figures for {sorted(gone)}')

    debt[ZERO] = debt[ZERO].fillna(0)
    # Per country, so a gap is never filled with another country's values. 'inside' means only between two known
    # values, and limit=2 means that a longer gap is filled for its first two years only.
    debt[INTERPOLATE] = (debt.groupby('Country')[INTERPOLATE]
                         .transform(lambda x: x.interpolate(limit=2, limit_area='inside')))
    for ratio, (part, whole) in RATIOS.items():
        debt[ratio] = debt[ratio].fillna(debt[part] / debt[whole] * 100)
    # Dividing by zero gives infinity: treat it as missing.
    return debt.rename(columns=NAMES).replace([np.inf, -np.inf], np.nan)


def income_groups(sheet, countries, years):
    """The World Bank's label for each country in each year: one row per country, one column per year."""
    header = sheet.iloc[YEAR_ROW]
    # Year -> its column in the sheet.
    columns = {year: column for column, year in header.items() if year in years}
    gone = sorted(set(years) - set(columns))
    require(not gone, f'OGHIST has no column for {gone}')
    rows = sheet.iloc[FIRST_COUNTRY_ROW:]
    rows = rows[rows[0].isin(countries)].set_index(0)
    gone = sorted(set(countries) - set(rows.index))
    require(not gone, f'OGHIST has no row for {gone}')
    twice = sorted(set(rows.index[rows.index.duplicated()]))
    require(not twice, f'OGHIST has more than one row for {twice}')

    # From here on the columns are named by year.
    codes = rows[[columns[year] for year in years]].set_axis(years, axis=1).replace(NO_LABEL, np.nan)
    unknown = sorted(set(codes.stack().dropna().astype(str)) - set(INCOME_GROUPS))
    require(not unknown, f'OGHIST has unknown income labels: {unknown}')
    never = sorted(codes.index[codes.isna().all(axis=1)])
    require(not never, f'OGHIST has no label in any year for {never}')
    # A few gaps are normal, such as Serbia before it was a separate country. Many mean a broken sheet.
    missing = codes.isna().sum()
    missing = missing[missing > settings.MAX_UNLABELLED_COUNTRIES].to_dict()
    require(not missing, f'OGHIST has too many countries without a label (limit {settings.MAX_UNLABELLED_COUNTRIES}): {missing}')
    # Fill each gap with the label from the year before, or else the year after.
    return codes.apply(lambda year: year.map(INCOME_GROUPS)).ffill(axis=1).bfill(axis=1)


def clean(ids_path, oghist_path):
    """The whole cleaning step: one row per country and year."""
    debt = clean_debt(pd.read_csv(ids_path, dtype=dict.fromkeys(TEXT, str)))
    sheet = oghist_sheets(Path(oghist_path).read_bytes())[OGHIST_SHEET]
    # The debt file gives today's income group for every year. Use the group of that year instead.
    groups = income_groups(sheet, sorted(set(debt['country_code'])), sorted(set(debt['year'])))
    debt['income_group'] = [groups.at[key] for key in zip(debt['country_code'], debt['year'])]
    debt['long_term_debt_usd'] = debt['total_external_debt_usd'] - debt['short_term_debt_usd']
    # Only governments borrow from the IMF, so those loans are public debt.
    debt['public_debt_usd'] = debt['public_debt_usd'] + debt['imf_loans_usd']
    return debt.reset_index(drop=True)
