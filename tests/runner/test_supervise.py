"""Supervision: the time limit, failure reporting, and a stop request that is not a failure."""

from __future__ import annotations

import sys
import threading
import time

import pytest

from sluice.runner import supervise as sup
from sluice.runner.supervise import child_argv, supervise

from .conftest import Recorder

pytestmark = pytest.mark.unit


def py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


@pytest.fixture
def log(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(sup, "_logger", rec)
    return rec


# @spec RUNNER-SUP-001
def test_the_work_runs_in_a_child_process(log, tmp_path):
    marker = tmp_path / "pid"
    out = supervise(py(f"import os; open(r'{marker}', 'w').write(str(os.getpid()))"), run_id="r")
    assert out.status == "succeeded" and out.exit_code == 0
    import os

    assert int(marker.read_text()) != os.getpid()
    assert log.lines == []


# @spec RUNNER-SUP-001, RUNNER-SUP-006
def test_child_argv_runs_sluice_with_the_run_id():
    argv = child_argv(
        "run", only=["silver_sleep"], trigger="manual", run_id="20260101T070500Z-ab12"
    )
    assert argv[:3] == [sys.executable, "-m", "sluice"]
    assert "20260101T070500Z-ab12" in argv and "silver_sleep" in argv and "manual" in argv
    assert "checks" in child_argv("checks", only=None, trigger="manual", run_id="r")


# @spec RUNNER-SUP-004, RUNNER-SUP-006
@pytest.mark.parametrize(
    "code, reason",
    [(10, "table_failed"), (11, "check_raised"), (3, "crashed"), (1, "crashed")],
)
def test_a_failed_child_is_reported_with_its_reason(log, code, reason):
    out = supervise(py(f"import sys; sys.exit({code})"), run_id="r-7")
    assert out.status == "failed" and out.reason == reason and out.exit_code == code
    assert log.lines == [
        ("error", "sluice_run_failed", {"reason": reason, "exit_code": code, "run_id": "r-7"})
    ]


# @spec RUNNER-SUP-004
def test_a_child_killed_from_outside_is_crashed(log):
    out = supervise(py("import os, signal; os.kill(os.getpid(), signal.SIGKILL)"), run_id="r")
    assert out.status == "failed" and out.reason == "crashed"
    ((_, event, fields),) = log.lines
    assert event == "sluice_run_failed" and fields["exit_code"] == -9


# @spec RUNNER-SUP-002, RUNNER-SUP-004
def test_a_child_over_the_limit_is_terminated_and_reported(log):
    started = time.monotonic()
    out = supervise(py("import time; time.sleep(60)"), run_id="r", time_limit_s=0.5, kill_grace_s=5)
    assert time.monotonic() - started < 10
    assert out.status == "failed" and out.reason == "timeout"
    assert [(lvl, ev, f["reason"]) for lvl, ev, f in log.lines] == [
        ("error", "sluice_run_failed", "timeout")
    ]


# @spec RUNNER-SUP-002
def test_a_child_that_ignores_termination_is_killed_after_the_grace(log):
    stubborn = (
        "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "print('ready', flush=True); time.sleep(60)"
    )
    started = time.monotonic()
    out = supervise(py(stubborn), run_id="r", time_limit_s=1.0, kill_grace_s=0.5)
    assert time.monotonic() - started < 10
    assert out.reason == "timeout"


# @spec RUNNER-SUP-005
def test_a_stop_request_ends_the_child_and_is_not_a_failure(log):
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    started = time.monotonic()
    out = supervise(py("import time; time.sleep(60)"), run_id="r-9", stop=stop, kill_grace_s=5)
    assert time.monotonic() - started < 10
    assert out.status == "interrupted"
    assert log.lines == [("warning", "sluice_run_interrupted", {"run_id": "r-9"})]


def test_the_limits_are_thirty_minutes_and_ten_seconds():
    # @spec RUNNER-SUP-002
    assert sup.TIME_LIMIT_S == 30 * 60 and sup.KILL_GRACE_S == 10
