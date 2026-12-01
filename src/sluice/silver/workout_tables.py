"""Silver workouts table (Garmin activities, single source).

``silver_workouts`` reads the Garmin activities bronze and writes one typed, deduped
Parquet — one row per ``activityId``. The read is a filesystem read of
``BRONZE_ROOT`` via DuckDB. Whole-table rebuild.
"""

import os

from sluice.config import settings
from sluice.lake import connect, list_payload_files, write_parquet_atomic
from sluice.runner.registry import BuildResult, table
from sluice.silver.workouts import workouts_sql

WORKOUTS_SUBDIR = "workouts"
WORKOUTS_PARQUET = "silver_workouts.parquet"


def workouts_path(filename: str) -> str:
    """Absolute path to a workouts silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, WORKOUTS_SUBDIR, filename)


# @spec SILVER-WORKOUTS-GARMIN-006
@table(
    name="silver_workouts",
    layer="silver",
    path=lambda: workouts_path(WORKOUTS_PARQUET),
)
def silver_workouts() -> BuildResult:
    """Typed, deduped Garmin activities — one row per activity."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "garmin", "activities")
    sql = workouts_sql(files)
    dest = workouts_path(WORKOUTS_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


WORKOUT_TABLES = [silver_workouts]
