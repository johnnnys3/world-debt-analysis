"""Monthly refresh in three steps, each safe to run again:

    python -m pipeline.monthly download --staging DIR   # World Bank -> DIR/monthly_signs.csv
    python -m pipeline.monthly build    --staging DIR   # rescore and rebuild the workbook in DIR, then check
    python -m pipeline.monthly publish  --staging DIR   # swap the checked files into datasets/, then delete DIR

Run from capstone/. The live files change only in the last step.
"""
import argparse
import shutil
from pathlib import Path

import pandas as pd

import update_monthly

from . import checks, rebuild
from .publish import publish_files, publish_lock

# The capstone/ folder, which holds the live datasets/ and models/.
HOME = Path(__file__).parent.parent
# The only files this pipeline publishes: the first feeds the Streamlit app, the second feeds Power BI.
OUTPUTS = ['datasets/watchlist_latest.csv', 'datasets/powerbi_data.xlsx']
# Copied into staging by build(). If the live ones differ later, a yearly rebuild was published in between.
INPUTS = [name for name in rebuild.OUTPUTS if name not in OUTPUTS]


def download(staging):
    """Save the latest monthly signs in staging, so that a failed build can run again without a new download."""
    staging = Path(staging)
    staging.mkdir(parents=True, exist_ok=True)
    # Latest reserves and inflation for every country in the World Bank monthly data.
    signs = update_monthly.monthly_signs(update_monthly.start_month())
    signs.rename_axis('country_code').to_csv(staging / 'monthly_signs.csv')


def build(home, staging, today=None):
    """Check the download, rescore in staging and check the result. `today`: a month, which only the tests set."""
    home, staging = Path(home), Path(staging)
    (staging / 'CHECKED').unlink(missing_ok=True)   # an earlier build's approval does not count
    # Read the download back. CSV stores months as text ('2026-07'), so turn them into real months again.
    signs = pd.read_csv(staging / 'monthly_signs.csv', index_col='country_code')
    for column in [c for c in signs.columns if c.endswith('as_of')]:
        signs[column] = pd.PeriodIndex(signs[column], freq='M')
    # The download also covers countries outside this project, so check only our 120.
    ours = pd.read_csv(home / 'datasets/watchlist_2026.csv')['country_code']
    checks.check_monthly_signs(signs[signs.index.isin(ours)], today or pd.Timestamp.today().to_period('M'))

    for folder in ('datasets', 'models'):   # work on a copy
        shutil.copytree(home / folder, staging / folder, dirs_exist_ok=True)
    # Rescore every country and rebuild the Power BI workbook, all inside the staging copy.
    update_monthly.main(staging, signs)
    # Compare with what is live now. On the very first run there is no live file, so use the yearly watchlist.
    live = home / OUTPUTS[0]
    checks.check_watchlist(pd.read_csv(staging / OUTPUTS[0]),
                           previous=pd.read_csv(live if live.exists() else home / 'datasets/watchlist_2026.csv'))
    # Reached only if every check passed. publish() refuses to run without this marker.
    (staging / 'CHECKED').touch()


def publish(home, staging):
    """Put the checked files live, unless the yearly data changed since they were built."""
    staging = Path(staging)
    with publish_lock(home):   # so no yearly publish can come between the comparison and the swap
        checks.require((staging / 'CHECKED').exists(), f'{staging} has not passed the checks, or was already published')
        checks.require(all((staging / n).read_bytes() == (Path(home) / n).read_bytes() for n in INPUTS),
                       f'The yearly data changed after {staging} was built: build again')
        publish_files(staging, home, OUTPUTS)
    shutil.rmtree(staging, ignore_errors=True)   # the data is live: a cleanup problem is not a failed publish


# Command line entry point. This is what Airflow calls.
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('step', choices=['download', 'build', 'publish'])
    parser.add_argument('--staging', required=True)
    args = parser.parse_args()
    # download only needs the staging folder; the other two also need the live folder.
    if args.step == 'download':
        download(args.staging)
    else:
        {'build': build, 'publish': publish}[args.step](HOME, args.staging)
