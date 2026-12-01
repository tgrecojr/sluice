"""Silver checks for workout samples — same severity convention as the other checks.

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
from sluice.silver.workout_samples import bronze_sample_count_sql
from sluice.silver.workout_samples_tables import (
    SAMPLES_PARQUET,
    samples_path,
    silver_workout_samples,
)

_NONNEG_COLS = ("speed_mps", "distance_m", "elapsed_sec", "duration_sec", "moving_sec")

_FORM_BOUNDS = {
    "cadence_spm": form.CADENCE_SPM,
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


# @spec SILVER-WORKOUTS-CHECKS-015
@check(table=silver_workout_samples, name="samples_unique_nonnull")
def samples_unique_nonnull() -> CheckResult:
    """One row per (activity_id, sample_index); both keys non-null."""
    path = samples_path(SAMPLES_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    total = _scalar(f"SELECT count(*) FROM {_src(path)}")
    distinct = _scalar(f"SELECT count(DISTINCT (activity_id, sample_index)) FROM {_src(path)}")
    nulls = _scalar(
        f"SELECT count(*) FROM {_src(path)} WHERE activity_id IS NULL OR sample_index IS NULL"
    )
    return CheckResult(
        passed=(total == distinct and nulls == 0),
        severity=Severity.ERROR,
        metadata={"rows": total, "distinct_samples": distinct, "null_keys": nulls},
    )


# @spec SILVER-WORKOUTS-CHECKS-016
@check(table=silver_workout_samples, name="samples_value_ranges")
def samples_value_ranges() -> CheckResult:
    """Index ≥ 1; HR 0–240; speed, distance and durations ≥ 0; form within its bounds."""
    path = samples_path(SAMPLES_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    clauses = [
        "(sample_index IS NOT NULL AND sample_index < 1)",
        "(heart_rate IS NOT NULL AND (heart_rate < 0 OR heart_rate > 240))",
        *(f"({c} IS NOT NULL AND {c} < 0)" for c in _NONNEG_COLS),
        *form.outside_clauses(_FORM_BOUNDS),
    ]
    bad = _scalar(f"SELECT count(*) FROM {_src(path)} WHERE {' OR '.join(clauses)}")
    return CheckResult(
        passed=(bad == 0),
        severity=Severity.ERROR,
        metadata={"out_of_range_rows": bad},
    )


# @spec SILVER-WORKOUTS-CHECKS-017
@check(table=silver_workout_samples, name="samples_coverage_vs_bronze")
def samples_coverage_vs_bronze() -> CheckResult:
    """silver samples ≥ the samples in the captures the table uses — no silent drop."""
    path = samples_path(SAMPLES_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    silver_rows = _scalar(f"SELECT count(*) FROM {_src(path)}")
    files = list_payload_files(settings.bronze_root, "garmin", "activity_details")
    bronze_samples = _scalar(bronze_sample_count_sql(files))
    return CheckResult(
        passed=(silver_rows >= bronze_samples),
        severity=Severity.WARN,
        metadata={
            "silver_samples": silver_rows,
            "bronze_samples": bronze_samples,
            "distinct_activities": _scalar(f"SELECT count(DISTINCT activity_id) FROM {_src(path)}"),
        },
    )


# @spec SILVER-WORKOUTS-CHECKS-010
silver_workout_samples_freshness = table_freshness_check(
    silver_workout_samples, lambda: samples_path(SAMPLES_PARQUET)
)


# @spec SILVER-WORKOUTS-CHECKS-011, SILVER-WORKOUTS-CHECKS-012
WORKOUT_SAMPLES_CHECKS = [
    samples_unique_nonnull,
    samples_value_ranges,
    samples_coverage_vs_bronze,
    silver_workout_samples_freshness,
]
