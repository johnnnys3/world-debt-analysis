"""Missed-payment early warning: Streamlit dashboard for the prediction model.
Run: streamlit run capstone/app.py
Data and models come from notebooks/Prediction.ipynb (re-run it to refresh them)."""
from pathlib import Path
import joblib
import pandas as pd
import streamlit as st

HERE = Path(__file__).parent
CUTOFF = 0.4   # warning cut-off chosen on 2007–2015 in Prediction.ipynb, Step 5

FEATURES = {
    'reserves_pct_of_debt': 'Cash saved, % of debt',
    'unpaid_pct_of_debt': 'Debt already overdue (%)',
    'debt_pct_of_gni': 'Debt vs economy (% of GNI)',
    'debt_payments_pct_of_exports': 'Exports spent on debt (%)',
    'short_term_debt_pct': 'Debt due within a year (%)',
    'avg_interest_new_loans_pct': 'Interest on new loans (%)',
    'bond_share': 'Bond debt (%)',
    'low_interest_debt_pct': 'Cheap debt (%)',
    'gni_growth': 'Economy growth (%)',
    'exports_growth': 'Export growth (%)',
    'reserves_change_2y': 'Change in cash saved, 2 yrs (%)',
    'unpaid_change_1y': 'Change in overdue debt, 1 yr (points)',
    'debt_change_2y': 'Change in debt vs economy, 2 yrs (points)',
    'interest_change_1y': 'Change in interest paid, 1 yr (%)',
    'worst_overdue_past_5y': 'Worst overdue, past 5 yrs (%)',
    'fell_behind_before': 'Fell behind before (1 = yes)',
    'inflation_pct': 'Inflation (%)',
    'current_account_pct_gdp': 'Money in minus money out (% of GDP)',
    'real_gdp_growth_pct': 'Growth after inflation (%)',
    'political_stability': 'Political stability (higher = more stable)',
    'budget_balance_pct_gdp': 'Budget balance (% of GDP)',
}


@st.cache_resource
def load_models():
    return (joblib.load(HERE / 'models/missed_payments_1_year.joblib'),
            joblib.load(HERE / 'models/missed_payments_2_years.joblib'))


@st.cache_data
def load_data():
    return (pd.read_csv(HERE / 'datasets/watchlist_2026.csv').set_index('country'),
            pd.read_csv(HERE / 'datasets/model_backtest.csv'))


def level(risk):
    return 'High (warning)' if risk >= CUTOFF else 'Medium' if risk >= CUTOFF / 2 else 'Low'


def start_value(value, fallback, top):
    """Slider start: the country's real number, or a typical one if missing, kept inside the slider range."""
    return float(min(fallback if pd.isna(value) else value, top))


st.set_page_config(page_title='Missed-Payment Early Warning', page_icon='📉', layout='wide')
model_1y, model_2y = load_models()
watch, backtest = load_data()
hit_rate = watch.groupby('Level (2026)')['Past hit rate (%)'].first()

st.title('Which countries will start missing debt payments?')
st.caption('Machine-learning early warning for 97 developing countries, trained on World Bank debt data 2000–2025. '
           '"Falling behind" = the overdue share of external debt rises by 1 point or more.')

tab_watch, tab_country, tab_model = st.tabs(['2026–27 watchlist', 'Country check & what-if', 'How good is the model?'])

# ---------- Tab 1: watchlist ----------
with tab_watch:
    high = watch[watch['Level (2026)'] == 'High (warning)']
    c1, c2, c3, c4 = st.columns(4)
    c1.metric('Countries scored', len(watch))
    c2.metric('Warnings for 2026', len(high))
    c3.metric('Warnings that came true', f"{hit_rate.get('High (warning)', 0):.0f}%",
              help='Share of warned country-years that really fell behind, 2016–2024')
    c4.metric('Normal rate', '5%', help='Share of all country-years that fell behind')

    st.subheader('Highest risk for 2026')
    top = watch.nlargest(15, 'Risk 2026')[['Risk 2026', 'Risk by 2027']]
    st.bar_chart(top, horizontal=True, stack=False, color=['#6a1b9a', '#ce93d8'], height=480,
                 x_label='', y_label='Risk score (0–100)', sort='-Risk 2026')

    st.subheader('Full watchlist')
    regions = st.multiselect('Region', sorted(watch['region'].unique()))
    table = watch[watch['region'].isin(regions)] if regions else watch
    st.dataframe(
        table[['region', 'Overdue now (%)', 'Risk 2026', 'Risk by 2027', 'Level (2026)', 'Past hit rate (%)']]
        .sort_values('Risk 2026', ascending=False),
        column_config={
            'Risk 2026': st.column_config.ProgressColumn('Risk 2026', min_value=0, max_value=100, format='%.0f'),
            'Risk by 2027': st.column_config.ProgressColumn('Risk by 2027', min_value=0, max_value=100, format='%.0f'),
            'Overdue now (%)': st.column_config.NumberColumn(format='%.1f'),
            'Past hit rate (%)': st.column_config.NumberColumn(help='How often countries at this level really fell behind, 2016–2024', format='%.0f'),
        }, height=420)
    st.caption(f'Levels: Low = score under {CUTOFF / 2 * 100:.0f}, Medium = {CUTOFF / 2 * 100:.0f}–{CUTOFF * 100:.0f}, '
               f'High (warning) = {CUTOFF * 100:.0f} or more. A score ranks countries; it is not a % chance. Use the past hit rate for that.')

# ---------- Tab 2: country check + what-if ----------
with tab_country:
    country = st.selectbox('Country', watch.sort_values('Risk 2026', ascending=False).index)
    row = watch.loc[country]
    base = row[list(FEATURES)].to_frame().T.astype(float)

    st.markdown('**What if things changed?** Move the sliders to see how the risk score responds.')
    s1, s2 = st.columns(2)
    what_if = base.copy()
    what_if['unpaid_pct_of_debt'] = s1.slider(FEATURES['unpaid_pct_of_debt'], 0.0, 5.0, start_value(row['unpaid_pct_of_debt'], 0, 5), 0.1)
    what_if['unpaid_change_1y'] = s1.slider(FEATURES['unpaid_change_1y'], -5.0, 5.0, max(start_value(row['unpaid_change_1y'], 0, 5), -5.0), 0.1)
    what_if['fell_behind_before'] = int(s1.toggle(FEATURES['fell_behind_before'], bool(row['fell_behind_before'])))
    what_if['reserves_pct_of_debt'] = s2.slider(FEATURES['reserves_pct_of_debt'], 0.0, 200.0, start_value(row['reserves_pct_of_debt'], 50, 200), 1.0)
    what_if['debt_pct_of_gni'] = s2.slider(FEATURES['debt_pct_of_gni'], 0.0, 200.0, start_value(row['debt_pct_of_gni'], 50, 200), 1.0)

    r1 = model_1y.predict_proba(what_if)[0, 1] * 100
    r2 = model_2y.predict_proba(what_if)[0, 1] * 100
    m1, m2, m3 = st.columns(3)
    m1.metric('Risk 2026', f'{r1:.0f}', f'{r1 - row["Risk 2026"]:+.0f} vs real numbers', delta_color='inverse')
    m2.metric('Risk by 2027', f'{r2:.0f}', f'{r2 - row["Risk by 2027"]:+.0f} vs real numbers', delta_color='inverse')
    m3.metric('Level (2026)', level(r1 / 100), f'{hit_rate.get(level(r1 / 100), 0):.0f}% at this level fell behind in the past', delta_color='off')

    with st.expander(f'All 21 warning signs for {country} (2025)'):
        signs = pd.DataFrame({'Warning sign': FEATURES.values(),
                              country: base.iloc[0].values,
                              'Median of all countries': watch[list(FEATURES)].median().values})
        st.dataframe(signs.round(1), hide_index=True, height=460)

# ---------- Tab 3: model quality ----------
with tab_model:
    st.markdown(f"""
The model (random forest + extra trees) was chosen, and its cut-off set, using **2000–2015 only**.
Below, it is re-trained on all earlier years and tested on each next 3-year period it has never seen.
Average AUC: **{backtest['AUC'].mean():.2f}** (0.5 = guessing, 1 = perfect).""")
    st.dataframe(backtest.set_index('Predict years'), column_config={
        'AUC': st.column_config.ProgressColumn('AUC', min_value=0.5, max_value=1, format='%.2f')})
    st.bar_chart(backtest.set_index('Predict years')[['Caught', 'False alarms']], stack=False, color=['#6a1b9a', '#ce93d8'])
    st.caption('Weakest in 2019–2021, when COVID hit almost every country at once. '
               'Code and notebooks: [github.com/johnnnys3/world-debt-analysis](https://github.com/johnnnys3/world-debt-analysis)')
