"""Silver checks for body/weigh-ins — same severity convention as the other checks.

Structural/dedup correctness = ERROR; coverage/expectation drift = WARN. Read-only over the
written Parquet.
"""

from __future__ import annotations

import os

from sluice.checks import CheckResult, Severity, check
from sluice.checks.table_freshness import table_freshness_check
from sluice.config import settings
from sluice.lake import connect, list_payload_files
from sluice.silver.body import bronze_weighin_count_sql
from sluice.silver.body_tables import BODY_PARQUET, body_path, silver_body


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


# @spec SILVER-DAILY-CHECKS-004
@check(table=silver_body, name="body_sample_unique_nonnull")
def body_sample_unique_nonnull() -> CheckResult:
    """One row per ``sample_pk``; ``sample_pk`` and ``measured_date`` non-null."""
    path = body_path(BODY_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    total = _scalar(f"SELECT count(*) FROM {_src(path)}")
    distinct = _scalar(f"SELECT count(DISTINCT sample_pk) FROM {_src(path)}")
    nulls = _scalar(
        f"SELECT count(*) FROM {_src(path)} WHERE sample_pk IS NULL OR measured_date IS NULL"
    )
    return CheckResult(
        passed=(total == distinct and nulls == 0),
        severity=Severity.ERROR,
        metadata={"rows": total, "distinct_weighins": distinct, "null_keys": nulls},
    )


# @spec SILVER-DAILY-CHECKS-005
@check(table=silver_body, name="body_value_ranges")
def body_value_ranges() -> CheckResult:
    """Non-null metrics within plausible bounds (catches a unit bug — esp. grams vs kg)."""
    path = body_path(BODY_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    clauses = [
        "(weight_kg IS NOT NULL AND (weight_kg < 20 OR weight_kg > 300))",
        "(bmi IS NOT NULL AND (bmi < 10 OR bmi > 80))",
        "(body_fat_pct IS NOT NULL AND (body_fat_pct < 0 OR body_fat_pct > 70))",
        "(body_water_pct IS NOT NULL AND (body_water_pct < 0 OR body_water_pct > 100))",
        "(muscle_mass_kg IS NOT NULL AND (muscle_mass_kg < 0 OR muscle_mass_kg > 200))",
    ]
    bad = _scalar(f"SELECT count(*) FROM {_src(path)} WHERE {' OR '.join(clauses)}")
    return CheckResult(
        passed=(bad == 0),
        severity=Severity.ERROR,
        metadata={"out_of_range_rows": bad},
    )


# @spec SILVER-DAILY-CHECKS-006
@check(table=silver_body, name="body_coverage_vs_bronze")
def body_coverage_vs_bronze() -> CheckResult:
    """silver weigh-ins ≥ bronze distinct weigh-ins — no silent drop."""
    path = body_path(BODY_PARQUET)
    if not os.path.exists(path):
        return _missing(path)
    silver_rows = _scalar(f"SELECT count(*) FROM {_src(path)}")
    files = list_payload_files(settings.bronze_root, "garmin", "daily_weigh_ins")
    bronze_weighins = _scalar(bronze_weighin_count_sql(files))
    return CheckResult(
        passed=(silver_rows >= bronze_weighins),
        severity=Severity.WARN,
        metadata={
            "silver_weighins": silver_rows,
            "bronze_distinct_weighins": bronze_weighins,
            "distinct_days": _scalar(f"SELECT count(DISTINCT measured_date) FROM {_src(path)}"),
        },
    )


# @spec SILVER-DAILY-CHECKS-010
silver_body_freshness = table_freshness_check(silver_body, lambda: body_path(BODY_PARQUET))


# @spec SILVER-DAILY-CHECKS-011, SILVER-DAILY-CHECKS-012
BODY_CHECKS = [
    body_sample_unique_nonnull,
    body_value_ranges,
    body_coverage_vs_bronze,
    silver_body_freshness,
]
