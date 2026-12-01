"""Silver checks for workout splits — same severity convention as the other checks.

Structural/dedup correctness = ERROR; coverage/expectation drift = WARN. Read-only over the
written Parquet.
"""

from __future__ import annotations

import os

from sluice.checks import CheckResult, Severity, check
from sluice.checks.table_freshness import table_freshness_check
from sluice.config import settings
from sluice.lake import connect, list_payload_files
from sluice.silver import workout_form as form
from sluice.silver.workout_splits import bronze_lap_count_sql
from sluice.silver.workout_splits_tables import (
    SPLITS_PARQUET,
    silver_workout_splits,
    splits_path,
)

_FORM_BOUNDS = {
    "avg_cadence_spm": form.CADENCE_SPM,
    "max_cadence_spm": form.CADENCE_SPM,
    "stride_length_cm": form.STRIDE_LENGTH_CM,
    "ground_contact_time_ms": form.GROUND_CONTACT_TIME_MS,
    "ground_contact_balance_left_pct": form.PERCENT,
    "vertical_oscillation_cm": form.VERTICAL_OSCILLATION_CM,
    "vertical_ratio_pct": form.PERCENT,
    "step_speed_loss_mps": form.STEP_SPEED_LOSS_MPS,
    "step_speed_loss_pct": form.PERCENT,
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


# @spec SILVER-WORKOUTS-CHECKS-004
@check(table=silver_workout_splits, name="splits_lap_unique_nonnull")
def splits_lap_unique_nonnull() -> CheckResult:
    """One row per (activity_id, lap_index); both keys non-null."""
    path = splits_path(SPLITS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    total = _scalar(f"SELECT count(*) FROM {_src(path)}")
    distinct = _scalar(f"SELECT count(DISTINCT (activity_id, lap_index)) FROM {_src(path)}")
    nulls = _scalar(
        f"SELECT count(*) FROM {_src(path)} WHERE activity_id IS NULL OR lap_index IS NULL"
    )
    return CheckResult(
        passed=(total == distinct and nulls == 0),
        severity=Severity.ERROR,
        metadata={"rows": total, "distinct_laps": distinct, "null_keys": nulls},
    )


# @spec SILVER-WORKOUTS-CHECKS-005, SILVER-WORKOUTS-CHECKS-014
@check(table=silver_workout_splits, name="splits_value_ranges")
def splits_value_ranges() -> CheckResult:
    """Non-null metrics within bounds (durations/distance ≥ 0, HR 0–240, lap ≥ 1, form)."""
    path = splits_path(SPLITS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    clauses = [
        "(duration_sec IS NOT NULL AND duration_sec < 0)",
        "(distance_m IS NOT NULL AND distance_m < 0)",
        "(avg_speed_mps IS NOT NULL AND avg_speed_mps < 0)",
        "(avg_hr IS NOT NULL AND (avg_hr < 0 OR avg_hr > 240))",
        "(max_hr IS NOT NULL AND (max_hr < 0 OR max_hr > 240))",
        "(lap_index IS NOT NULL AND lap_index < 1)",
        *form.outside_clauses(_FORM_BOUNDS),
    ]
    bad = _scalar(f"SELECT count(*) FROM {_src(path)} WHERE {' OR '.join(clauses)}")
    return CheckResult(
        passed=(bad == 0),
        severity=Severity.ERROR,
        metadata={"out_of_range_rows": bad},
    )


# @spec SILVER-WORKOUTS-CHECKS-006
@check(table=silver_workout_splits, name="splits_coverage_vs_bronze")
def splits_coverage_vs_bronze() -> CheckResult:
    """silver laps ≥ bronze distinct laps — no silent drop."""
    path = splits_path(SPLITS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    silver_rows = _scalar(f"SELECT count(*) FROM {_src(path)}")
    files = list_payload_files(settings.bronze_root, "garmin", "activity_splits")
    bronze_laps = _scalar(bronze_lap_count_sql(files))
    return CheckResult(
        passed=(silver_rows >= bronze_laps),
        severity=Severity.WARN,
        metadata={
            "silver_laps": silver_rows,
            "bronze_distinct_laps": bronze_laps,
            "distinct_activities": _scalar(f"SELECT count(DISTINCT activity_id) FROM {_src(path)}"),
        },
    )


# @spec SILVER-WORKOUTS-CHECKS-010
silver_workout_splits_freshness = table_freshness_check(
    silver_workout_splits, lambda: splits_path(SPLITS_PARQUET)
)


# @spec SILVER-WORKOUTS-CHECKS-011, SILVER-WORKOUTS-CHECKS-012
WORKOUT_SPLITS_CHECKS = [
    splits_lap_unique_nonnull,
    splits_value_ranges,
    splits_coverage_vs_bronze,
    silver_workout_splits_freshness,
]
