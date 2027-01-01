#!/usr/bin/env python3
"""Build the World Debt Analysis report pages (PBIR) into a Power BI project, in the order of the notebooks.

Usage:
    python capstone/export_powerbi.py                                   # 1. fresh data, incl. the Charts sheet
    python capstone/build_world_debt_report.py capstone/Archive.zip    # 2. build the pages

Archive.zip = the PBIP project saved from Power BI Desktop (WORLD DEBT ANALYSIS.pbip + .Report + .SemanticModel).
Creates, next to the archive:
    WORLD_DEBT_ANALYSIS_BUILT/      open WORLD DEBT ANALYSIS.pbip in Power BI Desktop, then Home -> Refresh
    WORLD_DEBT_ANALYSIS_BUILT.zip

6 dashboard pages, each: header strip with the takeaway, a row of headline-number cards, then two rows of charts.
  1 What happened (Main.ipynb intro, forgiveness, shocks)   2 Who owes what (Parts 1-5)
  3 Why countries fall behind (Parts 6, 7, 9, 10: diagnostic)   4 Ghana (Part 8)   5 What's coming (Prediction.ipynb)   6 What to do
Most charts and the cards read the 'Charts' table (one visual = one Chart value), so numbers match the notebook.
The script adds that table to the semantic model if it's missing, and a dashboard theme to the report.
Standard library only; every field is checked against the model before anything is written.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import uuid
import zipfile
from pathlib import Path

# Fixed on purpose: ids are made from this and a label, so every build gives the same ids.
NAMESPACE = uuid.UUID('1e19e9e4-7f9a-4e2b-9c75-2a7f3b89c4a1')
# The file format versions that Power BI Desktop writes.
PAGE_SCHEMA = 'https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.1.0/schema.json'
VISUAL_SCHEMA = 'https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.14.0/schema.json'
PAGES_SCHEMA = 'https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.1.0/schema.json'
# Power BI's own numbers for its aggregations.
AGG = {'sum': 0, 'avg': 1, 'min': 3, 'max': 4, 'median': 6}

# Charts sheet written by export_powerbi.py: (column, TMDL dataType, Power Query type)
CHARTS_COLUMNS = [('Chart', 'string', 'type text'), ('Year', 'int64', 'Int64.Type'), ('Label', 'string', 'type text'),
                  ('Part', 'string', 'type text'), ('Value', 'double', 'type number')]


def stable_id(label: str, length: int = 20) -> str:
    """The same label always gives the same id, so rebuilding does not rename every page and visual."""
    return uuid.uuid5(NAMESPACE, label).hex[:length]


# ---------- fields: ('col' | 'measure' | 'sum' | 'avg' | ..., table, field) ----------

def _column(table, field):
    """Power BI's way of writing table[field]."""
    return {'Expression': {'SourceRef': {'Entity': table}}, 'Property': field}


def field_expr(f):
    """A field tuple as the JSON that Power BI expects."""
    kind, table, field = f[:3]
    if kind == 'col':
        return {'Column': _column(table, field)}
    if kind == 'measure':
        return {'Measure': _column(table, field)}
    return {'Aggregation': {'Expression': {'Column': _column(table, field)}, 'Function': AGG[kind]}}


def projection(f, active=False):
    """One field in a visual. An optional fourth item in the tuple is the name shown to the reader."""
    kind, table, field = f[:3]
    ref = f'{table}.{field}' if kind in ('col', 'measure') else f'{kind.title()}({table}.{field})'
    item = {'field': field_expr(f), 'queryRef': ref, 'nativeQueryRef': field, 'displayName': f[3] if len(f) > 3 else field}
    if active:
        item['active'] = True
    return item


def literal(v):
    """A constant in a filter: whole numbers end in L, and text is quoted with any quotes inside it doubled."""
    return {'Literal': {'Value': f'{v}L' if isinstance(v, int) else "'" + str(v).replace("'", "''") + "'"}}


def in_filter(name, table, field, values):
    """Visual-level filter: table[field] is one of values."""
    return {'name': name, 'field': {'Column': _column(table, field)}, 'type': 'Categorical',
            'filter': {'Version': 2, 'From': [{'Name': 'f', 'Entity': table, 'Type': 0}],
                       'Where': [{'Condition': {'In': {
                           'Expressions': [{'Column': {'Expression': {'SourceRef': {'Source': 'f'}}, 'Property': field}}],
                           'Values': [[literal(v)] for v in values]}}}]}}


def text_prop(s):
    """A text setting, such as a title. Quotes inside it are doubled."""
    return {'expr': {'Literal': {'Value': "'" + s.replace("'", "''") + "'"}}}


# ---------- visual specs ----------
# A spec is a dict: type, title, pos (x, y, w, h), roles {role: [field, ...]},
# optional: where {(table, field): [values]}, sort (field, 'Ascending'|'Descending'), text (textbox only).

def chart(name, **spec):
    """Visual on the Charts table, filtered to one notebook chart."""
    spec.setdefault('where', {})[('Charts', 'Chart')] = [name]
    spec.setdefault('title', name)
    return spec


def bars(name, pos, ascending=False, part=False, kind='clusteredBarChart'):
    """Ranked bar chart from the Charts table (Label on the axis, Value as the bar)."""
    roles = {'Category': [('col', 'Charts', 'Label', 'Name')], 'Y': [('sum', 'Charts', 'Value', 'Value')]}
    if part:
        roles['Series'] = [('col', 'Charts', 'Part', 'Type')]
    return chart(name, type=kind, pos=pos, roles=roles,
                 sort=(('sum', 'Charts', 'Value'), 'Ascending' if ascending else 'Descending'))


def trend(table, y, pos, title, kind='lineChart', series=None, where=None):
    """One value per year, oldest first. `series`: the column that splits it into lines or colours."""
    roles = {'Category': [('col', table, 'Year')], 'Y': [('sum', table, y)]}
    if series:
        roles['Series'] = [('col', table, series)]
    return {'type': kind, 'title': title, 'pos': pos, 'roles': roles, 'where': where or {},
            'sort': (('col', table, 'Year'), 'Ascending')}


def card(field, title, pos, decimals=0):
    """One big number from a field of the model. kpi() below does the same from the Charts table."""
    return {'type': 'card', 'title': title, 'pos': pos, 'roles': {'Values': [field]}, 'decimals': decimals}


def table(fields, title, pos, where=None, sort=None):
    """A plain table with the given fields as columns."""
    return {'type': 'tableEx', 'title': title, 'pos': pos, 'roles': {'Values': fields}, 'where': where or {}, 'sort': sort}


def header(title, takeaway):
    """Page title + one plain-language takeaway, across the top."""
    return {'type': 'textbox', 'pos': (24, 8, 1872, 76), 'text': [(title, '18pt', 'bold'), (takeaway, '11pt', None)]}


def grid(cols, rows, top=120, gap=20, left=24, width=1872, bottom=1060):
    """Positions for a cols x rows grid under the header, left to right, top to bottom."""
    w = (width - gap * (cols - 1)) / cols
    h = (bottom - top - gap * (rows - 1)) / rows
    return [(round(left + c * (w + gap)), round(top + r * (h + gap)), round(w), round(h))
            for r in range(rows) for c in range(cols)]


def kpi(label, pos, title=None):
    """Headline-number card from the Charts table (Chart = 'KPI'). Counts of countries show whole numbers."""
    decimals = 0 if label.startswith('Countries') else 2 if '($tn)' in label else 1
    return {'type': 'card', 'title': title or label, 'pos': pos, 'roles': {'Values': [('sum', 'Charts', 'Value', title or label)]},
            'decimals': decimals,
            'where': {('Charts', 'Chart'): ['KPI'], ('Charts', 'Label'): [label]}}


def slicer(field, title, pos):
    """A dropdown that filters the whole page."""
    return {'type': 'slicer', 'title': title, 'pos': pos, 'roles': {'Values': [field]}}


# Dashboard grid on a 1920 x 1080 page: header strip, card row, then two rows of charts.
CARDS_TOP, CARDS_H, CHARTS_TOP = 92, 120, 232


def cards_row(n, width=1872):
    """Positions for n cards in the row under the header."""
    return grid(n, 1, top=CARDS_TOP, bottom=CARDS_TOP + CARDS_H, width=width)


def charts_rows(*cols):
    """Two chart rows; cols = number of charts in row 1 and row 2."""
    h = (1060 - CHARTS_TOP - 20) / 2
    return grid(cols[0], 1, top=CHARTS_TOP, bottom=CHARTS_TOP + h) + grid(cols[1], 1, top=CHARTS_TOP + h + 20)


def page_specs():
    """Every page as (key, name, visuals), in the order of the report.

    The takeaways and some titles have numbers and years written in. Check them when the data changes.
    """
    # Shorthands: C + ('Region',) is a column of Countries, and H(column, label) is a sum from History.
    C = ('col', 'Countries')
    H = lambda col, label: ('sum', 'History', col, label)
    ghana_2025 = {('History', 'Country'): ['Ghana'], ('History', 'Year'): [2025]}
    pages = []

    # ----- 1. What happened (Main.ipynb: intro, debt forgiveness, Part 7 trend, Part 10 shocks) -----
    k, g = cards_row(4), charts_rows(2, 3)
    pages.append(('what-happened', 'What happened', [
        header('What happened to debt, 2000–2025',
               'Debt fell sharply in 2002–08 when rich countries forgave loans, jumped in 2020 with COVID, and is now lower again. '
               'But more countries spend a big share of their export earnings repaying it.'),
        kpi('Total debt 2025 ($tn)', k[0], 'Total owed in 2025 ($ trillion)'),
        kpi('Typical debt 2025 (% of GNI)', k[1], 'Debt vs size of economy, 2025 (%)'),
        kpi('Debt forgiven 2005–06 ($bn)', k[2], 'Debt forgiven in 2005–06 ($ billion)'),
        kpi('Countries spending 15%+ of exports on debt (2025)', k[3], 'Countries using 15%+ of export earnings on debt'),
        trend('Yearly', 'Typical debt (% of GNI)', g[0], 'How big is debt compared with the economy? (typical country, %)'),
        chart('Debt by income group', type='lineChart', pos=g[1], title='Poorer vs richer countries: debt compared with the economy (%)',
              roles={'Category': [('col', 'Charts', 'Year')], 'Y': [('sum', 'Charts', 'Value', 'Debt (%)')],
                     'Series': [('col', 'Charts', 'Label', 'Income group')]}, sort=(('col', 'Charts', 'Year'), 'Ascending')),
        trend('Yearly', 'Debt forgiven ($bn)', g[2], 'Debt forgiven each year ($ billion)', kind='clusteredColumnChart'),
        trend('Yearly', 'Typical debt payments (% of exports)', g[3], 'Share of export earnings spent on repaying debt (typical country, %)'),
        trend('Yearly', 'Typical economy growth (%)', g[4], 'Economic growth each year; crisis years in colour (%)',
              kind='clusteredColumnChart', series='Shock'),
    ]))

    # ----- 2. Who owes what (Main.ipynb Parts 1-5, 2016-2025) -----
    k, g = cards_row(4), charts_rows(3, 4)
    pages.append(('who-owes-what', 'Who owes what', [
        header('Who owes the money, who lent it, and when is it due? (2016–2025)',
               'Governments do most of the borrowing, and more of it now comes from bond investors, the most expensive lender. '
               'About a quarter of all debt is due within a year, half of it China\'s trade credit. '
               '11 countries do not have enough savings to pay what is due within a year.'),
        kpi('Owed to bond investors (% of government debt)', k[0], 'Government debt owed to bond investors (%)'),
        kpi('Borrowed by governments (%)', k[1], 'Debt borrowed by governments, not companies (%)'),
        kpi('Long-term debt (%)', k[2], 'Debt not due for more than a year (%)'),
        kpi('Countries with debt over 100% of GNI', k[3], 'Countries that owe more than their economy makes in a year'),
        bars('Top 10 debt 2016–25', g[0]) | {'title': 'Countries with the most debt compared with their economy (%)'},
        {'type': 'hundredPercentStackedColumnChart', 'title': 'Who governments borrow from, year by year (bonds: 24% → 41%)', 'pos': g[1],
         'roles': {'Category': [('col', 'Lenders', 'Year')], 'Y': [('sum', 'Lenders', 'Owed ($bn)', 'Share owed')],
                   'Series': [('col', 'Lenders', 'Lender')]}, 'sort': (('col', 'Lenders', 'Year'), 'Ascending')},
        chart('Short vs long by year', type='hundredPercentStackedColumnChart', pos=g[2],
              title='When is the debt due? Share due within a year, year by year (13% → 26%)',
              roles={'Category': [('col', 'Charts', 'Year')], 'Y': [('sum', 'Charts', 'Value', 'Share of all debt')],
                     'Series': [('col', 'Charts', 'Part', 'When it is due')]},
              sort=(('col', 'Charts', 'Year'), 'Ascending')),
        bars('Top 10: who borrowed', g[3], part=True, kind='barChart') | {'title': 'Most indebted countries: government vs company debt (%)'},
        bars('Region: who borrowed', g[4], part=True, kind='barChart') | {'title': 'By region: government vs company debt (%)'},
        bars('Top 10 short-term debt', g[5], part=True, kind='barChart') | {
            'title': 'Countries with the most debt due within a year (% of their debt)'},
        bars('Bottom 10 savings vs short-term debt', g[6], ascending=True) | {
            'title': 'Can savings pay what is due this year? Savings as % of debt due within a year (under 100% = not enough)'},
    ]))

    # ----- 3. Why countries fall behind: diagnostic as a chain of steps (Main.ipynb Parts 6, 7, 9, 10) -----
    k = cards_row(4)
    left_w = 1399  # three of four columns; Step 4 gets the fourth column at full height so all its bars fit
    h = (1060 - CHARTS_TOP - 20) / 2
    left = grid(3, 1, top=CHARTS_TOP, bottom=CHARTS_TOP + h, width=left_w) + grid(3, 1, top=CHARTS_TOP + h + 20, width=left_w)
    g = left[:3] + [(24 + left_w + 20, CHARTS_TOP, 1872 - left_w - 20, 1060 - CHARTS_TOP)] + left[3:]
    step = lambda name, pos, title, x, y, ascending: chart(
        name, type='clusteredColumnChart', pos=pos, title=title,
        roles={'Category': [('col', 'Charts', 'Label', x)], 'Y': [('sum', 'Charts', 'Value', y)]},
        sort=(('sum', 'Charts', 'Value'), 'Ascending' if ascending else 'Descending'))
    overdue_years = chart('Top 10 missing payments: overdue over time', type='clusteredBarChart', pos=g[5],
                          title='Most of them got worse after COVID (% of debt overdue in 2016, 2020, 2025)',
                          roles={'Category': [('col', 'Charts', 'Label', 'Country')], 'Y': [('sum', 'Charts', 'Value', 'Overdue (%)')],
                                 'Series': [('col', 'Charts', 'Year')]},
                          sort=(('sum', 'Charts', 'Value'), 'Descending'))
    overdue_years['where'][('Charts', 'Year')] = [2016, 2020, 2025]
    pages.append(('why', 'Why countries fall behind', [
        header('Why countries fall behind: expensive debt eats export earnings, then savings run out',
               'Steps 1–3: countries grouped as named under each bar; the bar is the typical country (2016–2025). '
               'Step 4: each country that fell behind in 2016–2024, with its savings the year before.'),
        kpi('Cash before falling behind (% of debt)', k[0], 'Savings vs debt, year before missing payments (%)'),
        kpi('Cash when paying normally (% of debt)', k[1], 'Savings vs debt, countries paying on time (%)'),
        kpi('Countries that started missing payments (2016–24)', k[2], 'Countries that started missing payments, 2016–24'),
        kpi('Debt overdue, 2025 ($bn)', k[3], 'Overdue payments, 2025 ($ billion)'),
        step('Interest by bond share', g[0], 'Step 1: countries that owe more to bond investors pay more interest',
             'Countries grouped by share of their debt owed to bond investors', 'Interest rate on new loans (%)', True),
        step('Export burden by interest', g[1], 'Step 2: countries paying more interest spend more of their export earnings on debt',
             'Countries grouped by interest rate on their new loans', 'Export earnings spent on debt payments (%)', True),
        step('Savings by debt level', g[2], 'Step 3: countries with more debt have less savings to cover it',
             'Countries grouped by debt size (debt as % of their economy)', 'Savings as % of debt', False),
        chart('Step 4 savings before falling behind', type='barChart', pos=g[3],
              title='Step 4: savings each country had left the year before it started missing payments (% of its debt). '
                    '10 of 12 had less than a typical country paying on time',
              roles={'Category': [('col', 'Charts', 'Label', 'Country (year it fell behind)')],
                     'Y': [('sum', 'Charts', 'Value', 'Savings as % of debt')],
                     'Series': [('col', 'Charts', 'Part', 'Group')]},
              sort=(('sum', 'Charts', 'Value'), 'Ascending')),
        bars('Top 10 missing payments: overdue 2025', g[4]) | {'title': 'Who is furthest behind now (share of debt overdue, 2025, %)'},
        overdue_years,
        trend('Yearly', 'Typical interest growth (%)', g[6], 'Crises make it worse: interest bills jumped after them (yearly change, %)',
              kind='clusteredColumnChart', series='Shock'),
    ]))

    # ----- 4. Ghana: diagnostic deep dive (Main.ipynb Part 8) -----
    k, g = cards_row(5), charts_rows(3, 3)
    peers = [{'type': 'lineChart', 'title': title, 'pos': p,
              'roles': {'Category': [('col', 'Ghana vs peers', 'Year')], 'Y': [('sum', 'Ghana vs peers', y, label)],
                        'Series': [('col', 'Ghana vs peers', 'Who', 'Who')]},
              'sort': (('col', 'Ghana vs peers', 'Year'), 'Ascending')}
             for (y, label, title), p in zip([
                 ('Debt (% of GNI)', 'Debt vs economy (%)', 'Ghana vs similar countries: debt compared with the economy (%)'),
                 ('Debt payments (% of exports)', 'Export earnings spent on debt (%)', 'Ghana vs similar countries: export earnings spent on debt (%)'),
                 ('Overdue (% of debt)', 'Debt overdue (%)', 'Ghana vs similar countries: share of debt overdue (%)')], g)]
    ghana_card = lambda col, title, pos: {'type': 'card', 'title': title, 'pos': pos,
                                          'roles': {'Values': [H(col, title)]}, 'where': dict(ghana_2025), 'decimals': 1}
    pages.append(('ghana', 'Ghana', [
        header('Ghana: how it got into trouble, and where it stands now',
               'Bond debt went from none (2005) to 43% (2022). In 2019 debt took 36% of export earnings, 3 times similar countries. '
               'Ghana stopped paying in December 2022: low payments now mean missed payments, not strength.'),
        ghana_card('Debt (% of GNI)', 'Debt vs size of economy, 2025 (%)', k[0]),
        ghana_card('Debt payments (% of exports)', 'Export earnings spent on debt, 2025 (%)', k[1]),
        ghana_card('Overdue (% of debt)', 'Share of debt overdue, 2025 (%)', k[2]),
        ghana_card('Reserves (months of imports)', 'Savings: months of imports covered, 2025', k[3]),
        ghana_card('Total debt ($bn)', 'Total foreign debt, 2025 ($ billion)', k[4]),
        *peers,
        {'type': 'hundredPercentStackedColumnChart', 'title': 'Who Ghana borrows from, year by year', 'pos': g[3],
         'roles': {'Category': [('col', 'Lenders', 'Year')], 'Y': [('sum', 'Lenders', 'Owed ($bn)', 'Share owed')],
                   'Series': [('col', 'Lenders', 'Lender')]},
         'where': {('Lenders', 'country_code'): ['GHA']}, 'sort': (('col', 'Lenders', 'Year'), 'Ascending')},
        {'type': 'lineChart', 'title': "Ghana's savings: months of imports it could pay for (under 3 = danger)", 'pos': g[4],
         'roles': {'Category': [('col', 'History', 'Year')], 'Y': [H('Reserves (months of imports)', 'Months of imports')]},
         'where': {('History', 'Country'): ['Ghana']}, 'sort': (('col', 'History', 'Year'), 'Ascending')},
        bars('Ghana and peers 2023–25', g[5], part=True, kind='clusteredColumnChart')
        | {'title': 'Ghana vs neighbours and peers, 2023–25 average (%)'},
    ]))

    # ----- 5. What's coming (Prediction.ipynb Steps 7-13) -----
    k, g = cards_row(5, width=1560), charts_rows(3, 3)
    pages.append(('whats-coming', "What's coming", [
        header("Who may fall behind next? (2026–27)",
               '8 countries get a warning that they may start missing payments. In the past, 45% of such warnings came true, about 5 times the average. '
               'Djibouti and Liberia also have a low-savings warning, and Sri Lanka a high-debt-payments warning.'),
        card(('measure', 'Countries', 'Missed-payment warnings'), 'Countries warned they may miss payments', k[0]),
        card(('measure', 'Countries', 'Warnings that came true (%)'), 'Past warnings that came true (%)', k[1]),
        card(('measure', 'Countries', 'Times more likely than average'), 'Times more likely than an average country', k[2], decimals=1),
        card(('measure', 'Countries', 'Reserves warnings'), 'Countries whose savings may run low', k[3]),
        card(('sum', 'Countries', 'Payments warning', 'Countries'), 'Countries that may spend 20%+ of exports on debt', k[4]),
        slicer(C + ('Region',), 'Region', (1604, CARDS_TOP, 292, CARDS_H)),
        {'type': 'clusteredBarChart', 'title': 'Warned countries: chance-of-trouble score (0–100)', 'pos': g[0],
         'roles': {'Category': [C + ('Country',)], 'Y': [('sum', 'Countries', 'Risk by 2027', 'Score')]},
         'where': {('Countries', 'Level (by 2027)'): ['High (warning)']},
         'sort': (('sum', 'Countries', 'Risk by 2027'), 'Descending')},
        table([C + ('Country',), ('sum', 'Countries', 'Risk by 2027', 'Missing payments score'),
               ('sum', 'Countries', 'Reserves risk 2026', 'Low savings score'), ('sum', 'Countries', 'Payments risk 2026', 'High payments score')],
              'Most at risk: more than one warning (scores 0–100)', g[1],
              where={('Countries', 'Warnings (of 3)'): [2, 3]}, sort=(('sum', 'Countries', 'Risk by 2027'), 'Descending')),
        {'type': 'clusteredColumnChart', 'title': 'How good were past warnings? (1 = always right, 0.5 = a coin toss)', 'pos': g[2],
         'roles': {'Category': [('col', 'Accuracy', 'Predict years', 'Years tested')], 'Y': [('sum', 'Accuracy', 'AUC', 'Accuracy score')]},
         'where': {('Accuracy', 'Warning'): ['Missed payments (by 2027)']}, 'sort': (('col', 'Accuracy', 'Predict years'), 'Ascending')},
        table([C + ('Country',), ('sum', 'Countries', 'Reserves risk 2026', 'Score (0–100)')], 'Savings may run low in 2026', g[3],
              where={('Countries', 'Reserves warning'): [1]}, sort=(('sum', 'Countries', 'Reserves risk 2026'), 'Descending')),
        table([C + ('Country',), ('sum', 'Countries', 'Payments risk 2026', 'Score (0–100)')], 'May spend over 20% of export earnings on debt in 2026', g[4],
              where={('Countries', 'Payments warning'): [1]}, sort=(('sum', 'Countries', 'Payments risk 2026'), 'Descending')),
        table([C + ('Country',), ('sum', 'Countries', 'Overdue now (%)', 'Overdue now (%)'),
               ('sum', 'Countries', 'Still behind by 2027 (%)', 'Similar countries still behind 2 yrs later (%)'),
               ('sum', 'Countries', 'Gets worse by 2027 (%)', 'Got worse (%)')], 'Already behind: what happened to similar countries before', g[5],
              where={('Countries', 'Level (by 2027)'): ['Already behind (5%+ overdue)']},
              sort=(('sum', 'Countries', 'Overdue now (%)'), 'Descending')),
    ]))

    # ----- 6. What to do (each recommendation tied to a number on earlier pages) -----
    tiles = grid(3, 2, top=100)
    recs = [
        ('Keep savings of at least 3 months of imports',
         'The year before missing payments, savings covered 14% of debt vs 36% for countries paying on time. The low-savings warning is the most accurate one.'),
        ('Treat 15–20% of export earnings spent on debt as the danger zone',
         '49 countries are above 15%, double the 24 of 2010. 26 are flagged to go over 20% next year. Ghana hit 36% in 2019, three years before it stopped paying.'),
        ('Borrow from development lenders before bond investors',
         'Bond debt comes with higher interest, and higher interest eats more export earnings. Bonds rose from 24% (2000) to 41% (2025) of government debt.'),
        ('Act early on warned countries',
         'Warned countries fell behind 45% of the time, about 5 times the average. Start with Djibouti, Liberia and Sri Lanka, which also have a second warning. Fiji has two other warnings, for low savings and high debt payments, but a low missed-payments score.'),
        ('Once behind, settle with lenders quickly',
         'About 9 in 10 countries with 10%+ of debt overdue were still behind 2 years later.'),
        ('Build savings in good years',
         'Every crisis (2009, 2015, 2020) pushed debt up as economies shrank. COVID took the typical country from 44% to 53% of its economy in one year.'),
    ]
    pages.append(('what-to-do', 'What to do', [
        header('What should governments and lenders do?', 'Each point is backed by a number on the earlier pages. These are past patterns, not guarantees.'),
        *[{'type': 'textbox', 'pos': p, 'box': True, 'text': [(t, '16pt', 'bold'), (body, '13pt', None)]} for (t, body), p in zip(recs, tiles)],
    ]))
    return pages


# ---------- JSON builders ----------

def make_visual(page_key, spec, tab):
    """Turn one spec into (id, the content of its visual.json). `tab`: its place in the tab and stacking order."""
    vid = stable_id(page_key + '/' + str(tab) + '/' + spec.get('title', spec['type']))
    visual = {'visualType': spec['type'], 'drillFilterOtherVisuals': True}
    # A text box has paragraphs and no query. All the other visuals read fields.
    if spec['type'] == 'textbox':
        visual['objects'] = {'general': [{'properties': {'paragraphs': [
            {'textRuns': [{'value': text, 'textStyle': {'fontSize': size, **({'fontWeight': weight} if weight else {})}}]}
            for text, size, weight in spec['text']]}}]}
        # The theme gives text boxes no frame, so switch it on for the boxes that need one.
        if spec.get('box'):
            on = {'show': {'expr': {'Literal': {'Value': 'true'}}}}
            visual['visualContainerObjects'] = {'background': [{'properties': on}], 'border': [{'properties': on}],
                                                'dropShadow': [{'properties': on}]}
    else:
        query = {'queryState': {role: {'projections': [projection(f, active=(role in ('Category', 'Series')))
                                                       for f in fields]}
                                for role, fields in spec['roles'].items()}}
        if spec.get('sort'):
            field, direction = spec['sort']
            query['sortDefinition'] = {'sort': [{'field': field_expr(field), 'direction': direction}], 'isDefaultSort': False}
        visual['query'] = query
        if spec['type'] == 'card':
            visual['objects'] = {'labels': [{'properties': {'labelPrecision': {'expr': {'Literal': {'Value': f"{spec.get('decimals', 1)}L"}}}}}]}
        # Year axes: pin to the data's years, or Power BI rounds the axis out to 2030
        years = [f for f in spec['roles'].get('Category', []) if f[2] == 'Year']
        if years:
            first = 2010 if years[0][1] == 'Ghana vs peers' else 2000
            visual['objects'] = {'categoryAxis': [{'properties': {
                'start': {'expr': {'Literal': {'Value': f'{first}D'}}},
                'end': {'expr': {'Literal': {'Value': '2025D'}}}}}]}
        visual['visualContainerObjects'] = {'title': [{'properties': {'text': text_prop(spec['title']),
                                                                       'show': {'expr': {'Literal': {'Value': 'true'}}}}}]}
    x, y, w, h = spec['pos']
    obj = {'$schema': VISUAL_SCHEMA, 'name': vid,
           'position': {'x': x, 'y': y, 'z': tab * 1000, 'width': w, 'height': h, 'tabOrder': tab},
           'visual': visual}
    if spec.get('where'):
        obj['filterConfig'] = {'filters': [in_filter(stable_id(f'{vid}/filter/{i}'), t, f, values)
                                           for i, ((t, f), values) in enumerate(spec['where'].items())]}
    return vid, obj


# ---------- dashboard theme ----------
# Grey page, white rounded cards with a soft shadow, one blue-led palette, big KPI numbers.
THEME_NAME = 'WorldDebtDashboard'
SOLID = lambda c: {'solid': {'color': c}}
THEME = {
    'name': THEME_NAME,
    'dataColors': ['#1F4E79', '#2E86C1', '#E67E22', '#27AE60', '#C0392B', '#8E44AD', '#7F8C8D', '#F1C40F', '#16A085', '#D35400'],
    'background': '#FFFFFF', 'foreground': '#1F2937', 'tableAccent': '#1F4E79',
    'textClasses': {'title': {'fontFace': 'Segoe UI Semibold', 'fontSize': 11, 'color': '#374151'},
                    'callout': {'fontFace': 'Segoe UI Semibold', 'fontSize': 30, 'color': '#1F4E79'}},
    'visualStyles': {
        '*': {'*': {'background': [{'show': True, 'color': SOLID('#FFFFFF'), 'transparency': 0}],
                    'border': [{'show': True, 'color': SOLID('#E5E7EB'), 'radius': 10}],
                    'dropShadow': [{'show': True, 'preset': 'BottomRight'}],
                    'padding': [{'top': 8, 'bottom': 8, 'left': 10, 'right': 10}],
                    'title': [{'show': True, 'fontSize': 11, 'fontColor': SOLID('#374151')}],
                    'subTitle': [{'show': False}]}},
        'page': {'*': {'background': [{'color': SOLID('#F3F4F6'), 'transparency': 0}],
                       'outspace': [{'color': SOLID('#F3F4F6')}]}},
        'card': {'*': {'labels': [{'fontSize': 30, 'color': SOLID('#1F4E79')}], 'categoryLabels': [{'show': False}]}},
        'textbox': {'*': {'background': [{'show': False}], 'border': [{'show': False}], 'dropShadow': [{'show': False}]}},
        'slicer': {'*': {'data': [{'mode': 'Dropdown'}]}},
        'tableEx': {'*': {'total': [{'totals': False}]}},
    },
}


def apply_theme(report_dir):
    """Register the dashboard theme as the report's custom theme."""
    path = f'{THEME_NAME}.json'
    res = report_dir / 'StaticResources' / 'RegisteredResources'
    res.mkdir(parents=True, exist_ok=True)
    (res / path).write_text(json.dumps(THEME, indent=2), encoding='utf-8')
    rj = report_dir / 'definition' / 'report.json'
    report = json.loads(rj.read_text(encoding='utf-8'))
    base = report['themeCollection']['baseTheme']
    report['themeCollection']['customTheme'] = {'name': path, 'reportVersionAtImport': base['reportVersionAtImport'],
                                                'type': 'RegisteredResources'}
    packages = [p for p in report.get('resourcePackages', []) if p['type'] != 'RegisteredResources']
    packages.append({'name': 'RegisteredResources', 'type': 'RegisteredResources',
                     'items': [{'name': path, 'path': path, 'type': 'CustomTheme'}]})
    report['resourcePackages'] = packages
    rj.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


# ---------- semantic model ----------

def read_schema(model_dir):
    """{table: {'columns': {...}, 'measures': {...}}} from the TMDL files."""
    schema = {}
    for p in (model_dir / 'definition' / 'tables').glob('*.tmdl'):
        s = p.read_text(encoding='utf-8')
        m = re.search(r"^table\s+(?:'([^']+)'|(\S+))", s, re.M)
        if not m:
            continue
        # A name is either in single quotes (with quotes inside it doubled) or a single word.
        names = lambda kind: {a or b for a, b in re.findall(rf"^\s*{kind}\s+(?:'((?:[^']|'')+)'|([^\s=]+))", s, re.M)}
        schema[m.group(1) or m.group(2)] = {'columns': {n.replace("''", "'") for n in names('column')},
                                            'measures': {n.replace("''", "'") for n in names('measure')}}
    return schema


def ensure_charts_table(model_dir):
    """Add the Charts table (sheet written by export_powerbi.py) to the model, same Excel file as the others."""
    tables = model_dir / 'definition' / 'tables'
    # Already there, for example when the archive was saved from a report built earlier.
    if (tables / 'Charts.tmdl').exists():
        return False
    # Read the path of the Excel file from a table that already uses it.
    source = re.search(r'File\.Contents\("([^"]+)"\)', (tables / 'Countries.tmdl').read_text(encoding='utf-8')).group(1)
    lines = ['table Charts', f'\tlineageTag: {uuid.uuid5(NAMESPACE, "table/Charts")}', '']
    # The table in TMDL, Power BI's text format. Indentation has a meaning there, so the tabs matter.
    for name, dtype, _ in CHARTS_COLUMNS:
        lines += [f'\tcolumn {name}', f'\t\tdataType: {dtype}']
        if name == 'Year':
            lines.append('\t\tformatString: 0')
        lines += [f'\t\tlineageTag: {uuid.uuid5(NAMESPACE, "Charts/" + name)}',
                  f"\t\tsummarizeBy: {'sum' if name == 'Value' else 'none'}", f'\t\tsourceColumn: {name}', '',
                  '\t\tannotation SummarizationSetBy = Automatic', '']
    types = ', '.join(f'{{"{n}", {t}}}' for n, _, t in CHARTS_COLUMNS)
    lines += ['\tpartition Charts = m', '\t\tmode: import', '\t\tsource =', '\t\t\t\tlet',
              f'\t\t\t\t  Source = Excel.Workbook(File.Contents("{source}"), null, true),',
              '\t\t\t\t  #"Navigation 1" = Source{[Item = "Charts", Kind = "Sheet"]}[Data],',
              '\t\t\t\t  #"Promoted headers" = Table.PromoteHeaders(#"Navigation 1", [PromoteAllScalars = true]),',
              f'\t\t\t\t  #"Changed column type" = Table.TransformColumnTypes(#"Promoted headers", {{{types}}})',
              '\t\t\t\tin', '\t\t\t\t  #"Changed column type"', '', '\tannotation PBI_ResultType = Table', '']
    (tables / 'Charts.tmdl').write_text('\n'.join(lines), encoding='utf-8')

    # The model also lists its tables by name, so add Charts to both lists.
    model = model_dir / 'definition' / 'model.tmdl'
    s = model.read_text(encoding='utf-8')
    s = re.sub(r'(annotation PBI_QueryOrder = \[.*?)\]', r'\1,"Charts"]', s, count=1)
    s = re.sub(r'((?:ref table .+\n)+)', r'\1ref table Charts\n', s, count=1)
    model.write_text(s, encoding='utf-8')
    return True


def validate(schema, specs):
    """Stop if a visual uses a field the model does not have. Power BI would only show it as a broken visual."""
    errors = []
    for _, _, visuals in specs:
        for v in visuals:
            fields = [f for fs in v.get('roles', {}).values() for f in fs]
            # Filters and sort orders use fields too.
            fields += [('col', t, f) for t, f in v.get('where', {})]
            if v.get('sort'):
                fields.append(v['sort'][0])
            for kind, t, f, *_ in fields:
                if t not in schema:
                    errors.append(f'Unknown table: {t}')
                elif kind == 'measure' and f not in schema[t]['measures']:
                    errors.append(f'Unknown measure: {t}[{f}]')
                elif kind != 'measure' and f not in schema[t]['columns']:
                    errors.append(f'Unknown column: {t}[{f}]')
    if errors:
        raise ValueError('Fields missing from the semantic model:\n' + '\n'.join(sorted(set(errors))))


def build(project_root):
    """Write the theme, the Charts table and all pages into an unpacked project."""
    report_dir = project_root / 'WORLD DEBT ANALYSIS.Report'
    model_dir = project_root / 'WORLD DEBT ANALYSIS.SemanticModel'
    if not report_dir.exists() or not model_dir.exists():
        raise FileNotFoundError('Expected WORLD DEBT ANALYSIS.Report and WORLD DEBT ANALYSIS.SemanticModel in the archive.')
    added = ensure_charts_table(model_dir)
    apply_theme(report_dir)
    specs = page_specs()
    validate(read_schema(model_dir), specs)

    pages_dir = report_dir / 'definition' / 'pages'
    pages_dir.mkdir(parents=True, exist_ok=True)
    order = []
    for page_key, display_name, visuals in specs:
        pid = stable_id('page/' + page_key)
        order.append(pid)
        pdir = pages_dir / pid
        # Start each page empty, so visuals that were removed from the specs do not stay behind.
        if pdir.exists():
            shutil.rmtree(pdir)
        (pdir / 'visuals').mkdir(parents=True)
        page = {'$schema': PAGE_SCHEMA, 'name': pid, 'displayName': display_name,
                'displayOption': 'FitToPage', 'height': 1080, 'width': 1920}
        (pdir / 'page.json').write_text(json.dumps(page, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        for tab, spec in enumerate(visuals):
            vid, obj = make_visual(page_key, spec, tab)
            (pdir / 'visuals' / vid).mkdir()
            (pdir / 'visuals' / vid / 'visual.json').write_text(json.dumps(obj, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    # Pages from the original archive stay in the folder but are left out of pageOrder (hidden from the report).
    (pages_dir / 'pages.json').write_text(json.dumps({'$schema': PAGES_SCHEMA, 'pageOrder': order, 'activePageName': order[0]},
                                                     indent=2) + '\n', encoding='utf-8')
    return specs, added


def main():
    """Unpack the archive, build the pages in it, and zip the result."""
    ap = argparse.ArgumentParser(description='Build the World Debt Analysis report pages into a PBIP project.')
    ap.add_argument('archive', help='Path to Archive.zip (PBIP project saved from Power BI Desktop)')
    ap.add_argument('--output', help='Output project folder (default: WORLD_DEBT_ANALYSIS_BUILT next to the archive)')
    args = ap.parse_args()
    archive = Path(args.archive).expanduser().resolve()
    out = Path(args.output).expanduser().resolve() if args.output else archive.parent / 'WORLD_DEBT_ANALYSIS_BUILT'
    if not archive.exists():
        raise FileNotFoundError(archive)
    # Careful: this deletes the earlier build, including changes made to it in Power BI Desktop.
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            # __MACOSX holds hidden files that macOS adds to an archive.
            if info.is_dir() or info.filename.startswith('__MACOSX/'):
                continue
            target = (out / info.filename).resolve()
            # A name such as ../../file would write outside the output folder.
            if out not in target.parents:
                raise ValueError('Unsafe path in archive: ' + info.filename)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, 'wb') as dst:
                shutil.copyfileobj(src, dst)
    specs, added = build(out)
    zip_out = out.with_suffix('.zip')
    with zipfile.ZipFile(zip_out, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in out.rglob('*'):
            if p.is_file():
                z.write(p, p.relative_to(out).as_posix())
    print(f'Built project: {out}\nBuilt ZIP: {zip_out}')
    print(f'Pages: {len(specs)}, visuals: {sum(len(v) for _, _, v in specs)}; every field checked against the model.')
    if added:
        print('Added the Charts table to the model: in Power BI Desktop click Home -> Refresh after opening.')


if __name__ == '__main__':
    main()
