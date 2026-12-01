"""The daily schedule: one full run at 07:05 UTC, with catch-up after downtime.

A plain loop, no scheduler library. It keeps no state of its own: whether a run was
missed is read from the modification time of the last file a successful run writes.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sluice.logging_config import get_logger

_logger = get_logger("sluice.runner")

# After WearStream's daily Garmin capture (05:30 UTC) and hourly Whoop captures, and off
# the top of the hour, when the shared host runs its own jobs.
RUN_AT_HOUR, RUN_AT_MINUTE = 7, 5
MAX_SLEEP_S = 60.0


def _utcnow() -> datetime:
    return datetime.now(UTC)


# @spec RUNNER-SCHED-001
def most_recent_run_time(now: datetime) -> datetime:
    """The latest 07:05 UTC that is not after ``now``."""
    today = now.astimezone(UTC).replace(
        hour=RUN_AT_HOUR, minute=RUN_AT_MINUTE, second=0, microsecond=0
    )
    return today if today <= now else today - timedelta(days=1)


# @spec RUNNER-SCHED-001
def next_run_time(now: datetime) -> datetime:
    """The first 07:05 UTC strictly after ``now``."""
    return most_recent_run_time(now) + timedelta(days=1)


# @spec RUNNER-SCHED-002
def needs_catch_up(now: datetime, marker_path: str) -> bool:
    """Whether the run due at the most recent run time has not happened.

    ``marker_path`` is the last gold table in build order: the last file a successful
    run writes. Missing, or written before the most recent run time, means a run is owed.
    """
    if not os.path.exists(marker_path):
        return True
    return os.path.getmtime(marker_path) < most_recent_run_time(now).timestamp()


def _log_waiting(next_run: datetime) -> None:
    # @spec RUNNER-SCHED-006
    _logger.info("sluice_scheduler_waiting", next_run_at=next_run.isoformat())


# @spec RUNNER-SCHED-001, RUNNER-SCHED-002, RUNNER-SCHED-003, RUNNER-SCHED-004
# @spec RUNNER-SCHED-005, RUNNER-SCHED-007
def run_schedule(
    *,
    start_run: Callable[[str], object],
    marker_path: Callable[[], str],
    stop: threading.Event,
    now: Callable[[], datetime] = _utcnow,
    sleep: Callable[[float], object] | None = None,
) -> int:
    """Run until ``stop`` is set. ``start_run(trigger)`` performs one full run and returns.

    Runs never overlap, because ``start_run`` is called from this loop and returns before
    the loop goes on. A failed run is not retried: the loop waits for the next run time.
    """
    if sleep is None:
        sleep = stop.wait  # wakes at once when asked to stop

    if not stop.is_set() and needs_catch_up(now(), marker_path()):
        start_run("catch_up")
    next_run = next_run_time(now())
    _log_waiting(next_run)

    while not stop.is_set():
        current = now()
        if current >= next_run:
            start_run("schedule")
            next_run = next_run_time(now())
            _log_waiting(next_run)
            continue
        # Short sleeps, then read the clock again: a suspended host or an adjusted clock
        # cannot make the loop miss a run time or run twice for one.
        sleep(min(MAX_SLEEP_S, max((next_run - current).total_seconds(), 0.001)))
    return 0
