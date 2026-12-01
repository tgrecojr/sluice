"""The daily schedule: 07:05 UTC, catch-up on start, and a loop that reads the clock."""

from __future__ import annotations

import os
import threading
from datetime import UTC, datetime, timedelta

import pytest

from sluice.runner import schedule as sched
from sluice.runner.schedule import (
    most_recent_run_time,
    needs_catch_up,
    next_run_time,
    run_schedule,
)

from .conftest import Recorder

pytestmark = pytest.mark.unit


def utc(*a) -> datetime:
    return datetime(*a, tzinfo=UTC)


class FakeClock:
    """A clock that only moves when the loop sleeps; stops the loop at ``until``."""

    def __init__(self, start: datetime, until: datetime, stop: threading.Event) -> None:
        self.now, self.until, self.stop, self.sleeps = start, until, stop, []

    def __call__(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)
        if self.now >= self.until:
            self.stop.set()


@pytest.fixture
def log(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(sched, "_logger", rec)
    return rec


def loop(start, until, marker, *, outcome="succeeded"):
    stop = threading.Event()
    clock = FakeClock(start, until, stop)
    runs: list[tuple[str, datetime]] = []
    active = {"n": 0, "max": 0}

    def start_run(trigger: str) -> str:
        active["n"] += 1
        active["max"] = max(active["max"], active["n"])
        runs.append((trigger, clock.now))
        clock.now += timedelta(minutes=3)  # a run takes a while
        active["n"] -= 1
        return outcome

    code = run_schedule(
        start_run=start_run, marker_path=lambda: marker, stop=stop, now=clock, sleep=clock.sleep
    )
    return code, runs, clock, active


def touch(path, when: datetime) -> str:
    open(path, "w").close()
    os.utime(path, (when.timestamp(), when.timestamp()))
    return str(path)


# @spec RUNNER-SCHED-001
def test_run_times_are_0705_utc():
    assert next_run_time(utc(2026, 12, 1, 7, 4, 59)) == utc(2026, 12, 1, 7, 5)
    assert next_run_time(utc(2026, 12, 1, 7, 5)) == utc(2026, 12, 2, 7, 5)
    assert most_recent_run_time(utc(2026, 12, 1, 7, 5)) == utc(2026, 12, 1, 7, 5)
    assert most_recent_run_time(utc(2026, 12, 1, 7, 4)) == utc(2026, 11, 30, 7, 5)


# @spec RUNNER-SCHED-001, RUNNER-SCHED-003
def test_one_run_each_day_at_0705_and_never_two_at_once(log, tmp_path):
    marker = touch(tmp_path / "m.parquet", utc(2026, 12, 1, 7, 6))  # today's run already happened
    code, runs, _, active = loop(utc(2026, 12, 1, 8, 0), utc(2026, 12, 4, 8, 0), marker)
    assert code == 0
    assert [t for t, _ in runs] == ["schedule"] * 3
    assert [w for _, w in runs] == [utc(2026, 12, d, 7, 5) for d in (2, 3, 4)]
    assert active["max"] == 1


# @spec RUNNER-SCHED-002
@pytest.mark.parametrize(
    "now, marker_time, expect",
    [
        (utc(2026, 12, 1, 9, 0), utc(2026, 12, 1, 7, 6), False),  # today's run is on disk
        (utc(2026, 12, 1, 9, 0), utc(2026, 11, 30, 7, 6), True),  # missed today's
        (
            utc(2026, 12, 1, 3, 0),
            utc(2026, 11, 30, 7, 6),
            False,
        ),  # before 07:05, yesterday's is fine
        (utc(2026, 12, 1, 3, 0), utc(2026, 11, 29, 7, 6), True),  # before 07:05, yesterday's missed
        (utc(2026, 12, 1, 9, 0), None, True),  # never built
    ],
)
def test_needs_catch_up(tmp_path, now, marker_time, expect):
    path = str(tmp_path / "m.parquet")
    if marker_time is not None:
        touch(path, marker_time)
    assert needs_catch_up(now, path) is expect


# @spec RUNNER-SCHED-002
def test_catch_up_runs_at_once_on_start_then_the_schedule_resumes(log, tmp_path):
    marker = touch(tmp_path / "m.parquet", utc(2026, 11, 29, 7, 6))
    _, runs, _, _ = loop(utc(2026, 12, 1, 3, 0), utc(2026, 12, 1, 8, 0), marker)
    assert runs == [("catch_up", utc(2026, 12, 1, 3, 0)), ("schedule", utc(2026, 12, 1, 7, 5))]


# @spec RUNNER-SCHED-004
def test_a_failed_run_is_not_retried_and_the_schedule_goes_on(log, tmp_path):
    marker = touch(tmp_path / "m.parquet", utc(2026, 12, 1, 7, 6))
    _, runs, _, _ = loop(utc(2026, 12, 1, 8, 0), utc(2026, 12, 3, 8, 0), marker, outcome="failed")
    assert [w for _, w in runs] == [utc(2026, 12, 2, 7, 5), utc(2026, 12, 3, 7, 5)]


# @spec RUNNER-SCHED-005
def test_waiting_sleeps_in_short_steps_and_reads_the_clock(log, tmp_path):
    marker = touch(tmp_path / "m.parquet", utc(2026, 12, 1, 7, 6))
    _, runs, clock, _ = loop(utc(2026, 12, 1, 8, 0), utc(2026, 12, 2, 7, 10), marker)
    assert clock.sleeps and max(clock.sleeps) <= 60 and min(clock.sleeps) > 0
    assert [w for _, w in runs] == [utc(2026, 12, 2, 7, 5)]  # arrived on time, not late


# @spec RUNNER-SCHED-005
def test_a_jump_of_the_clock_past_the_run_time_still_runs_once(log, tmp_path):
    marker = touch(tmp_path / "m.parquet", utc(2026, 12, 1, 7, 6))
    stop = threading.Event()
    clock = FakeClock(utc(2026, 12, 2, 7, 0), utc(2026, 12, 2, 12, 0), stop)
    runs: list[datetime] = []
    jumped = {"done": False}

    def sleep(seconds: float) -> None:
        if not jumped["done"]:
            jumped["done"] = True
            clock.now += timedelta(hours=2)  # the host was suspended across 07:05
        clock.sleep(seconds)

    run_schedule(
        start_run=lambda trigger: runs.append(clock.now) or "succeeded",
        marker_path=lambda: marker,
        stop=stop,
        now=clock,
        sleep=sleep,
    )
    assert len(runs) == 1


# @spec RUNNER-SCHED-006
def test_waiting_line_on_start_and_after_each_run(log, tmp_path):
    marker = touch(tmp_path / "m.parquet", utc(2026, 12, 1, 7, 6))
    loop(utc(2026, 12, 1, 8, 0), utc(2026, 12, 2, 8, 0), marker)
    waiting = log.events("sluice_scheduler_waiting")
    assert [lvl for lvl, _, _ in waiting] == ["info", "info"]
    assert [f["next_run_at"] for _, _, f in waiting] == [
        "2026-12-02T07:05:00+00:00",
        "2026-12-03T07:05:00+00:00",
    ]


# @spec RUNNER-SCHED-007
def test_a_stop_request_while_waiting_exits_0(log, tmp_path):
    marker = touch(tmp_path / "m.parquet", utc(2026, 12, 1, 7, 6))
    stop = threading.Event()
    stop.set()
    runs: list[str] = []
    code = run_schedule(
        start_run=runs.append,
        marker_path=lambda: marker,
        stop=stop,
        now=lambda: utc(2026, 12, 1, 8, 0),
        sleep=lambda s: None,
    )
    assert code == 0 and runs == []
