"""Table build and check tests over the synthetic bronze tree.

Exercises the full path: build the three tables (Parquet written under a temp
SILVER_ROOT), then run each check against the output and assert pass/severity.
"""

from __future__ import annotations

import pytest

from sluice.checks import Severity
from sluice.config import settings
from sluice.lake import connect
from sluice.runner import build_tables
from sluice.silver import sleep_checks as checks_mod
from sluice.silver import sleep_tables as assets_mod
from sluice.silver.sleep_tables import (
    UNIFIED_PARQUET,
    silver_path,
    silver_sleep,
    silver_sleep_garmin,
    silver_sleep_whoop,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def built(bronze_root, tmp_path, monkeypatch):
    """Point settings at the synthetic bronze + a temp silver root, then rebuild."""
    silver_root = str(tmp_path / "silver")
    monkeypatch.setattr(settings, "bronze_root", bronze_root)
    monkeypatch.setattr(settings, "silver_root", silver_root)
    result = build_tables([silver_sleep_garmin, silver_sleep_whoop, silver_sleep])
    assert result.success
    return silver_root


def _rows(path: str) -> list[dict]:
    con = connect()
    cur = con.execute(f"SELECT * FROM read_parquet('{path}')")
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


# @spec SILVER-SLEEP-JOIN-001
def test_all_tables_build_and_write_parquet(built) -> None:
    rows = _rows(silver_path(UNIFIED_PARQUET))
    nights = {r["night_date"].isoformat() for r in rows}
    assert nights == {"2022-06-06", "2024-01-01", "2025-12-20", "2025-12-22"}


def test_rebuild_is_idempotent(bronze_root, tmp_path, monkeypatch) -> None:
    """Rebuilding yields byte-identical row content (pure projection)."""
    monkeypatch.setattr(settings, "bronze_root", bronze_root)
    monkeypatch.setattr(settings, "silver_root", str(tmp_path / "silver"))
    assert build_tables([silver_sleep_garmin, silver_sleep_whoop, silver_sleep]).success
    first = _rows(silver_path(UNIFIED_PARQUET))
    assert build_tables([silver_sleep_garmin, silver_sleep_whoop, silver_sleep]).success
    second = _rows(silver_path(UNIFIED_PARQUET))
    assert first == second


# @spec SILVER-SLEEP-CHECKS-001, SILVER-SLEEP-CHECKS-002, SILVER-SLEEP-CHECKS-003
def test_uniqueness_checks_pass(built) -> None:
    for check in (
        checks_mod.garmin_night_unique_nonnull,
        checks_mod.whoop_id_unique_night_nonnull,
        checks_mod.sleep_night_unique_nonnull,
    ):
        r = check()
        assert r.passed, check.__name__


# @spec SILVER-SLEEP-CHECKS-004
def test_range_check_passes(built) -> None:
    r = checks_mod.sleep_value_ranges()
    assert r.passed
    assert r.metadata["out_of_range_rows"] == 0


# @spec SILVER-SLEEP-CHECKS-005, SILVER-SLEEP-CHECKS-006
def test_join_sanity_and_coverage_split(built) -> None:
    sanity = checks_mod.sleep_join_sanity()
    assert sanity.passed  # no fully-null rows
    assert sanity.severity == Severity.WARN

    split = checks_mod.sleep_coverage_split()
    assert split.metadata["both"] == 1
    assert split.metadata["garmin_only"] == 2
    assert split.metadata["whoop_only"] == 1


# @spec SILVER-SLEEP-CHECKS-007
def test_garmin_coverage_matches_bronze(built) -> None:
    r = checks_mod.garmin_coverage_vs_bronze()
    assert r.passed
    # 3 distinct calendarDates in bronze (2024-01-01 twice, 2022-06-06, 2025-12-20).
    assert r.metadata["silver_nights"] == 3
    assert r.metadata["bronze_distinct_nights"] == 3


# @spec SILVER-SLEEP-CHECKS-004
def test_range_check_catches_unit_bug(built, monkeypatch) -> None:
    """Sanity that the range check actually fails on an out-of-range value."""
    # Rewrite the unified parquet with an impossible percentage, then re-check.
    path = silver_path(UNIFIED_PARQUET)
    con = connect()
    con.execute(
        f"COPY (SELECT * REPLACE (999.0 AS whoop_performance_pct) FROM read_parquet('{path}')) "
        f"TO '{path}' (FORMAT parquet)"
    )
    assert assets_mod  # keep import referenced
    r = checks_mod.sleep_value_ranges()
    assert not r.passed
    assert r.severity == Severity.ERROR
