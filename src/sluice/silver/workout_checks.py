"""Silver checks for workouts — same severity convention as the other tables.

Structural/dedup correctness = ERROR; coverage = WARN. Read-only over the written
Parquet.
"""

from __future__ import annotations

import os

from sluice.checks import CheckResult, Severity, check
from sluice.checks.table_freshness import table_freshness_check
from sluice.config import settings
from sluice.lake import connect, list_payload_files
from sluice.silver import workout_form as form
from sluice.silver.workout_tables import (
    WORKOUTS_PARQUET,
    silver_workouts,
    workouts_path,
)
from sluice.silver.workouts import bronze_activity_count_sql

# Range-check columns (seconds; metres; bpm). avg_hr/max_hr of 0 means "no HR
# recorded" and is allowed; only physiologically impossible values fail.
_NONNEG_COLS = (
    "duration_sec",
    "moving_duration_sec",
    "elapsed_duration_sec",
    "distance_m",
    "calories",
)


_FORM_BOUNDS = {
    "avg_cadence_spm": form.CADENCE_SPM,
    "max_cadence_spm": form.CADENCE_SPM,
    "avg_stride_length_cm": form.STRIDE_LENGTH_CM,
    "avg_ground_contact_time_ms": form.GROUND_CONTACT_TIME_MS,
    "avg_ground_contact_balance_left_pct": form.PERCENT,
    "avg_vertical_oscillation_cm": form.VERTICAL_OSCILLATION_CM,
    "avg_vertical_ratio_pct": form.PERCENT,
    "avg_step_speed_loss_cmps": form.STEP_SPEED_LOSS_CMPS,
    "avg_step_speed_loss_pct": form.PERCENT,
}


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


# @spec SILVER-WORKOUTS-CHECKS-001
@check(table=silver_workouts, name="workouts_id_unique_nonnull")
def workouts_id_unique_nonnull() -> CheckResult:
    """One row per ``activity_id``; ``activity_id`` and ``activity_date`` non-null."""
    path = workouts_path(WORKOUTS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    total = _scalar(f"SELECT count(*) FROM {_src(path)}")
    distinct = _scalar(f"SELECT count(DISTINCT activity_id) FROM {_src(path)}")
    nulls = _scalar(
        f"SELECT count(*) FROM {_src(path)} WHERE activity_id IS NULL OR activity_date IS NULL"
    )
    return CheckResult(
        passed=(total == distinct and nulls == 0),
        severity=Severity.ERROR,
        metadata={"rows": total, "distinct_activities": distinct, "null_keys": nulls},
    )


# @spec SILVER-WORKOUTS-CHECKS-002, SILVER-WORKOUTS-CHECKS-013
@check(table=silver_workouts, name="workouts_value_ranges")
def workouts_value_ranges() -> CheckResult:
    """Durations/distance/calories ≥ 0 and bounded; HR within 0–240; form within its bounds."""
    path = workouts_path(WORKOUTS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    clauses = [f"({c} IS NOT NULL AND {c} < 0)" for c in _NONNEG_COLS]
    clauses.append("(duration_sec IS NOT NULL AND duration_sec >= 604800)")  # < 7 days
    clauses.append("(distance_m IS NOT NULL AND distance_m >= 1000000)")  # < 1000 km
    clauses += [f"({c} IS NOT NULL AND ({c} < 0 OR {c} > 240))" for c in ("avg_hr", "max_hr")]
    clauses += form.outside_clauses(_FORM_BOUNDS)
    bad = _scalar(f"SELECT count(*) FROM {_src(path)} WHERE {' OR '.join(clauses)}")
    return CheckResult(
        passed=(bad == 0),
        severity=Severity.ERROR,
        metadata={"out_of_range_rows": bad},
    )


# @spec SILVER-WORKOUTS-CHECKS-003
@check(table=silver_workouts, name="workouts_coverage_vs_bronze")
def workouts_coverage_vs_bronze() -> CheckResult:
    """silver activities ≥ bronze distinct ``activityId`` — no silent drop."""
    path = workouts_path(WORKOUTS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    silver_rows = _scalar(f"SELECT count(*) FROM {_src(path)}")
    files = list_payload_files(settings.bronze_root, "garmin", "activities")
    bronze_activities = _scalar(bronze_activity_count_sql(files))
    return CheckResult(
        passed=(silver_rows >= bronze_activities),
        severity=Severity.WARN,
        metadata={
            "silver_activities": silver_rows,
            "bronze_distinct_activities": bronze_activities,
        },
    )


# @spec SILVER-WORKOUTS-CHECKS-010
silver_workouts_freshness = table_freshness_check(
    silver_workouts, lambda: workouts_path(WORKOUTS_PARQUET)
)


# @spec SILVER-WORKOUTS-CHECKS-011, SILVER-WORKOUTS-CHECKS-012
WORKOUT_CHECKS = [
    workouts_id_unique_nonnull,
    workouts_value_ranges,
    workouts_coverage_vs_bronze,
    silver_workouts_freshness,
]
