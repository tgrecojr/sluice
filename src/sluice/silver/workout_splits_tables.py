"""Silver workout-splits table (Garmin activity splits, single source).

``silver_workout_splits`` reads the Garmin activity-splits bronze from the filesystem and
writes one typed, deduped Parquet — one row per lap.
The read is a filesystem read of ``BRONZE_ROOT`` via DuckDB.

Whole-table rebuild — same conventions as the other silver tables.
"""

import os

from sluice.config import settings
from sluice.lake import connect, list_payload_files, write_parquet_atomic
from sluice.runner.registry import BuildResult, table
from sluice.silver.workout_splits import splits_sql

SPLITS_SUBDIR = "workout_splits"
SPLITS_PARQUET = "silver_workout_splits.parquet"


def splits_path(filename: str) -> str:
    """Absolute path to a workout-splits silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, SPLITS_SUBDIR, filename)


# @spec SILVER-WORKOUTS-SPLITS-004
@table(
    name="silver_workout_splits",
    layer="silver",
    path=lambda: splits_path(SPLITS_PARQUET),
)
def silver_workout_splits() -> BuildResult:
    """Typed, deduped Garmin laps — one row per (activity_id, lap_index)."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "garmin", "activity_splits")
    sql = splits_sql(files)
    dest = splits_path(SPLITS_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


WORKOUT_SPLITS_TABLES = [silver_workout_splits]
