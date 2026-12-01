"""Silver checks for workout sensors — same severity convention as the other checks.

Structural/dedup correctness = ERROR; coverage/expectation drift = WARN. Read-only over the
written Parquet. There is no range check: a sensor row holds identifiers, not measurements.
"""

from __future__ import annotations

import os

from sluice.checks import CheckResult, Severity, check
from sluice.checks.table_freshness import table_freshness_check
from sluice.config import settings
from sluice.lake import connect, list_payload_files
from sluice.silver.workout_sensors import bronze_sensor_count_sql
from sluice.silver.workout_sensors_tables import (
    SENSORS_PARQUET,
    sensors_path,
    silver_workout_sensors,
)


def _missing(path: str) -> CheckResult:
    return CheckResult(
        passed=False,
        severity=Severity.ERROR,
        metadata={"error": f"silver output missing: {path}"},
    )


def _scalar(sql: str) -> int:
    return int(connect().execute(sql).fetchone()[0])


def _src(path: str) -> str:
    return f"read_parquet('{path.replace(chr(39), chr(39) * 2)}')"


# @spec SILVER-WORKOUTS-CHECKS-018
@check(table=silver_workout_sensors, name="sensors_unique_nonnull")
def sensors_unique_nonnull() -> CheckResult:
    """One row per (activity_id, serial_number); both keys non-null."""
    path = sensors_path(SENSORS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    total = _scalar(f"SELECT count(*) FROM {_src(path)}")
    distinct = _scalar(f"SELECT count(DISTINCT (activity_id, serial_number)) FROM {_src(path)}")
    nulls = _scalar(
        f"SELECT count(*) FROM {_src(path)} WHERE activity_id IS NULL OR serial_number IS NULL"
    )
    return CheckResult(
        passed=(total == distinct and nulls == 0),
        severity=Severity.ERROR,
        metadata={"rows": total, "distinct_sensors": distinct, "null_keys": nulls},
    )


# @spec SILVER-WORKOUTS-CHECKS-019
@check(table=silver_workout_sensors, name="sensors_coverage_vs_bronze")
def sensors_coverage_vs_bronze() -> CheckResult:
    """silver sensors ≥ bronze distinct (activity, serial) pairs — no silent drop."""
    path = sensors_path(SENSORS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    silver_rows = _scalar(f"SELECT count(*) FROM {_src(path)}")
    files = list_payload_files(settings.bronze_root, "garmin", "activity_summary")
    bronze_sensors = _scalar(bronze_sensor_count_sql(files))
    return CheckResult(
        passed=(silver_rows >= bronze_sensors),
        severity=Severity.WARN,
        metadata={
            "silver_sensors": silver_rows,
            "bronze_distinct_sensors": bronze_sensors,
            "distinct_activities": _scalar(f"SELECT count(DISTINCT activity_id) FROM {_src(path)}"),
        },
    )


# @spec SILVER-WORKOUTS-CHECKS-010
silver_workout_sensors_freshness = table_freshness_check(
    silver_workout_sensors, lambda: sensors_path(SENSORS_PARQUET)
)


# @spec SILVER-WORKOUTS-CHECKS-011, SILVER-WORKOUTS-CHECKS-012
WORKOUT_SENSORS_CHECKS = [
    sensors_unique_nonnull,
    sensors_coverage_vs_bronze,
    silver_workout_sensors_freshness,
]
