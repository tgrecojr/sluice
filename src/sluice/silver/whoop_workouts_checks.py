"""Silver checks for Whoop workouts — same severity convention as the other checks.

Structural/dedup correctness = ERROR; coverage/expectation drift = WARN. Read-only over the
written Parquet.
"""

from __future__ import annotations

import os

from sluice.checks import CheckResult, Severity, check
from sluice.checks.table_freshness import table_freshness_check
from sluice.config import settings
from sluice.lake import connect, list_payload_files
from sluice.silver.whoop_workouts import bronze_workout_count_sql
from sluice.silver.whoop_workouts_tables import (
    WHOOP_WORKOUTS_PARQUET,
    silver_whoop_workouts,
    whoop_workouts_path,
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


# @spec SILVER-WORKOUTS-CHECKS-007
@check(table=silver_whoop_workouts, name="whoop_workout_unique_nonnull")
def whoop_workout_unique_nonnull() -> CheckResult:
    """One row per ``workout_id``; ``workout_id`` and ``workout_date`` non-null."""
    path = whoop_workouts_path(WHOOP_WORKOUTS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    total = _scalar(f"SELECT count(*) FROM {_src(path)}")
    distinct = _scalar(f"SELECT count(DISTINCT workout_id) FROM {_src(path)}")
    nulls = _scalar(
        f"SELECT count(*) FROM {_src(path)} WHERE workout_id IS NULL OR workout_date IS NULL"
    )
    return CheckResult(
        passed=(total == distinct and nulls == 0),
        severity=Severity.ERROR,
        metadata={"rows": total, "distinct_workouts": distinct, "null_keys": nulls},
    )


# @spec SILVER-WORKOUTS-CHECKS-008
@check(table=silver_whoop_workouts, name="whoop_workout_value_ranges")
def whoop_workout_value_ranges() -> CheckResult:
    """Non-null metrics within plausible bounds (strain 0–21, HR 20–240, distance ≥ 0)."""
    path = whoop_workouts_path(WHOOP_WORKOUTS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    clauses = [
        "(strain IS NOT NULL AND (strain < 0 OR strain > 21))",
        "(avg_heart_rate IS NOT NULL AND (avg_heart_rate < 20 OR avg_heart_rate > 240))",
        "(max_heart_rate IS NOT NULL AND (max_heart_rate < 20 OR max_heart_rate > 240))",
        "(kilojoules IS NOT NULL AND kilojoules < 0)",
        "(distance_m IS NOT NULL AND distance_m < 0)",
    ]
    bad = _scalar(f"SELECT count(*) FROM {_src(path)} WHERE {' OR '.join(clauses)}")
    return CheckResult(
        passed=(bad == 0),
        severity=Severity.ERROR,
        metadata={"out_of_range_rows": bad},
    )


# @spec SILVER-WORKOUTS-CHECKS-009
@check(table=silver_whoop_workouts, name="whoop_workout_coverage_vs_bronze")
def whoop_workout_coverage_vs_bronze() -> CheckResult:
    """silver workouts ≥ bronze distinct workouts — no silent drop."""
    path = whoop_workouts_path(WHOOP_WORKOUTS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    silver_rows = _scalar(f"SELECT count(*) FROM {_src(path)}")
    files = list_payload_files(settings.bronze_root, "whoop", "workout")
    bronze_workouts = _scalar(bronze_workout_count_sql(files))
    return CheckResult(
        passed=(silver_rows >= bronze_workouts),
        severity=Severity.WARN,
        metadata={
            "silver_workouts": silver_rows,
            "bronze_distinct_workouts": bronze_workouts,
            "distinct_sports": _scalar(f"SELECT count(DISTINCT sport_name) FROM {_src(path)}"),
        },
    )


# @spec SILVER-WORKOUTS-CHECKS-010
silver_whoop_workouts_freshness = table_freshness_check(
    silver_whoop_workouts, lambda: whoop_workouts_path(WHOOP_WORKOUTS_PARQUET)
)


# @spec SILVER-WORKOUTS-CHECKS-011, SILVER-WORKOUTS-CHECKS-012
WHOOP_WORKOUTS_CHECKS = [
    whoop_workout_unique_nonnull,
    whoop_workout_value_ranges,
    whoop_workout_coverage_vs_bronze,
    silver_whoop_workouts_freshness,
]
