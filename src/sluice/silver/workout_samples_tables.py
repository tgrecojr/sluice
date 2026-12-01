"""Silver workout-samples table (Garmin activity details, single source).

``silver_workout_samples`` reads the Garmin activity-details bronze from the filesystem and
writes one typed Parquet — one row per sample.

Whole-table rebuild — same conventions as the other silver tables.
"""

import os

from sluice.config import settings
from sluice.lake import connect, list_payload_files, write_parquet_atomic
from sluice.runner.registry import BuildResult, table
from sluice.silver.workout_samples import samples_sql

SAMPLES_SUBDIR = "workout_samples"
SAMPLES_PARQUET = "silver_workout_samples.parquet"


def samples_path(filename: str) -> str:
    """Absolute path to a workout-samples silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, SAMPLES_SUBDIR, filename)


# @spec SILVER-WORKOUTS-SAMPLES-008
@table(
    name="silver_workout_samples",
    layer="silver",
    path=lambda: samples_path(SAMPLES_PARQUET),
)
def silver_workout_samples() -> BuildResult:
    """Typed Garmin samples — one row per (activity_id, sample_index)."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "garmin", "activity_details")
    sql = samples_sql(files)
    dest = samples_path(SAMPLES_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


WORKOUT_SAMPLES_TABLES = [silver_workout_samples]
