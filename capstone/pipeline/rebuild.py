"""Yearly rebuild from the newest snapshots, when they changed. Each step is safe to run again:

    python -m pipeline.rebuild build   --staging DIR   # clean, check and retrain in DIR
    python -m pipeline.rebuild publish --staging DIR   # a revision goes live; a new data year waits (exit code 99)
    python -m pipeline.rebuild approve 2026            # let the next run publish that data year

Run from capstone/. The live files change only in the publish step. A new data year waits, because the dashboard
labels name the years. While it waits, every run builds and checks it again, so approval never skips a check.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

import joblib
import pandas as pd

import update_monthly

from . import checks, yearly
from .cleaning import clean
from .publish import publish_files, publish_lock
from .retraining import retrain

HOME = Path(__file__).parent.parent
HELD = 99   # Airflow shows this exit code as "skipped"
# Source: its live file. The names have old dates in them, but the notebooks and export_powerbi read them.
RAW = {'ids': 'datasets/Developing_Countries_WB_Debt_2000_2026.csv',
       'extra': 'datasets/world_bank_extra.csv',
       'oghist': 'datasets/OGHIST_2026_10_08.xlsx'}
DEBT, WATCHLIST, LATEST = 'datasets/debt_cleaned.csv', 'datasets/watchlist_2026.csv', 'datasets/watchlist_latest.csv'
# Published as one set, or the dashboards would mix two rebuilds.
OUTPUTS = [*RAW.values(), DEBT, WATCHLIST, 'datasets/model_backtest.csv', 'datasets/behind_rates.csv',
           LATEST, 'datasets/powerbi_data.xlsx',
           'models/missed_payments_1_year.joblib', 'models/missed_payments_2_years.joblib',
           'models/missed_payments_quick.joblib', 'models/side_warnings.joblib']


SCORES = ['Risk 2026', 'Risk by 2027', 'Past hit rate (%)']   # blank for countries that are already behind


def live_year(home):
    """The newest data year that the dashboards show now."""
    return int(pd.read_csv(home / DEBT, usecols=['year'])['year'].max())


def actual(ids):
    """Without the later years, which hold only scheduled payments."""
    return ids[ids['Data_Status'] == 'Actual']


def names(snapshots):
    """{source: file name}, to note which snapshots a rebuild used."""
    return {source: path.name for source, path in snapshots.items()}


def build(home, staging):
    """Clean, check and retrain in staging.

    When no snapshot changed since the last rebuild, it only writes that down in rebuild.json. publish() needs the
    record to tell "nothing to do" from a build that did not finish.
    """
    home, staging = Path(home), Path(staging)
    record = staging / 'rebuild.json'   # written last: publish() refuses to run without it
    record.unlink(missing_ok=True)
    for folder in ('datasets', 'models'):
        (staging / folder).mkdir(parents=True, exist_ok=True)
    if not yearly.changed(home):
        record.write_text(json.dumps({'changed': False}))
        print('No change since the last rebuild')
        return
    used = yearly.latest(home)

    # The live files are the baseline: a download that was rejected never gets there.
    checks.check_revision(actual(pd.read_csv(used['ids'])), actual(pd.read_csv(home / RAW['ids'])), ['ISO_Code', 'Year'])
    extra, blanked = checks.blank_impossible(pd.read_csv(used['extra']))
    for value in blanked:
        print('Impossible value made blank:', value)
    live_watch = pd.read_csv(home / WATCHLIST)
    live_extra = pd.read_csv(home / RAW['extra'])   # the first one also covers countries outside this project
    live_extra = live_extra[live_extra['country_code'].isin(live_watch['country_code'])]
    checks.check_revision(extra, live_extra, ['country_code', 'year'])

    debt = clean(used['ids'], used['oghist'])
    result = retrain(debt, extra)
    shutil.copyfile(used['ids'], staging / RAW['ids'])
    shutil.copyfile(used['oghist'], staging / RAW['oghist'])
    extra.to_csv(staging / RAW['extra'], index=False)
    debt.to_csv(staging / DEBT, index=False)
    for name, table in result.datasets.items():
        table.to_csv(staging / 'datasets' / name, index=False)
    for name, model in result.models.items():
        joblib.dump(model, staging / 'models' / name)
    watch = pd.read_csv(staging / WATCHLIST)
    # Blank scores are not lost data: a country that is already behind gets none. In a new data year, blank signs
    # are not either: some indicators arrive a year late. check_revision has already compared the older years.
    new_year = debt['year'].max() > live_year(home)
    checks.check_watchlist(watch, previous=live_watch[['country_code']] if new_year else live_watch.drop(columns=SCORES))
    # The files the dashboards read, with yearly signs only. The monthly refresh that follows adds the monthly ones;
    # if it fails, the dashboards still show one matching set.
    update_monthly.main(staging, pd.DataFrame())
    checks.check_watchlist(pd.read_csv(staging / LATEST), previous=watch)
    record.write_text(json.dumps({'changed': True, 'data_year': int(debt['year'].max()), 'used': names(used)}))


def approved_year(home):
    """The data year approved last, or None."""
    path = Path(home) / 'snapshots/approved_year'
    return int(path.read_text()) if path.exists() else None


def publish(home, staging):
    """Returns 'unchanged', 'held' or 'published'."""
    home, staging = Path(home), Path(staging)
    with publish_lock(home):   # the monthly publish takes the same lock
        record = staging / 'rebuild.json'
        checks.require(record.exists(), f'{staging} has not passed the checks, or was already published')
        built = json.loads(record.read_text())
        if not built['changed']:
            shutil.rmtree(staging, ignore_errors=True)
            return 'unchanged'
        used = yearly.latest(home)
        checks.require(built['used'] == names(used), f'There are newer snapshots than the ones in {staging}: build again')
        year = built['data_year']
        if year > live_year(home) and year != approved_year(home):
            return 'held'
        publish_files(staging, home, OUTPUTS)
        yearly.mark_rebuilt(home, used)
    shutil.rmtree(staging, ignore_errors=True)   # the data is live: a cleanup problem is not a failed publish
    return 'published'


def approve(home, year):
    """Let the next run publish `year`. Only the year that is waiting can be approved, so a typo cannot approve another."""
    home = Path(home)
    newest = int(actual(pd.read_csv(yearly.latest(home)['ids']))['Year'].max())
    live = live_year(home)
    checks.require(year == newest and year > live,
                   f'Cannot approve {year}: the newest download is for {newest}, and {live} is live')
    (home / 'snapshots/approved_year').write_text(str(year))


def main(args=None):
    """The command line. Airflow runs build and publish; a person runs approve."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest='step', required=True)
    for step in ('build', 'publish'):
        steps.add_parser(step).add_argument('--staging', required=True)
    steps.add_parser('approve').add_argument('year', type=int)
    args = parser.parse_args(args)
    if args.step == 'build':
        build(HOME, args.staging)
    elif args.step == 'approve':
        approve(HOME, args.year)
        print(f'{args.year} is approved. The next run of the pipeline checks and publishes it.')
    else:
        outcome = publish(HOME, args.staging)
        print('Yearly data:', outcome)
        if outcome == 'held':
            year = json.loads((Path(args.staging) / 'rebuild.json').read_text())['data_year']
            print(f'{year} is a new data year. Look at {args.staging}, update the dashboard labels, then run '
                  f'from capstone/: python -m pipeline.rebuild approve {year}')
            sys.exit(HELD)


if __name__ == '__main__':
    main()
