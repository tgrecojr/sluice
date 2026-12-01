"""Silver Whoop-workouts table (Whoop activities, single source).

``silver_whoop_workouts`` reads the Whoop workout bronze from the filesystem and writes one
typed, deduped Parquet — one row per Whoop workout.
The read is a filesystem read of ``BRONZE_ROOT`` via DuckDB.

Kept separate from ``silver_workouts`` (Garmin) on purpose — two devices, neither
authoritative, never blended (the sleep philosophy). Whole-table rebuild.
"""

import os

from sluice.config import settings
from sluice.lake import connect, list_payload_files, write_parquet_atomic
from sluice.runner.registry import BuildResult, table
from sluice.silver.whoop_workouts import whoop_workouts_sql

WHOOP_WORKOUTS_SUBDIR = "whoop_workouts"
WHOOP_WORKOUTS_PARQUET = "silver_whoop_workouts.parquet"


def whoop_workouts_path(filename: str) -> str:
    """Absolute path to a Whoop-workouts silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, WHOOP_WORKOUTS_SUBDIR, filename)


# @spec SILVER-WORKOUTS-WHOOP-006
@table(
    name="silver_whoop_workouts",
    layer="silver",
    path=lambda: whoop_workouts_path(WHOOP_WORKOUTS_PARQUET),
)
def silver_whoop_workouts() -> BuildResult:
    """Typed, deduped Whoop workouts — one row per workout (latest rescore)."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "whoop", "workout")
    sql = whoop_workouts_sql(files)
    dest = whoop_workouts_path(WHOOP_WORKOUTS_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


WHOOP_WORKOUTS_TABLES = [silver_whoop_workouts]
