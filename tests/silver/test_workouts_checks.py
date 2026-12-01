"""Workouts, splits, samples, sensors and Whoop workouts: metadata, check failure cases,
missing tables, freshness."""

from __future__ import annotations

import json
import os
import time
from unittest.mock import patch

import pytest

from sluice.checks import Severity
from sluice.config import settings
from sluice.lake import connect
from sluice.runner import build_tables
from sluice.silver import (
    whoop_workouts_checks,
    workout_checks,
    workout_samples_checks,
    workout_sensors_checks,
    workout_splits_checks,
)
from sluice.silver.whoop_workouts_tables import (
    WHOOP_WORKOUTS_PARQUET,
    silver_whoop_workouts,
    whoop_workouts_path,
)
from sluice.silver.workout_samples_tables import (
    SAMPLES_PARQUET,
    samples_path,
    silver_workout_samples,
)
from sluice.silver.workout_sensors_tables import (
    SENSORS_PARQUET,
    sensors_path,
    silver_workout_sensors,
)
from sluice.silver.workout_splits_tables import (
    SPLITS_PARQUET,
    silver_workout_splits,
    splits_path,
)
from sluice.silver.workout_tables import WORKOUTS_PARQUET, silver_workouts, workouts_path

pytestmark = pytest.mark.unit


def _put(path, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(obj, fh)


@pytest.fixture
def roots(tmp_path, monkeypatch):
    b = tmp_path / "bronze"
    act = {
        "activityId": 11,
        "activityName": "Run",
        "activityType": {"typeKey": "running"},
        "startTimeLocal": "2026-06-11 07:00:00",
        "startTimeGMT": "2026-06-11 11:00:00",
        "duration": 1800.0,
        "distance": 5000.0,
        "calories": 400.0,
        "averageHR": 150,
        "maxHR": 175,
    }
    _put(str(b / "garmin/activities/dt=2026-06-11/activities_1700000000000_a.json"), [act])
    lap = {
        "lapIndex": 1,
        "duration": 300.0,
        "distance": 1000.0,
        "averageSpeed": 3.3,
        "averageHR": 150,
        "maxHR": 160,
    }
    _put(
        str(b / "garmin/activity_splits/dt=2026-06-11/activity_splits_1700000000000_a.json"),
        {"activityId": 11, "lapDTOs": [lap, {**lap, "lapIndex": 2}]},
    )
    _put(
        str(b / "garmin/activity_details/dt=2026-06-11/activity_details_1700000000000_a.json"),
        {
            "activityId": 11,
            "metricDescriptors": [
                {"metricsIndex": 0, "key": "directHeartRate"},
                {"metricsIndex": 1, "key": "directGroundContactTime"},
            ],
            "activityDetailMetrics": [{"metrics": [150, 248.0]}, {"metrics": [152, 251.0]}],
        },
    )
    strap = {"serialNumber": 3441959959, "sku": "006-B4130-00", "sourceType": "ANTPLUS"}
    _put(
        str(b / "garmin/activity_summary/dt=2026-06-11/activity_summary_1700000000000_a.json"),
        {"activityId": 11, "metadataDTO": {"sensors": [strap, strap]}},
    )
    wk = {
        "id": "w-1",
        "start": "2026-06-11T12:00:00.000Z",
        "end": "2026-06-11T13:00:00.000Z",
        "timezone_offset": "-04:00",
        "updated_at": "2026-06-11T14:00:00.000Z",
        "sport_name": "weightlifting",
        "sport_id": 45,
        "score_state": "SCORED",
        "score": {
            "strain": 8.0,
            "average_heart_rate": 110,
            "max_heart_rate": 150,
            "kilojoule": 900.0,
        },
    }
    _put(str(b / "whoop/workout/dt=2026-06-11/workout_1700000000000_a.json"), {"records": [wk]})
    monkeypatch.setattr(settings, "bronze_root", str(b))
    monkeypatch.setattr(settings, "silver_root", str(tmp_path / "silver"))


@pytest.fixture
def result(roots):
    res = build_tables(
        [
            silver_workouts,
            silver_workout_splits,
            silver_workout_samples,
            silver_workout_sensors,
            silver_whoop_workouts,
        ]
    )
    assert res.success
    return res


TABLES = {
    "workouts": (
        workout_checks,
        "workouts_id_unique_nonnull",
        "workouts_value_ranges",
        "workouts_coverage_vs_bronze",
        lambda: workouts_path(WORKOUTS_PARQUET),
        "silver_workouts_freshness",
        ("max_hr", 241),
    ),
    "splits": (
        workout_splits_checks,
        "splits_lap_unique_nonnull",
        "splits_value_ranges",
        "splits_coverage_vs_bronze",
        lambda: splits_path(SPLITS_PARQUET),
        "silver_workout_splits_freshness",
        ("lap_index", 0),
    ),
    "samples": (
        workout_samples_checks,
        "samples_unique_nonnull",
        "samples_value_ranges",
        "samples_coverage_vs_bronze",
        lambda: samples_path(SAMPLES_PARQUET),
        "silver_workout_samples_freshness",
        ("sample_index", 0),
    ),
    "sensors": (
        workout_sensors_checks,
        "sensors_unique_nonnull",
        None,  # no range check: a sensor row holds identifiers, not measurements
        "sensors_coverage_vs_bronze",
        lambda: sensors_path(SENSORS_PARQUET),
        "silver_workout_sensors_freshness",
        None,
    ),
    "whoop": (
        whoop_workouts_checks,
        "whoop_workout_unique_nonnull",
        "whoop_workout_value_ranges",
        "whoop_workout_coverage_vs_bronze",
        lambda: whoop_workouts_path(WHOOP_WORKOUTS_PARQUET),
        "silver_whoop_workouts_freshness",
        ("strain", 21.5),
    ),
}


def _rewrite(path: str, select: str) -> None:
    tmp = path + ".rewrite.parquet"
    con = connect()
    con.execute(f"CREATE TABLE t AS SELECT * FROM read_parquet('{path}')")
    con.execute(f"COPY ({select}) TO '{tmp}' (FORMAT parquet)")
    os.replace(tmp, path)


# @spec SILVER-WORKOUTS-GARMIN-006, SILVER-WORKOUTS-SPLITS-004, SILVER-WORKOUTS-WHOOP-006
# @spec SILVER-WORKOUTS-SAMPLES-008, SILVER-WORKOUTS-SENSORS-005
@pytest.mark.parametrize(
    "node",
    [
        "silver_workouts",
        "silver_workout_splits",
        "silver_workout_samples",
        "silver_workout_sensors",
        "silver_whoop_workouts",
    ],
)
def test_build_result(result, node) -> None:
    meta = result.results[node]
    assert set(meta) == {"rows", "bronze_files", "path"}
    assert meta["bronze_files"] == 1 and meta["rows"] >= 1


# @spec SILVER-WORKOUTS-CHECKS-001, SILVER-WORKOUTS-CHECKS-004, SILVER-WORKOUTS-CHECKS-007
# @spec SILVER-WORKOUTS-CHECKS-015, SILVER-WORKOUTS-CHECKS-018
@pytest.mark.parametrize("table", TABLES)
def test_unique_check_passes_then_fails_on_duplicate(result, table) -> None:
    mod, unique, *_ = TABLES[table]
    assert getattr(mod, unique)().passed
    _rewrite(TABLES[table][4](), "SELECT * FROM t UNION ALL (SELECT * FROM t LIMIT 1)")
    r = getattr(mod, unique)()
    assert not r.passed and r.severity == Severity.ERROR


# @spec SILVER-WORKOUTS-CHECKS-015, SILVER-WORKOUTS-CHECKS-018
@pytest.mark.parametrize(
    "table, col", [("samples", "activity_id"), ("samples", "sample_index"),
                   ("sensors", "activity_id"), ("sensors", "serial_number")],
)
def test_unique_check_fails_on_a_null_key(result, table, col) -> None:
    mod, unique, *_ = TABLES[table]
    _rewrite(TABLES[table][4](), f"SELECT * REPLACE (NULL AS {col}) FROM t LIMIT 1")
    r = getattr(mod, unique)()
    assert not r.passed and r.severity == Severity.ERROR


# The form bounds: (table, column, a value just outside, the bound itself).
FORM_BOUNDS = [
    ("workouts", "avg_cadence_spm", 300.5, 300),
    ("workouts", "max_cadence_spm", -1, 0),
    ("workouts", "avg_stride_length_cm", 500.5, 500),
    ("workouts", "avg_ground_contact_time_ms", 2000.5, 2000),
    ("workouts", "avg_ground_contact_balance_left_pct", 100.5, 100),
    ("workouts", "avg_vertical_oscillation_cm", 50.5, 50),
    ("workouts", "avg_vertical_ratio_pct", 100.5, 100),
    ("workouts", "avg_step_speed_loss_cmps", 500.5, 500),
    ("workouts", "avg_step_speed_loss_pct", 100.5, 100),
    ("splits", "avg_cadence_spm", 300.5, 300),
    ("splits", "max_cadence_spm", -1, 0),
    ("splits", "stride_length_cm", 500.5, 500),
    ("splits", "ground_contact_time_ms", 2000.5, 2000),
    ("splits", "ground_contact_balance_left_pct", 100.5, 100),
    ("splits", "vertical_oscillation_cm", 50.5, 50),
    ("splits", "vertical_ratio_pct", 100.5, 100),
    ("splits", "step_speed_loss_mps", 5.5, 5),
    ("splits", "step_speed_loss_pct", 100.5, 100),
    ("samples", "heart_rate", 241, 240),
    ("samples", "speed_mps", -0.1, 0),
    ("samples", "distance_m", -0.1, 0),
    ("samples", "elapsed_sec", -0.1, 0),
    ("samples", "duration_sec", -0.1, 0),
    ("samples", "moving_sec", -0.1, 0),
    ("samples", "cadence_spm", 300.5, 300),
    ("samples", "stride_length_cm", 500.5, 500),
    ("samples", "ground_contact_time_ms", 2000.5, 2000),
    ("samples", "ground_contact_balance_left_pct", -0.5, 0),
    ("samples", "vertical_oscillation_cm", 50.5, 50),
    ("samples", "vertical_ratio_pct", 100.5, 100),
    ("samples", "step_speed_loss_mps", 5.5, 5),
    ("samples", "step_speed_loss_pct", 100.5, 100),
]


# @spec SILVER-WORKOUTS-CHECKS-013, SILVER-WORKOUTS-CHECKS-014, SILVER-WORKOUTS-CHECKS-016
@pytest.mark.parametrize("table, col, outside, bound", FORM_BOUNDS)
def test_form_bounds_allow_the_bound_and_fail_beyond_it(result, table, col, outside, bound):
    mod, _, ranges, _, path, *_ = TABLES[table]
    _rewrite(path(), f"SELECT * REPLACE ({bound} AS {col}) FROM t")
    assert getattr(mod, ranges)().passed
    _rewrite(path(), f"SELECT * REPLACE ({outside} AS {col}) FROM t")
    r = getattr(mod, ranges)()
    assert not r.passed and r.severity == Severity.ERROR


# @spec SILVER-WORKOUTS-CHECKS-017, SILVER-WORKOUTS-CHECKS-019
@pytest.mark.parametrize("table, silver_key", [("samples", "silver_samples"),
                                               ("sensors", "silver_sensors")])
def test_coverage_reports_distinct_activities(result, table, silver_key) -> None:
    mod, _, _, coverage, *_ = TABLES[table]
    r = getattr(mod, coverage)()
    assert r.passed and r.severity == Severity.WARN
    assert r.metadata["distinct_activities"] == 1
    assert r.metadata[silver_key] == (2 if table == "samples" else 1)


# @spec SILVER-WORKOUTS-CHECKS-002, SILVER-WORKOUTS-CHECKS-005, SILVER-WORKOUTS-CHECKS-008
# @spec SILVER-WORKOUTS-CHECKS-016
@pytest.mark.parametrize("table", [t for t in TABLES if TABLES[t][2]])
def test_range_check_passes_then_fails_out_of_bounds(result, table) -> None:
    mod, _, ranges, _, path, _, (col, value) = TABLES[table]
    assert getattr(mod, ranges)().passed
    _rewrite(path(), f"SELECT * REPLACE ({value} AS {col}) FROM t")
    r = getattr(mod, ranges)()
    assert not r.passed and r.severity == Severity.ERROR


# @spec SILVER-WORKOUTS-CHECKS-002
@pytest.mark.parametrize(
    "col, value", [("duration_sec", 604800.0), ("distance_m", 1000000.0), ("calories", -1.0)]
)
def test_workouts_range_bounds(result, col, value) -> None:
    _rewrite(workouts_path(WORKOUTS_PARQUET), f"SELECT * REPLACE ({value} AS {col}) FROM t")
    assert not workout_checks.workouts_value_ranges().passed


# @spec SILVER-WORKOUTS-CHECKS-003, SILVER-WORKOUTS-CHECKS-006, SILVER-WORKOUTS-CHECKS-009
# @spec SILVER-WORKOUTS-CHECKS-017, SILVER-WORKOUTS-CHECKS-019
@pytest.mark.parametrize("table", TABLES)
def test_coverage_check_warns_when_silver_loses_rows(result, table) -> None:
    mod, _, _, coverage, path, *_ = TABLES[table]
    assert getattr(mod, coverage)().passed
    _rewrite(path(), "SELECT * FROM t WHERE false")
    r = getattr(mod, coverage)()
    assert not r.passed and r.severity == Severity.WARN


# @spec SILVER-WORKOUTS-CHECKS-011, SILVER-WORKOUTS-CHECKS-012
@pytest.mark.parametrize(
    "checks",
    [
        workout_checks.WORKOUT_CHECKS,
        workout_splits_checks.WORKOUT_SPLITS_CHECKS,
        workout_samples_checks.WORKOUT_SAMPLES_CHECKS,
        workout_sensors_checks.WORKOUT_SENSORS_CHECKS,
        whoop_workouts_checks.WHOOP_WORKOUTS_CHECKS,
    ],
)
def test_missing_table_fails_every_check_at_error_and_alerts(roots, checks) -> None:
    with patch("sluice.checks.alerting._logger.error") as err:
        for check in checks:
            r = check()
            assert not r.passed and r.severity == Severity.ERROR
    assert err.call_count == len(checks)


# @spec SILVER-WORKOUTS-CHECKS-010
@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("age_h, passed", [(0, True), (35.5, True), (36.5, False)])
def test_freshness_fails_past_36_hours(result, table, age_h, passed) -> None:
    mod, *_, path, freshness, _ = TABLES[table]
    old = time.time() - age_h * 3600
    os.utime(path(), (old, old))
    r = getattr(mod, freshness)()
    assert r.passed is passed and r.severity == Severity.ERROR


@pytest.mark.parametrize("table", [silver_workout_samples, silver_workout_sensors])
def test_refuses_write_under_bronze_root(roots, monkeypatch, table) -> None:
    monkeypatch.setattr(settings, "silver_root", os.path.join(settings.bronze_root, "nested"))
    assert not build_tables([table], raise_on_error=False).success


@pytest.mark.parametrize(
    "table, path, order",
    [
        (silver_workout_samples, lambda: samples_path(SAMPLES_PARQUET), "sample_index"),
        (silver_workout_sensors, lambda: sensors_path(SENSORS_PARQUET), "serial_number"),
    ],
)
def test_rebuild_is_idempotent(roots, table, path, order) -> None:
    q = f"SELECT * FROM read_parquet('{path()}') ORDER BY activity_id, {order}"
    assert build_tables([table]).success
    one = connect().execute(q).fetchall()
    assert build_tables([table]).success
    assert connect().execute(q).fetchall() == one and one
