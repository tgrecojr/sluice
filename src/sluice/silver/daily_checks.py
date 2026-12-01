"""Silver checks for the daily summary — same severity convention as the others.

Structural/dedup correctness = ERROR; coverage/expectation drift = WARN. Read-only over
the written Parquet. Bounds are generous envelopes sized to catch a field/unit bug, not to
police the data.
"""

from __future__ import annotations

import os

from sluice.checks import CheckResult, Severity, check
from sluice.checks.table_freshness import table_freshness_check
from sluice.config import settings
from sluice.lake import connect, list_payload_files
from sluice.silver.daily import bronze_day_count_sql
from sluice.silver.daily_tables import DAILY_PARQUET, daily_path, silver_daily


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


# @spec SILVER-DAILY-CHECKS-001
@check(table=silver_daily, name="daily_date_unique_nonnull")
def daily_date_unique_nonnull() -> CheckResult:
    """One row per ``activity_date``, never null — a clean daily grain."""
    path = daily_path(DAILY_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    total = _scalar(f"SELECT count(*) FROM {_src(path)}")
    distinct = _scalar(f"SELECT count(DISTINCT activity_date) FROM {_src(path)}")
    nulls = _scalar(f"SELECT count(*) FROM {_src(path)} WHERE activity_date IS NULL")
    return CheckResult(
        passed=(total == distinct and nulls == 0),
        severity=Severity.ERROR,
        metadata={"rows": total, "distinct_days": distinct, "null_dates": nulls},
    )


# @spec SILVER-DAILY-CHECKS-002
@check(table=silver_daily, name="daily_value_ranges")
def daily_value_ranges() -> CheckResult:
    """Non-null metrics within generous bounds (catches a field/unit bug)."""
    path = daily_path(DAILY_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    clauses = [
        "(total_steps IS NOT NULL AND (total_steps < 0 OR total_steps > 200000))",
        "(total_distance_m IS NOT NULL AND total_distance_m < 0)",
        "(active_kilocalories IS NOT NULL AND (active_kilocalories < 0 "
        "OR active_kilocalories > 30000))",
        "(resting_heart_rate IS NOT NULL AND (resting_heart_rate < 20 "
        "OR resting_heart_rate > 150))",
        "(max_heart_rate IS NOT NULL AND (max_heart_rate < 20 OR max_heart_rate > 240))",
        "(avg_stress_level IS NOT NULL AND (avg_stress_level < 0 OR avg_stress_level > 100))",
        "(avg_spo2 IS NOT NULL AND (avg_spo2 < 50 OR avg_spo2 > 100))",
        "(body_battery_high IS NOT NULL AND (body_battery_high < 0 OR body_battery_high > 100))",
    ]
    bad = _scalar(f"SELECT count(*) FROM {_src(path)} WHERE {' OR '.join(clauses)}")
    return CheckResult(
        passed=(bad == 0),
        severity=Severity.ERROR,
        metadata={"out_of_range_rows": bad},
    )


# @spec SILVER-DAILY-CHECKS-003
@check(table=silver_daily, name="daily_coverage_vs_bronze")
def daily_coverage_vs_bronze() -> CheckResult:
    """silver days ≥ bronze distinct days — no silent drop."""
    path = daily_path(DAILY_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    silver_rows = _scalar(f"SELECT count(*) FROM {_src(path)}")
    files = list_payload_files(settings.bronze_root, "garmin", "user_summary")
    bronze_days = _scalar(bronze_day_count_sql(files))
    return CheckResult(
        passed=(silver_rows >= bronze_days),
        severity=Severity.WARN,
        metadata={
            "silver_days": silver_rows,
            "bronze_distinct_days": bronze_days,
            "days_with_steps": _scalar(
                f"SELECT count(*) FROM {_src(path)} WHERE total_steps IS NOT NULL"
            ),
        },
    )


# @spec SILVER-DAILY-CHECKS-010
silver_daily_freshness = table_freshness_check(silver_daily, lambda: daily_path(DAILY_PARQUET))


# @spec SILVER-DAILY-CHECKS-011, SILVER-DAILY-CHECKS-012
DAILY_CHECKS = [
    daily_date_unique_nonnull,
    daily_value_ranges,
    daily_coverage_vs_bronze,
    silver_daily_freshness,
]
