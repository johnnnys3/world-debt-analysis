"""Monthly debt refresh, with a yearly rebuild when the World Bank changed its yearly data. The logic is in capstone/pipeline; this file only orders and schedules the steps.

Install: link this file into ~/airflow/dags (see the README).
"""
import json
import os
import shlex
import subprocess
import sys
import urllib.request
from datetime import timedelta
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

# resolve() follows the link in ~/airflow/dags back to the real project folder.
CAPSTONE = Path(__file__).resolve().parent.parent / 'capstone'
# The project's Python, not Airflow's: the one you name, else .venv from the README, else the older one in capstone/.
VENV = CAPSTONE.parent / '.venv/bin/python'
PYTHON = os.environ.get('DEBT_PIPELINE_PYTHON') or str(VENV if VENV.exists() else CAPSTONE / 'bin/python')
# One work folder per run. Airflow replaces {{ run_id }} with the id of the run (the f-string needs four braces for two).
STAGING = f'{CAPSTONE}/staging/{{{{ run_id }}}}'
# Not the same folder: the monthly publish deletes its own, and a held rebuild must stay to be looked at.
YEARLY_STAGING = f'{CAPSTONE}/staging/yearly-{{{{ run_id }}}}'


def notify_failure(context):
    """Airflow calls this when a task has failed and has no retries left."""
    notify(f"{context['task_instance'].task_id} failed. It changed no live data. See the Airflow log.")


def notify_held(context):
    """Airflow calls this when publish_yearly is skipped, which means a new data year is held."""
    notify('A new data year is waiting for your approval. The log of publish_yearly says what to do.')


def notify(message):
    """Slack if you set it up, and a pop-up on a Mac. The full story is in the task log, on every system."""
    # A failed notification must not hide the real error, so nothing here may raise.
    post_to_slack(message)
    if sys.platform != 'darwin':
        return
    # The message is passed as an argument, not pasted into the script, so quotes in it cannot break anything.
    try:
        subprocess.run(['osascript', '-e', 'on run argv', '-e', 'display notification (item 1 of argv) with title "Debt pipeline"',
                        '-e', 'end run', message], check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:   # osascript is missing or hung
        print(f'Could not show the notification: {error}')


def post_to_slack(message):
    """Does nothing without an address. The address is a password: anyone who has it can post, so never print it."""
    address = os.environ.get('DEBT_PIPELINE_SLACK_WEBHOOK')
    if not address:
        return
    try:
        request = urllib.request.Request(address, json.dumps({'text': f'Debt pipeline: {message}'}).encode(),
                                         {'Content-Type': 'application/json'})
        urllib.request.urlopen(request, timeout=15).close()
    except Exception as error:   # any kind: a typing error in the address raises others than a lost connection
        # Only the kind of error and Slack's status number, because the full text can contain the address.
        print('Could not post to Slack:', type(error).__name__, getattr(error, 'code', ''))


# One Airflow task that runs one pipeline step. The quotes matter because the project path has spaces.
def step(task_id, module, command, staging=None, **options):
    return BashOperator(task_id=task_id, cwd=str(CAPSTONE),
                        bash_command=f'{shlex.quote(PYTHON)} -m pipeline.{module} {command}'
                                     + (f' --staging "{staging}"' if staging else ''), **options)


with DAG(
    dag_id='debt_pipeline',
    description='Rebuild the debt data when the World Bank changed it, then refresh the watchlist with monthly data',
    schedule='0 9 5 * *',   # 5th of the month, 09:00 UTC
    catchup=False,          # after a gap, run only the latest missed month
    # Two runs at once could publish over each other.
    max_active_runs=1,
    # These apply to every task. No retries by default: a failed data check gives the same answer again.
    default_args={'retries': 0, 'on_failure_callback': notify_failure, 'execution_timeout': timedelta(minutes=30)},
    tags=['world-debt'],
) as dag:
    # >> means "then". Only the downloads retry, because network errors often fix themselves.
    # Every 15 minutes for 12 hours: a laptop with its lid closed can use up a try each time it wakes for a moment.
    download = {'retries': 48, 'retry_delay': timedelta(minutes=15)}
    # publish_yearly ends with exit code 99 when it holds a new data year. Airflow shows that as skipped, and
    # none_failed lets the monthly refresh go on after it. The other yearly outcomes are a normal success.
    (step('download_yearly', 'yearly', 'download', **download)
     >> step('rebuild', 'rebuild', 'build', YEARLY_STAGING)
     >> step('publish_yearly', 'rebuild', 'publish', YEARLY_STAGING, skip_on_exit_code=99, on_skipped_callback=notify_held)
     >> step('download_monthly', 'monthly', 'download', STAGING, trigger_rule='none_failed', **download)
     >> step('build_and_check', 'monthly', 'build', STAGING)
     >> step('publish', 'monthly', 'publish', STAGING))
