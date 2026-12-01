"""Asset checks for the gold daily wellness mart.

Same convention as silver: structural correctness = ERROR; coverage = WARN. Read-only
over the written Parquet.
"""

from __future__ import annotations

import os

from sluice.checks import CheckResult, Severity, check
from sluice.checks.table_freshness import table_freshness_check
from sluice.gold.wellness_tables import WELLNESS_PARQUET, gold_daily_wellness, gold_path
from sluice.lake import connect


def _missing(path: str) -> CheckResult:
    return CheckResult(
        passed=False,
        severity=Severity.ERROR,
        metadata={"error": f"gold output missing: {path}"},
    )


def _scalar(sql: str) -> int:
    return int(connect().execute(sql).fetchone()[0])


def _src() -> str:
    path = gold_path(WELLNESS_PARQUET)
    return f"read_parquet('{path.replace(chr(39), chr(39) * 2)}')"


# @spec GOLD-WELLNESS-CHECKS-001
@check(table=gold_daily_wellness, name="wellness_day_unique_nonnull")
def wellness_day_unique_nonnull() -> CheckResult:
    """One row per ``day``, never null — the spine must be a clean daily grain."""
    path = gold_path(WELLNESS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    total = _scalar(f"SELECT count(*) FROM {_src()}")
    distinct = _scalar(f"SELECT count(DISTINCT day) FROM {_src()}")
    nulls = _scalar(f"SELECT count(*) FROM {_src()} WHERE day IS NULL")
    return CheckResult(
        passed=(total == distinct and nulls == 0),
        severity=Severity.ERROR,
        metadata={"rows": total, "distinct_days": distinct, "null_days": nulls},
    )


# @spec GOLD-WELLNESS-CHECKS-002
@check(table=gold_daily_wellness, name="wellness_value_ranges")
def wellness_value_ranges() -> CheckResult:
    """Aggregates within plausible bounds (catches a join/aggregation bug)."""
    path = gold_path(WELLNESS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    clauses = [
        "(recovery_score IS NOT NULL AND (recovery_score < 0 OR recovery_score > 100))",
        "(workout_count < 0)",
        "(workout_total_min IS NOT NULL AND workout_total_min < 0)",
        "(day_strain IS NOT NULL AND (day_strain < 0 OR day_strain > 21))",
        "(strain_kilocalories IS NOT NULL AND strain_kilocalories < 0)",
        "(steps IS NOT NULL AND (steps < 0 OR steps > 200000))",
        "(active_calories IS NOT NULL AND active_calories < 0)",
        "(avg_stress IS NOT NULL AND (avg_stress < 0 OR avg_stress > 100))",
        "(weight_lb IS NOT NULL AND (weight_lb < 44 OR weight_lb > 660))",
        "(body_fat_pct IS NOT NULL AND (body_fat_pct < 0 OR body_fat_pct > 70))",
    ]
    bad = _scalar(f"SELECT count(*) FROM {_src()} WHERE {' OR '.join(clauses)}")
    return CheckResult(
        passed=(bad == 0),
        severity=Severity.ERROR,
        metadata={"out_of_range_rows": bad},
    )


# @spec GOLD-WELLNESS-CHECKS-003
@check(table=gold_daily_wellness, name="wellness_coverage")
def wellness_coverage() -> CheckResult:
    """Report per-source day coverage; warn if no day has any source (empty mart)."""
    path = gold_path(WELLNESS_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    total = _scalar(f"SELECT count(*) FROM {_src()}")
    any_src = _scalar(
        f"SELECT count(*) FROM {_src()} "
        "WHERE has_sleep OR has_recovery OR has_strain OR has_daily "
        "OR has_workout OR has_weight"
    )
    return CheckResult(
        passed=(any_src > 0),
        severity=Severity.WARN,
        metadata={
            "days": total,
            "days_with_any_source": any_src,
            "days_with_sleep": _scalar(f"SELECT count(*) FROM {_src()} WHERE has_sleep"),
            "days_with_recovery": _scalar(f"SELECT count(*) FROM {_src()} WHERE has_recovery"),
            "days_with_strain": _scalar(f"SELECT count(*) FROM {_src()} WHERE has_strain"),
            "days_with_daily": _scalar(f"SELECT count(*) FROM {_src()} WHERE has_daily"),
            "days_with_workout": _scalar(f"SELECT count(*) FROM {_src()} WHERE has_workout"),
            "days_with_weight": _scalar(f"SELECT count(*) FROM {_src()} WHERE has_weight"),
        },
    )


# @spec GOLD-WELLNESS-CHECKS-004
gold_daily_wellness_freshness = table_freshness_check(
    gold_daily_wellness, lambda: gold_path(WELLNESS_PARQUET)
)


# @spec GOLD-WELLNESS-CHECKS-005, GOLD-WELLNESS-CHECKS-006
ALL_CHECKS = [
    wellness_day_unique_nonnull,
    wellness_value_ranges,
    wellness_coverage,
    gold_daily_wellness_freshness,
]
