"""The DAG file, loaded by the real Airflow install (its own Python, so it runs as a subprocess)."""
import json
import os
import subprocess
from pathlib import Path

import pytest

# Airflow has its own Python. Point AIRFLOW_PYTHON elsewhere if yours is not in ~/airflow.
AIRFLOW_PYTHON = Path(os.environ.get('AIRFLOW_PYTHON', Path.home() / 'airflow/.venv/bin/python'))
DAG_FILE = Path(__file__).parent.parent / 'dags/debt_pipeline.py'

# A small script run by Airflow's Python. It loads the DAG file and prints the facts the tests need as JSON.
INSPECT = '''
import importlib.util, json, sys
from unittest import mock
import pendulum
from airflow.serialization.serialized_objects import DagSerialization
from airflow.timetables.base import DataInterval, TimeRestriction
# Load the DAG file from its path (first argument).
spec = importlib.util.spec_from_file_location("debt_pipeline", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
dag = module.dag
# Pretend the last run was on 5 October and today is 20 December, then ask when the next run is due.
last = pendulum.datetime(2026, 10, 5, 9)
now = pendulum.datetime(2026, 12, 20)
timetable = DagSerialization.from_dict(DagSerialization.to_dict(dag)).timetable   # what the scheduler uses
with mock.patch("airflow.timetables.trigger.utcnow", return_value=now):
    after_gap = timetable.next_dagrun_info(
        last_automated_data_interval=DataInterval.exact(last),
        restriction=TimeRestriction(earliest=None, latest=None, catchup=dag.catchup))
# Call the failure alert where osascript is missing, and where it hangs. Neither may raise.
def alert_survives(error):
    with mock.patch.object(module.subprocess, "run", side_effect=error):
        try:
            module.notify_failure({"task_instance": mock.Mock(task_id="publish")})
            return True
        except Exception:
            return False
# Airflow may print other things too, so mark where our answer starts.
print("RESULT" + json.dumps({
    "id": dag.dag_id, "tasks": [t.task_id for t in dag.topological_sort()],
    "after_gap": after_gap.logical_date.isoformat()[:16], "max_active_runs": dag.max_active_runs,
    "retries": {t.task_id: t.retries for t in dag.tasks},
    "alert_survives": {"missing": alert_survives(FileNotFoundError("osascript")),
                       "hangs": alert_survives(module.subprocess.TimeoutExpired("osascript", 30))},
    "alerts": all(t.on_failure_callback for t in dag.tasks)}))
'''


# Runs once and is shared by all the tests below, because loading Airflow is slow.
@pytest.fixture(scope='module')
def dag(tmp_path_factory):
    if not AIRFLOW_PYTHON.exists():
        pytest.skip('Airflow is not installed here (set AIRFLOW_PYTHON)')
    env = {**os.environ, 'AIRFLOW_HOME': str(tmp_path_factory.mktemp('airflow'))}   # never the real metadata database
    # Run the script above and read its answer.
    done = subprocess.run([AIRFLOW_PYTHON, '-c', INSPECT, DAG_FILE], capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.split('RESULT')[1])


def test_steps_run_in_order(dag):
    assert dag['id'] == 'debt_pipeline'
    assert dag['tasks'] == ['download_monthly', 'build_and_check', 'publish']


def test_a_missed_run_starts_when_airflow_is_back(dag):
    # last run 5 October, Airflow back on 20 December: run December's, not a backlog
    assert dag['after_gap'] == '2026-12-05T09:00'


def test_runs_never_overlap(dag):
    assert dag['max_active_runs'] == 1


def test_only_the_download_retries(dag):
    assert dag['retries']['download_monthly'] >= 2
    assert dag['retries']['build_and_check'] == 0   # a failed data check will not fix itself


def test_every_step_alerts_on_failure(dag):
    assert dag['alerts']


def test_a_broken_alert_does_not_raise(dag):
    assert dag['alert_survives'] == {'missing': True, 'hangs': True}
