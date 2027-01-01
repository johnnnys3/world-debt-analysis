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
import contextlib, importlib.util, io, json, sys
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
    with mock.patch.object(module.subprocess, "run", side_effect=error) as run, \
         mock.patch.object(module.sys, "platform", "darwin"):   # the pop-up is only tried on a Mac
        try:
            module.notify_failure({"task_instance": mock.Mock(task_id="publish")})
            return run.called
        except Exception:
            return False
# A failure with a Slack address set: what is sent, and what ends up in the log when Slack cannot be reached.
SECRET = "https://hooks.slack.com/services/T0/B0/secret"
def slack(address, error=None):
    log = io.StringIO()
    with mock.patch.dict("os.environ", {"DEBT_PIPELINE_SLACK_WEBHOOK": address}), \
         mock.patch.object(module.subprocess, "run"), contextlib.redirect_stdout(log), \
         mock.patch.object(module.urllib.request, "urlopen", side_effect=error) as urlopen:
        module.notify_failure({"task_instance": mock.Mock(task_id="publish")})
    sent = [[c.args[0].full_url, c.args[0].get_header("Content-type"), json.loads(c.args[0].data), c.kwargs["timeout"]]
            for c in urlopen.call_args_list]
    return {"sent": sent, "log": log.getvalue()}
# Airflow may print other things too, so mark where our answer starts.
print("RESULT" + json.dumps({
    "id": dag.dag_id, "tasks": [t.task_id for t in dag.topological_sort()],
    "after_gap": after_gap.logical_date.isoformat()[:16], "max_active_runs": dag.max_active_runs,
    "retries": {t.task_id: t.retries for t in dag.tasks},
    "retry_hours": {t.task_id: t.retries * t.retry_delay.total_seconds() / 3600 for t in dag.tasks},
    "alert_survives": {"missing": alert_survives(FileNotFoundError("osascript")),
                       "hangs": alert_survives(module.subprocess.TimeoutExpired("osascript", 30))},
    "slack": {"set": slack(SECRET), "not set": slack(""), "down": slack(SECRET, OSError("no network")),
              "typo": slack("hooks.slack.com/services/T0/B0/secret")},
    "alerts": all(t.on_failure_callback for t in dag.tasks),
    "commands": {t.task_id: t.bash_command for t in dag.tasks},
    "rules": {t.task_id: str(getattr(t.trigger_rule, "value", t.trigger_rule)) for t in dag.tasks},
    "skip_codes": {t.task_id: list(t.skip_on_exit_code) for t in dag.tasks},
    "alerts_when_skipped": [t.task_id for t in dag.tasks if t.on_skipped_callback]}))
'''


# Runs once and is shared by all the tests below, because loading Airflow is slow.
@pytest.fixture(scope='module')
def dag(tmp_path_factory):
    if not AIRFLOW_PYTHON.exists():
        pytest.skip('Airflow is not installed here (set AIRFLOW_PYTHON)')
    env = {**os.environ, 'AIRFLOW_HOME': str(tmp_path_factory.mktemp('airflow'))}   # never the real metadata database
    env.pop('DEBT_PIPELINE_SLACK_WEBHOOK', None)   # never a fake failure in a real channel
    # Run the script above and read its answer.
    done = subprocess.run([AIRFLOW_PYTHON, '-c', INSPECT, DAG_FILE], capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.split('RESULT')[1])


def test_steps_run_in_order(dag):
    """The yearly steps come first, so the monthly refresh builds on the newest yearly data."""
    assert dag['id'] == 'debt_pipeline'
    assert dag['tasks'] == ['download_yearly', 'rebuild', 'publish_yearly',
                            'download_monthly', 'build_and_check', 'publish']


def test_a_missed_run_starts_when_airflow_is_back(dag):
    # last run 5 October, Airflow back on 20 December: run December's, not a backlog
    assert dag['after_gap'] == '2026-12-05T09:00'


def test_runs_never_overlap(dag):
    """Two runs at once could publish over each other."""
    assert dag['max_active_runs'] == 1


def test_only_the_downloads_retry(dag):
    assert dag['retries'].pop('download_yearly') >= 2
    assert dag['retries'].pop('download_monthly') >= 2
    assert set(dag['retries'].values()) == {0}   # a failed data check will not fix itself


def test_the_downloads_keep_trying_while_the_computer_sleeps(dag):
    assert dag['retry_hours']['download_yearly'] >= 12
    assert dag['retry_hours']['download_monthly'] >= 12


def test_a_held_year_is_visible_and_the_monthly_refresh_goes_on(dag):
    assert dag['skip_codes']['publish_yearly'] == [99]   # what the rebuild module ends with when it holds
    assert dag['alerts_when_skipped'] == ['publish_yearly']
    assert dag['rules']['download_monthly'] == 'none_failed'   # skipped is fine, failed is not
    assert dag['rules']['publish_yearly'] == 'all_success'


def test_the_monthly_steps_do_not_clear_a_held_rebuild(dag):
    """The monthly publish deletes its work folder, so the yearly steps need their own."""
    folder = {task: command.split('--staging ')[1] for task, command in dag['commands'].items() if '--staging' in command}
    assert folder['rebuild'] == folder['publish_yearly']
    assert folder['build_and_check'] == folder['publish'] == folder['download_monthly']
    assert folder['rebuild'] != folder['publish']


def test_every_step_alerts_on_failure(dag):
    """A step without an alert could fail for months before anyone looks."""
    assert dag['alerts']


def test_a_broken_alert_does_not_raise(dag):
    """An error in the notification would hide the real one."""
    assert dag['alert_survives'] == {'missing': True, 'hangs': True}


def test_a_failure_is_posted_to_slack(dag):
    (address, content_type, message, timeout), = dag['slack']['set']['sent']
    assert address == 'https://hooks.slack.com/services/T0/B0/secret'
    assert content_type == 'application/json'
    assert list(message) == ['text'] and 'publish failed' in message['text']
    assert timeout <= 30


def test_slack_is_optional(dag):
    assert dag['slack']['not set'] == {'sent': [], 'log': ''}


def test_a_slack_problem_is_logged_without_the_secret_address(dag):
    """Getting here at all means that nothing was raised."""
    for case in ('down', 'typo'):
        assert 'Could not post to Slack' in dag['slack'][case]['log'], case
        assert 'secret' not in dag['slack'][case]['log'], case
