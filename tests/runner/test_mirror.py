"""A run started by hand also writes its log lines to the container's log."""

from __future__ import annotations

import json
import sys

import pytest
import structlog

from sluice.logging_config import configure_logging, get_logger
from sluice.runner import supervise as sup
from sluice.runner.mirror import Tee, container_log, log_stream
from sluice.runner.run import bind_run_id
from sluice.runner.supervise import supervise

from .conftest import Recorder

pytestmark = pytest.mark.unit


# @spec RUNNER-LOG-010
def test_container_log_opens_the_main_process_stdout_when_it_is_a_different_file(tmp_path):
    main = tmp_path / "main.log"
    main.write_text("earlier line\n")
    with open(tmp_path / "own.log", "w") as own:
        stream = container_log(str(main), own)
        assert stream is not None
        stream.write("mirrored\n")
        stream.close()
    assert main.read_text() == "earlier line\nmirrored\n"  # appended, never truncated


# @spec RUNNER-LOG-010
def test_nothing_is_mirrored_when_stdout_already_is_the_main_process_stdout(tmp_path):
    main = tmp_path / "main.log"
    with open(main, "w") as own:  # the scheduler and the runs it starts
        assert container_log(str(main), own) is None


# @spec RUNNER-LOG-011
def test_a_missing_or_unopenable_main_stdout_means_no_mirror(tmp_path):
    with open(tmp_path / "own.log", "w") as own:
        assert container_log(str(tmp_path / "absent"), own) is None
        assert container_log(str(tmp_path), own) is None  # a directory cannot be opened for writing
    assert log_stream(str(tmp_path / "absent")) is None


# @spec RUNNER-LOG-010, RUNNER-LOG-011
def test_tee_writes_everywhere_and_survives_a_stream_going_away(tmp_path):
    a, b = open(tmp_path / "a", "w"), open(tmp_path / "b", "w")
    tee = Tee(a, b)
    tee.write("one\n")
    b.close()
    tee.write("two\n")  # must not raise
    tee.flush()
    a.close()
    assert (tmp_path / "a").read_text() == "one\ntwo\n"
    assert (tmp_path / "b").read_text() == "one\n"


# @spec RUNNER-LOG-010
def test_log_lines_reach_both_stdout_and_the_container_log(tmp_path, capfd):
    main = tmp_path / "main.log"
    main.touch()
    stream = log_stream(str(main))
    assert stream is not None
    configure_logging("INFO", "production", stream=stream)
    bind_run_id("r-1", "manual")
    get_logger("mirror-test").info("sluice_table_built", table="silver_body", rows=3)
    sys.stdout.flush()
    for text in (capfd.readouterr().out, main.read_text()):
        (line,) = [ln for ln in text.splitlines() if ln.strip()]
        rec = json.loads(line)
        assert rec["event"] == "sluice_table_built" and rec["rows"] == 3


# @spec RUNNER-LOG-009
def test_every_line_of_a_run_carries_its_trigger(capsys):
    configure_logging("INFO", "production")
    bind_run_id("r-2", "manual")
    get_logger("trigger-test").warning("sluice_check_result", check="x")
    rec = json.loads(capsys.readouterr().out.strip())
    assert rec["run_id"] == "r-2" and rec["trigger"] == "manual"
    structlog.contextvars.clear_contextvars()
    bind_run_id("r-3")  # no trigger given: only the run id is bound
    assert structlog.contextvars.get_contextvars() == {"run_id": "r-3"}


# @spec RUNNER-LOG-009
def test_the_supervisors_lines_carry_the_trigger_too(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(sup, "_logger", rec)
    supervise([sys.executable, "-c", "import sys; sys.exit(10)"], run_id="r-4", trigger="manual")
    assert rec.lines == [
        (
            "error",
            "sluice_run_failed",
            {"reason": "table_failed", "exit_code": 10, "run_id": "r-4", "trigger": "manual"},
        )
    ]
