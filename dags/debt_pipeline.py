"""Monthly debt refresh. The logic is in capstone/pipeline; this file only orders and schedules the steps.

Install: link this file into ~/airflow/dags (see the README).
"""
import os
import shlex
import subprocess
from datetime import timedelta
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

# resolve() follows the link in ~/airflow/dags back to the real project folder.
CAPSTONE = Path(__file__).resolve().parent.parent / 'capstone'
PYTHON = os.environ.get('DEBT_PIPELINE_PYTHON', str(CAPSTONE / 'bin/python'))   # the project's Python, not Airflow's
# One work folder per run. Airflow replaces {{ run_id }} with the id of the run (the f-string needs four braces for two).
STAGING = f'{CAPSTONE}/staging/{{{{ run_id }}}}'


def notify_failure(context):
    """macOS notification. The full error is in the task log."""
    message = f"{context['task_instance'].task_id} failed. Live data was not changed. See the Airflow log."
    # The message is passed as an argument, not pasted into the script, so quotes in it cannot break anything.
    # A failed notification must not hide the real error, so nothing here may raise.
    try:
        subprocess.run(['osascript', '-e', 'on run argv', '-e', 'display notification (item 1 of argv) with title "Debt pipeline"',
                        '-e', 'end run', message], check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:   # not a Mac, or osascript hung
        print(f'Could not show the notification: {error}')


# One Airflow task that runs one pipeline step. The quotes matter because the project path has spaces.
def step(task_id, command, **options):
    return BashOperator(task_id=task_id, cwd=str(CAPSTONE),
                        bash_command=f'{shlex.quote(PYTHON)} -m pipeline.monthly {command} --staging "{STAGING}"', **options)


with DAG(
    dag_id='debt_pipeline',
    description='Refresh the debt watchlist and the Power BI workbook with the latest World Bank monthly data',
    schedule='0 9 5 * *',   # 5th of the month, 09:00 UTC
    catchup=False,          # after a gap, run only the latest missed month
    # Two runs at once could publish over each other.
    max_active_runs=1,
    # These apply to every task. No retries by default: a failed data check gives the same answer again.
    default_args={'retries': 0, 'on_failure_callback': notify_failure, 'execution_timeout': timedelta(minutes=30)},
    tags=['world-debt'],
) as dag:
    # >> means "then". Only the download retries, because network errors often fix themselves.
    (step('download_monthly', 'download', retries=3, retry_delay=timedelta(minutes=10))
     >> step('build_and_check', 'build')
     >> step('publish', 'publish'))
