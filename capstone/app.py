"""Missed-payment early warning: Streamlit dashboard for the prediction model.
Run: streamlit run capstone/app.py
Data and models come from notebooks/Prediction.ipynb; update_monthly.py refreshes the monthly signs."""
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
import altair as alt
import joblib
import pandas as pd
import streamlit as st
from export_powerbi import FEATURES, SIDE_CUTOFF, add_lookups

HERE = Path(__file__).parent


def model_version():
    """Changes when a rebuild publishes new files, so that an open app loads models and data of the same rebuild."""
    return tuple(p.stat().st_mtime_ns for p in [*sorted((HERE / 'models').glob('*.joblib')), HERE / 'datasets/watchlist_2026.csv'])


@st.cache_resource(max_entries=1)
def load_models(version):
    """The 1-year and 2-year models. `version` is only the cache key: a new one makes Streamlit load the files again."""
    return (joblib.load(HERE / 'models/missed_payments_1_year.joblib'),
            joblib.load(HERE / 'models/missed_payments_2_years.joblib'))


@st.cache_resource(max_entries=1)
def load_quick(version):
    """The model for the Quick check tab, which needs 6 numbers instead of 21."""
    return joblib.load(HERE / 'models/missed_payments_quick.joblib')   # {'model', 'features', 'cutoff'}


@st.cache_resource(max_entries=1)
def load_side(version):
    """The two cash warnings: reserves running low, and debt payments taking too much of exports."""
    return joblib.load(HERE / 'models/side_warnings.joblib')   # {column: {'model', 'features', 'name', 'auc', 'auc_new'}}


@st.cache_data(ttl=3600)   # picks up a new monthly refresh within the hour
def load_data(version):
    """The watchlist (one row per country) and the backtest (one row per test period)."""
    latest = HERE / 'datasets/watchlist_latest.csv'   # written by update_monthly.py
    watch = pd.read_csv(latest if latest.exists() else HERE / 'datasets/watchlist_2026.csv').set_index('country')
    return watch, pd.read_csv(HERE / 'datasets/model_backtest.csv')


# Words in a headline that signal real trouble (not just routine IMF or budget news)
ALARM_WORDS = ['default', 'restructur', 'downgrade', 'arrears', 'missed payment', 'missed a payment', 'bailout']


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def debt_news(country):
    """Last 30 days of debt headlines from Google News RSS; None if the feed can't be reached."""
    name = country.split(',')[0]   # ponytail: 'Egypt, Arab Rep.' -> 'Egypt'; 'Congo' stays ambiguous
    q = urllib.parse.quote(f'"{name}" (debt OR IMF OR default OR downgrade OR restructuring OR arrears) when:30d')
    try:
        feed = urllib.request.urlopen(f'https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en', timeout=15).read()
    except OSError:
        return None
    # Newest first, at most 8 headlines.
    items = sorted(((pd.to_datetime(i.findtext('pubDate')), i.findtext('title'), i.findtext('link'))
                    for i in ET.fromstring(feed).iter('item')), reverse=True)[:8]
    return [{'date': d.strftime('%d %b'), 'title': t, 'link': l} for d, t, l in items]


def level(risk):
    """The level of a score from 0 to 1. Medium starts at half the cut-off, as in the monthly refresh."""
    return 'High (warning)' if risk >= CUTOFF else 'Medium' if risk >= CUTOFF / 2 else 'Low'


def start_value(value, fallback, top):
    """Slider start: the country's real number, or a typical one if missing, kept inside the slider range."""
    return float(min(fallback if pd.isna(value) else value, top))


# Streamlit runs everything below again on each click. The slow loading above is cached.
st.set_page_config(page_title='Debt Default Early Warning', page_icon='📉', layout='wide')
version = model_version()
model_1y, model_2y = load_models(version)
# 2-year warning cut-off. Models saved by Prediction.ipynb do not carry it; it chose 0.5 (Step 8).
CUTOFF = getattr(model_2y, 'warning_cutoff', 0.5)
# % of all country-years that fell behind within 2 years, in the test years (8.5 for the notebook's models)
BASE_RATE = getattr(model_2y, 'base_rate', 8.5)
side = load_side(version)
watch, backtest = load_data(version)
watch = add_lookups(watch)   # shared with Power BI export: side-score blanks + already-behind rates
# How often each level came true in the past. Models saved by Prediction.ipynb do not carry it, so then read it
# from the watchlist, which only has the levels in use.
hit_rate = getattr(model_2y, 'past_hit_rates', watch.groupby('Level (by 2027)')['Past hit rate (%)'].first())

st.title('Debt Default Early Warning')

tab_watch, tab_country, tab_quick, tab_model = st.tabs(['Watchlist', 'Country', 'Quick check', 'Accuracy'])

# ---------- Tab 1: watchlist ----------
with tab_watch:
    high = watch[watch['Level (by 2027)'] == 'High (warning)']
    hits = hit_rate.get('High (warning)', 0)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric('Countries scored', int(watch['Risk 2026'].notna().sum()))
    c2.metric('Warnings, 2026–27', len(high))
    c3.metric('Warnings that came true', f'{hits:.0f}%')
    c4.metric('vs. average country', f'{hits / BASE_RATE:.0f}× more likely')

    st.subheader('Highest risk, 2026–27')
    top = watch.nlargest(15, 'Risk by 2027').reset_index()
    bars = alt.Chart(top).mark_bar(color='#8e44ad').encode(
        x=alt.X('Risk by 2027:Q', title='Risk score, 2026–27 (0–100)', scale=alt.Scale(domain=[0, 100])),
        y=alt.Y('country:N', title=None, sort='-x'),
        tooltip=['country', alt.Tooltip('Risk 2026:Q', format='.0f'), alt.Tooltip('Risk by 2027:Q', format='.0f')])
    warning_line = alt.Chart(pd.DataFrame({'x': [CUTOFF * 100]})).mark_rule(strokeDash=[4, 4], color='grey').encode(x='x:Q')
    st.altair_chart(bars + warning_line, height=480)

    st.subheader('Cash running short, 2026')
    for col, (column, s) in zip(st.columns(len(side)), side.items()):
        flagged = watch[watch[column] >= SIDE_CUTOFF]
        col.metric(s['name'], f'{len(flagged)} countries')
        col.dataframe(flagged[[column]].sort_values(column, ascending=False), height=300, column_config={
            column: st.column_config.ProgressColumn('Risk', min_value=0, max_value=100, format='%.0f')})
    # Countries with the missed-payment warning and at least one cash warning.
    both = watch[(watch['Level (by 2027)'] == 'High (warning)')
                 & (watch[list(side)] >= SIDE_CUTOFF).any(axis=1)].index
    if len(both):
        st.error(f"Missed-payment warning plus a cash warning: {', '.join(both)}")

    st.subheader('All countries')
    regions = st.multiselect('Region', sorted(watch['region'].unique()))
    table = watch[watch['region'].isin(regions)] if regions else watch
    st.dataframe(
        table[['region', 'Overdue now (%)', 'Risk 2026', 'Risk by 2027', 'Level (by 2027)', 'Past hit rate (%)']
              + list(side) + ['Still behind by 2027 (%)', 'Gets worse by 2027 (%)']]
        .sort_values('Risk by 2027', ascending=False),
        column_config={
            **{c: st.column_config.NumberColumn(format='%.0f') for c in ['Still behind by 2027 (%)', 'Gets worse by 2027 (%)']},
            **{c: st.column_config.ProgressColumn(c, min_value=0, max_value=100, format='%.0f') for c in side},
            'Risk 2026': st.column_config.ProgressColumn('Risk 2026', min_value=0, max_value=100, format='%.0f'),
            'Risk by 2027': st.column_config.ProgressColumn('Risk by 2027', min_value=0, max_value=100, format='%.0f'),
            'Overdue now (%)': st.column_config.NumberColumn(format='%.1f'),
            'Past hit rate (%)': st.column_config.NumberColumn(format='%.0f'),
        }, height=420)

# ---------- Tab 2: country check + what-if ----------
with tab_country:
    country = st.selectbox('Country', sorted(watch.index), index=sorted(watch.index).index('Ghana'))
    row = watch.loc[country]
    # One row with the 21 signs, in the shape the models expect.
    base = row[list(FEATURES)].to_frame().T.astype(float)
    scored = pd.notna(row['Risk 2026'])

    st.caption(f"Data as of {row.get('Data as of', '2025 (yearly)')}")
    # Already behind: there is no score, so show what happened to similar countries before.
    if not scored and pd.notna(row['Still behind by 2027 (%)']):
        st.info(f"Already behind: {row['Overdue now (%)']:.1f}% of debt overdue ({row['Situation']}).")
        b1, b2 = st.columns(2)
        b1.metric('Still behind by 2027', f"{row['Still behind by 2027 (%)']:.0f}%")
        b2.metric('Gets worse by 2027', f"{row['Gets worse by 2027 (%)']:.0f}%")
        st.caption(f"Historical rates: what happened to {row['Past cases']:.0f} past cases in the same situation. Not a tested prediction.")

    if scored:
        s1, s2 = st.columns(2)
        # What if? The sliders change a copy of the country's row, and both models score that copy.
        # The signs without a slider keep the country's own values.
        what_if = base.copy()
        what_if['unpaid_pct_of_debt'] = s1.slider(FEATURES['unpaid_pct_of_debt'], 0.0, 5.0, start_value(row['unpaid_pct_of_debt'], 0, 5), 0.1)
        what_if['unpaid_change_1y'] = s1.slider(FEATURES['unpaid_change_1y'], -5.0, 5.0, max(start_value(row['unpaid_change_1y'], 0, 5), -5.0), 0.1)
        what_if['fell_behind_before'] = int(s1.toggle(FEATURES['fell_behind_before'], bool(row['fell_behind_before'])))
        what_if['reserves_pct_of_debt'] = s2.slider(FEATURES['reserves_pct_of_debt'], 0.0, 200.0, start_value(row['reserves_pct_of_debt'], 50, 200), 1.0)
        what_if['debt_pct_of_gni'] = s2.slider(FEATURES['debt_pct_of_gni'], 0.0, 200.0, start_value(row['debt_pct_of_gni'], 50, 200), 1.0)

        r1 = model_1y.predict_proba(what_if)[0, 1] * 100
        r2 = model_2y.predict_proba(what_if)[0, 1] * 100
        m1, m2, m3 = st.columns(3)
        # The small number is the change from the country's score in the watchlist.
        m1.metric('Risk 2026', f'{r1:.0f}', f'{r1 - row["Risk 2026"]:+.0f}', delta_color='inverse')
        m2.metric('Risk by 2027', f'{r2:.0f}', f'{r2 - row["Risk by 2027"]:+.0f}', delta_color='inverse')
        m3.metric('Level', level(r2 / 100))

    for col, (column, s) in zip(st.columns(len(side)), side.items()):
        # From the watchlist, so the sliders do not change these.
        r = watch.loc[country, column]
        if pd.isna(r):
            col.metric(f"{s['name']}, 2026", 'No data')
            continue
        col.metric(f"{s['name']}, 2026", f'{r:.0f} / 100', 'Warning' if r >= SIDE_CUTOFF else 'OK',
                   delta_color='red' if r >= SIDE_CUTOFF else 'green', delta_arrow='off')

    with st.expander('All warning signs', expanded=not scored):
        signs = pd.DataFrame({'Warning sign': FEATURES.values(),
                              country: base.iloc[0].values,
                              'Median of all countries': watch[list(FEATURES)].median().values})
        st.dataframe(signs.round(1), hide_index=True, height=460)

    st.subheader('Debt news, last 30 days')
    news = debt_news(country)
    if news is None:
        st.warning('News feed unavailable.')
    elif not news:
        st.write('No debt headlines.')
    else:
        alarms = [n for n in news if any(w in n['title'].lower() for w in ALARM_WORDS)]
        if alarms:
            st.error(f'{len(alarms)} headline(s) mention default, restructuring, downgrade or arrears.')
        for n in news:
            flag = '🔴 ' if n in alarms else ''
            st.markdown(f"{flag}{n['date']} · [{n['title']}]({n['link']})")

# ---------- Tab 3: quick check from 6 numbers ----------
with tab_quick:
    quick = load_quick(version)
    # The median of each sign by itself (not one real country), as the starting value of three of the inputs.
    typical = watch[quick['features']].median()
    q1, q2 = st.columns(2)
    overdue_now = q1.number_input('Debt overdue now (%)', 0.0, 100.0, 0.0, 0.1)
    overdue_last = q1.number_input('Debt overdue last year (%)', 0.0, 100.0, 0.0, 0.1)
    before = q1.radio('Fallen behind before?', ['No', 'Yes'], horizontal=True)
    reserves = q2.number_input('Reserves, % of debt', 0.0, 2000.0, round(float(typical['reserves_pct_of_debt']), 1), 1.0)
    debt_gni = q2.number_input('Debt, % of GNI', 0.0, 500.0, round(float(typical['debt_pct_of_gni']), 1), 1.0)
    interest = q2.number_input('Interest on new loans (%)', 0.0, 30.0, round(float(typical['avg_interest_new_loans_pct']), 1), 0.1)

    # The model only learned from countries under 5% overdue.
    if overdue_now >= 5:
        st.warning('Already behind (5%+ overdue). Not scored.')
    else:
        # The [quick['features']] at the end puts the columns in the order the model was trained on.
        x = pd.DataFrame([{'unpaid_pct_of_debt': overdue_now, 'unpaid_change_1y': overdue_now - overdue_last,
                           'fell_behind_before': int(before == 'Yes'), 'reserves_pct_of_debt': reserves,
                           'debt_pct_of_gni': debt_gni, 'avg_interest_new_loans_pct': interest}])[quick['features']]
        r = quick['model'].predict_proba(x)[0, 1]
        # The quick model has its own cut-off.
        cut = quick['cutoff']
        k1, k2 = st.columns(2)
        k1.metric('Risk 2026', f'{r * 100:.0f} / 100')
        k2.metric('Level', 'High (warning)' if r >= cut else 'Medium' if r >= cut / 2 else 'Low')

# ---------- Tab 4: model quality ----------
with tab_model:
    # AUC: how well the model ranks countries. 1 puts every country that fell behind above every one that did not,
    # and 0.5 is a coin toss, so the bars start there.
    st.metric('Average AUC', f"{backtest['AUC'].mean():.2f}")
    st.dataframe(backtest.set_index('Predict years'), column_config={
        'AUC': st.column_config.ProgressColumn('AUC', min_value=0.5, max_value=1, format='%.2f')})
    st.subheader('Cash-running-short warnings (tested on 2016+)')
    st.dataframe(pd.DataFrame({'Warning': [s['name'] for s in side.values()],
                               'AUC': [s['auc'] for s in side.values()],
                               'AUC, countries fine this year': [s['auc_new'] for s in side.values()]}).set_index('Warning'),
                 column_config={c: st.column_config.ProgressColumn(c, min_value=0.5, max_value=1, format='%.2f')
                                for c in ['AUC', 'AUC, countries fine this year']})
