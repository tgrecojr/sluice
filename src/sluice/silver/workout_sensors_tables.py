"""Silver workout-sensors table (Garmin activity summary, single source).

``silver_workout_sensors`` reads the Garmin activity-summary bronze from the filesystem and
writes one typed Parquet — one row per paired sensor.

Whole-table rebuild — same conventions as the other silver tables.
"""

import os

from sluice.config import settings
from sluice.lake import connect, list_payload_files, write_parquet_atomic
from sluice.runner.registry import BuildResult, table
from sluice.silver.workout_sensors import sensors_sql

SENSORS_SUBDIR = "workout_sensors"
SENSORS_PARQUET = "silver_workout_sensors.parquet"


def sensors_path(filename: str) -> str:
    """Absolute path to a workout-sensors silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, SENSORS_SUBDIR, filename)


# @spec SILVER-WORKOUTS-SENSORS-005
@table(
    name="silver_workout_sensors",
    layer="silver",
    path=lambda: sensors_path(SENSORS_PARQUET),
)
def silver_workout_sensors() -> BuildResult:
    """Typed Garmin sensors — one row per (activity_id, serial_number)."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "garmin", "activity_summary")
    sql = sensors_sql(files)
    dest = sensors_path(SENSORS_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


WORKOUT_SENSORS_TABLES = [silver_workout_sensors]
