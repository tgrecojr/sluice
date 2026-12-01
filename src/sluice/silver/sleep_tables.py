"""Silver sleep tables: two source-level, one unified (the copyable pattern).

``silver_sleep_garmin`` and ``silver_sleep_whoop`` read their bronze sleep streams
from the filesystem and write a typed, deduped intermediate Parquet each. The
unified ``silver_sleep`` reads those two intermediates and FULL OUTER JOINs them on
the night:

    garmin/sleep (bronze) -> silver_sleep_garmin --\\
                                                    >-- silver_sleep
    whoop/sleep (bronze)  -> silver_sleep_whoop  --/

``silver_sleep`` declares the two source tables as upstream, so the runner builds it
after them and skips it when either fails. Bronze is read straight from ``BRONZE_ROOT``
(mounted read-only) via DuckDB; no capture code is imported.

Each table is a whole-table rebuild: it overwrites its Parquet from current bronze
every run (idempotent; last run wins). No partitioning — the data is small
(thousands of nights).
"""

import os

from sluice.config import settings
from sluice.lake import (
    connect,
    list_payload_files,
    payloads_relation_sql,
    write_parquet_atomic,
)
from sluice.runner.registry import BuildResult, table
from sluice.silver.sleep import garmin_sleep_sql, unified_sleep_sql, whoop_sleep_sql

# Layout under SILVER_ROOT (see docs/intent/silver/sleep/sleep-design.md). The unified
# table is the product; the two source intermediates are named with a leading underscore.
SLEEP_SUBDIR = "sleep"
GARMIN_PARQUET = "_garmin.parquet"
WHOOP_PARQUET = "_whoop.parquet"
UNIFIED_PARQUET = "silver_sleep.parquet"


def silver_path(filename: str) -> str:
    """Absolute path to a sleep silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, SLEEP_SUBDIR, filename)


def _read_parquet_sql(path: str) -> str:
    """A SELECT over a silver intermediate Parquet (single-quote escaped)."""
    return f"SELECT * FROM read_parquet('{path.replace(chr(39), chr(39) * 2)}')"


# @spec SILVER-SLEEP-GARMIN-005
@table(
    name="silver_sleep_garmin",
    layer="silver",
    path=lambda: silver_path(GARMIN_PARQUET),
)
def silver_sleep_garmin() -> BuildResult:
    """Typed, deduped Garmin sleep — one row per night (~4 years of history)."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "garmin", "sleep")
    sql = garmin_sleep_sql(payloads_relation_sql(files))
    dest = silver_path(GARMIN_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


# @spec SILVER-SLEEP-WHOOP-006
@table(
    name="silver_sleep_whoop",
    layer="silver",
    path=lambda: silver_path(WHOOP_PARQUET),
)
def silver_sleep_whoop() -> BuildResult:
    """Typed, deduped Whoop sleep — one row per sleep id, naps flagged (``is_nap``)."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "whoop", "sleep")
    sql = whoop_sleep_sql(payloads_relation_sql(files))
    dest = silver_path(WHOOP_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


# @spec SILVER-SLEEP-JOIN-003
@table(
    name="silver_sleep",
    layer="silver",
    upstream=["silver_sleep_garmin", "silver_sleep_whoop"],
    path=lambda: silver_path(UNIFIED_PARQUET),
)
def silver_sleep() -> BuildResult:
    """Unified nightly sleep — FULL OUTER JOIN of both sources, side by side."""
    con = connect()
    garmin_sql = _read_parquet_sql(silver_path(GARMIN_PARQUET))
    whoop_sql = _read_parquet_sql(silver_path(WHOOP_PARQUET))
    sql = unified_sleep_sql(garmin_sql, whoop_sql)
    dest = silver_path(UNIFIED_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "path": dest}


SLEEP_TABLES = [silver_sleep_garmin, silver_sleep_whoop, silver_sleep]
