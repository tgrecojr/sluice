"""The command line: exit statuses, healthcheck, version, and one real run end to end."""

from __future__ import annotations

import os

import pytest

import sluice
from sluice import cli
from sluice.config import settings
from sluice.runner.registry import Registry
from sluice.runner.supervise import Outcome

from .conftest import make_table

pytestmark = pytest.mark.unit


@pytest.fixture
def lake(tmp_path, monkeypatch):
    roots = {}
    for layer in ("bronze", "silver", "gold"):
        path = tmp_path / layer
        path.mkdir()
        roots[layer] = str(path)
        monkeypatch.setattr(settings, f"{layer}_root", str(path))
        monkeypatch.setenv(f"{layer.upper()}_ROOT", str(path))
    return roots


# @spec RUNNER-CMD-001
def test_healthcheck_passes_when_the_roots_are_usable(lake):
    assert cli.main(["healthcheck"]) == 0


# @spec RUNNER-CMD-001
def test_healthcheck_names_a_missing_root(lake, monkeypatch, capsys):
    monkeypatch.setattr(settings, "gold_root", os.path.join(lake["gold"], "gone"))
    assert cli.main(["healthcheck"]) == 1
    assert "GOLD_ROOT" in capsys.readouterr().err


# @spec RUNNER-CMD-001
@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
def test_healthcheck_names_a_read_only_silver_root(lake, capsys):
    os.chmod(lake["silver"], 0o555)
    try:
        assert cli.main(["healthcheck"]) == 1
        assert "SILVER_ROOT" in capsys.readouterr().err
    finally:
        os.chmod(lake["silver"], 0o755)


# @spec RUNNER-CMD-002
def test_version_prints_package_version_and_git_sha(monkeypatch, capsys):
    monkeypatch.setenv("SLUICE_GIT_SHA", "abc1234")
    assert cli.main(["version"]) == 0
    out = capsys.readouterr().out
    assert sluice.__version__ in out and "abc1234" in out
    monkeypatch.setenv("SLUICE_GIT_SHA", "")
    cli.main(["version"])
    assert "unknown" in capsys.readouterr().out


# @spec RUNNER-CMD-003
@pytest.mark.parametrize("argv", [["frobnicate"], ["run", "--bogus"], []])
def test_bad_usage_exits_2(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2 and capsys.readouterr().err


# @spec RUNNER-RUN-003
def test_only_with_an_unknown_table_exits_2_and_starts_nothing(lake, monkeypatch, capsys):
    started = []
    monkeypatch.setattr(cli, "supervise", lambda *a, **k: started.append(a))
    assert cli.main(["run", "--only", "silver_nope"]) == 2
    assert started == [] and "silver_nope" in capsys.readouterr().err


# @spec RUNNER-REG-008
@pytest.mark.parametrize("argv", [["run"], ["checks"], ["schedule"]])
def test_an_invalid_registry_exits_2_before_anything_runs(lake, monkeypatch, capsys, argv):
    started = []
    monkeypatch.setattr(cli, "load_registry", lambda: Registry([make_table("lonely")], []))
    monkeypatch.setattr(cli, "supervise", lambda *a, **k: started.append(a))
    assert cli.main(argv) == 2
    assert started == [] and "lonely_freshness" in capsys.readouterr().err


# @spec RUNNER-SUP-007
@pytest.mark.parametrize(
    "outcome, code",
    [
        (Outcome("succeeded", None, 0), 0),
        (Outcome("failed", "table_failed", 10), 1),
        (Outcome("failed", "timeout", None), 1),
        (Outcome("failed", "crashed", -9), 1),
        (Outcome("interrupted", None, None), 1),
    ],
)
@pytest.mark.parametrize("command", ["run", "checks"])
def test_run_and_checks_exit_0_or_1(lake, monkeypatch, outcome, code, command):
    monkeypatch.setattr(cli, "supervise", lambda *a, **k: outcome)
    assert cli.main([command]) == code


# @spec RUNNER-SUP-001, RUNNER-SUP-003, RUNNER-RUN-001
def test_a_real_run_over_empty_bronze_builds_every_table(lake):
    """End to end through a real child process: an empty lake yields every table, empty."""
    assert cli.main(["run"]) == 0
    built = sorted(
        os.path.relpath(os.path.join(dp, f), lake[layer])
        for layer in ("silver", "gold")
        for dp, _, fs in os.walk(lake[layer])
        for f in fs
    )
    assert built == sorted(
        [
            "sleep/_garmin.parquet",
            "sleep/_whoop.parquet",
            "sleep/silver_sleep.parquet",
            "workouts/silver_workouts.parquet",
            "workout_splits/silver_workout_splits.parquet",
            "workout_samples/silver_workout_samples.parquet",
            "workout_sensors/silver_workout_sensors.parquet",
            "whoop_workouts/silver_whoop_workouts.parquet",
            "recovery/silver_recovery.parquet",
            "strain/silver_strain.parquet",
            "daily/silver_daily.parquet",
            "body/silver_body.parquet",
            "fitness/silver_fitness.parquet",
            "wellness/daily_wellness.parquet",
        ]
    )


# @spec RUNNER-RUN-004
def test_real_checks_over_an_empty_lake_report_missing_tables_but_do_not_fail_the_run(lake):
    # Every check returns a failing ERROR result for a missing table; none raises.
    assert cli.main(["checks"]) == 0
    assert os.listdir(lake["silver"]) == [] and os.listdir(lake["gold"]) == []
