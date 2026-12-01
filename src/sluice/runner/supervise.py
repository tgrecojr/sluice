"""Supervision: each run's work happens in a child process, watched by its parent.

The parent enforces the time limit and reports a run that failed, crashed or timed out,
so a child that dies without logging anything is still reported. A stop request (the
container being stopped or redeployed) is not a failure: the catch-up rule reruns the
work when the container starts again.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass

from sluice.logging_config import get_logger
from sluice.runner.run import EXIT_CHECK_RAISED, EXIT_OK, EXIT_TABLE_FAILED

_logger = get_logger("sluice.runner")

TIME_LIMIT_S = 30 * 60
KILL_GRACE_S = 10
_POLL_S = 0.1

_REASONS = {EXIT_TABLE_FAILED: "table_failed", EXIT_CHECK_RAISED: "check_raised"}


@dataclass(frozen=True)
class Outcome:
    """How a supervised run ended: ``succeeded``, ``failed`` or ``interrupted``."""

    status: str
    reason: str | None
    exit_code: int | None


# @spec RUNNER-SUP-001, RUNNER-SUP-006
def child_argv(command: str, *, only: Sequence[str] | None, trigger: str, run_id: str) -> list[str]:
    """The command line of the child process that does one run's work."""
    argv = [sys.executable, "-m", "sluice", "_child", command]
    argv += ["--trigger", trigger, "--run-id", run_id]
    if only:
        argv += ["--only", *only]
    return argv


# @spec RUNNER-SUP-002
def _end(proc: subprocess.Popen, kill_grace_s: float) -> None:
    """Ask the child to terminate, and kill it if it has not exited after the grace."""
    proc.terminate()
    try:
        proc.wait(timeout=kill_grace_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


# @spec RUNNER-SUP-001, RUNNER-SUP-002, RUNNER-SUP-004, RUNNER-SUP-005, RUNNER-SUP-006
def supervise(
    argv: Sequence[str],
    *,
    run_id: str,
    time_limit_s: float = TIME_LIMIT_S,
    kill_grace_s: float = KILL_GRACE_S,
    stop: threading.Event | None = None,
    trigger: str | None = None,
) -> Outcome:
    """Run ``argv`` as a child process and report how it ended.

    ``trigger``, when given, is added to the lines logged here, as it is to the child's.
    """
    who = {"run_id": run_id} if trigger is None else {"run_id": run_id, "trigger": trigger}
    proc = subprocess.Popen(list(argv))
    deadline = time.monotonic() + time_limit_s
    while proc.poll() is None:
        if stop is not None and stop.is_set():
            _end(proc, kill_grace_s)
            break
        if time.monotonic() >= deadline:
            _end(proc, kill_grace_s)
            _logger.error("sluice_run_failed", reason="timeout", exit_code=None, **who)
            return Outcome("failed", "timeout", None)
        time.sleep(_POLL_S)

    # A stop request wins even if the child got the same signal and exited first:
    # being told to stop is not a failure, and nothing should page for it.
    if stop is not None and stop.is_set():
        _logger.warning("sluice_run_interrupted", **who)
        return Outcome("interrupted", None, None)

    code = proc.returncode
    if code == EXIT_OK:
        return Outcome("succeeded", None, code)
    reason = _REASONS.get(code, "crashed")
    _logger.error("sluice_run_failed", reason=reason, exit_code=code, **who)
    return Outcome("failed", reason, code)
