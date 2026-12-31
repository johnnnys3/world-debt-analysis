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

CAPSTONE = Path(__file__).resolve().parent.parent / 'capstone'
PYTHON = os.environ.get('DEBT_PIPELINE_PYTHON', str(CAPSTONE / 'bin/python'))   # the project's Python, not Airflow's
STAGING = f'{CAPSTONE}/staging/{{{{ run_id }}}}'


def notify_failure(context):
    """macOS notification. The full error is in the task log."""
    message = f"{context['task_instance'].task_id} failed. Live data was not changed. See the Airflow log."
    subprocess.run(['osascript', '-e', 'on run argv', '-e', 'display notification (item 1 of argv) with title "Debt pipeline"',
                    '-e', 'end run', message], check=False, timeout=30)


def step(task_id, command, **options):
    return BashOperator(task_id=task_id, cwd=str(CAPSTONE),
                        bash_command=f'{shlex.quote(PYTHON)} -m pipeline.monthly {command} --staging "{STAGING}"', **options)


with DAG(
    dag_id='debt_pipeline',
    description='Refresh the debt watchlist and the Power BI workbook with the latest World Bank monthly data',
    schedule='0 9 5 * *',   # 5th of the month, 09:00 UTC
    catchup=False,          # after a gap, run only the latest missed month
    max_active_runs=1,
    default_args={'retries': 0, 'on_failure_callback': notify_failure, 'execution_timeout': timedelta(minutes=30)},
    tags=['world-debt'],
) as dag:
    (step('download_monthly', 'download', retries=3, retry_delay=timedelta(minutes=10))
     >> step('build_and_check', 'build')
     >> step('publish', 'publish'))
