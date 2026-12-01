"""Silver daily-summary table (Garmin user_summary, single source).

``silver_daily`` reads the Garmin daily-summary bronze from the filesystem and writes one
typed, deduped Parquet — one row per local day.
The read is a filesystem read of ``BRONZE_ROOT`` via DuckDB.

Whole-table rebuild — same conventions as the other silver tables.
"""

import os

from sluice.config import settings
from sluice.lake import connect, list_payload_files, write_parquet_atomic
from sluice.runner.registry import BuildResult, table
from sluice.silver.daily import daily_sql

DAILY_SUBDIR = "daily"
DAILY_PARQUET = "silver_daily.parquet"


def daily_path(filename: str) -> str:
    """Absolute path to a daily-summary silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, DAILY_SUBDIR, filename)


# @spec SILVER-DAILY-SUMMARY-005
@table(
    name="silver_daily",
    layer="silver",
    path=lambda: daily_path(DAILY_PARQUET),
)
def silver_daily() -> BuildResult:
    """Typed, deduped Garmin daily summary — one row per local day (latest fetch)."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "garmin", "user_summary")
    sql = daily_sql(files)
    dest = daily_path(DAILY_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


DAILY_TABLES = [silver_daily]
