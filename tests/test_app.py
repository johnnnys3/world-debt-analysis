"""The Streamlit app on the result of a rebuild (requirement 13). It runs on a copy, without internet."""
import shutil
import urllib.request
from pathlib import Path

import joblib
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

CAPSTONE = Path(__file__).parent.parent / 'capstone'
TWO_YEARS = 'models/missed_payments_2_years.joblib'


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A copy of the app with its data and models, no internet, and nothing cached from an earlier test."""
    def offline(*args, **kwargs):
        raise OSError('no internet in tests')

    monkeypatch.setattr(urllib.request, 'urlopen', offline)   # the debt news
    for folder in ('datasets', 'models'):
        shutil.copytree(CAPSTONE / folder, tmp_path / folder)
    shutil.copy(CAPSTONE / 'app.py', tmp_path)
    st.cache_data.clear()
    st.cache_resource.clear()
    return tmp_path


def change_model(home, **values):
    """Set attributes on the saved 2-year model, as a retrain does."""
    model = joblib.load(home / TWO_YEARS)
    vars(model).update(values)
    joblib.dump(model, home / TWO_YEARS)


def metric(app, label):
    """The value the app shows under this label."""
    return next(m.value for m in app.metric if m.label == label)


def test_an_open_app_picks_up_new_models(home):
    """Else it shows a new watchlist with the old cut-off until someone restarts it."""
    watch = pd.read_csv(home / 'datasets/watchlist_latest.csv')
    # A country that is Medium at a cut-off of 0.5 and High at 0.3. The margins keep it clear of both lines.
    country = watch.loc[watch['Risk by 2027'].between(32, 48), 'country'].iloc[0]
    app = AppTest.from_file(str(home / 'app.py'), default_timeout=60).run()
    assert not app.exception
    app.selectbox[0].select(country).run()
    assert metric(app, 'Level') == 'Medium'
    change_model(home, warning_cutoff=0.3)
    app.run()
    assert not app.exception
    assert metric(app, 'Level') == 'High (warning)'


def test_the_rates_come_from_the_model(home):
    """The average country was written in as 8.5%, which a retrain does not change."""
    change_model(home, base_rate=11.0, past_hit_rates={'Low': 2.0, 'Medium': 10.0, 'High (warning)': 44.0})
    app = AppTest.from_file(str(home / 'app.py'), default_timeout=60).run()
    assert not app.exception
    assert metric(app, 'Warnings that came true') == '44%'
    assert metric(app, 'vs. average country') == '4× more likely'
