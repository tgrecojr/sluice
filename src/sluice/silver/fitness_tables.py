"""Silver fitness-snapshot table (Garmin, multi-collection).

``silver_fitness`` reads three Garmin snapshot collections (max_metrics, training_status,
race_predictions) from the filesystem and writes one typed Parquet — one row per snapshot
day. The reads are filesystem reads of ``BRONZE_ROOT`` via DuckDB.

Whole-table rebuild — same conventions as the other silver tables.
"""

import os

from sluice.config import settings
from sluice.lake import connect, list_payload_files, write_parquet_atomic
from sluice.runner.registry import BuildResult, table
from sluice.silver.fitness import fitness_sql

FITNESS_SUBDIR = "fitness"
FITNESS_PARQUET = "silver_fitness.parquet"


def fitness_path(filename: str) -> str:
    """Absolute path to a fitness silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, FITNESS_SUBDIR, filename)


# @spec SILVER-DAILY-FITNESS-005
@table(
    name="silver_fitness",
    layer="silver",
    path=lambda: fitness_path(FITNESS_PARQUET),
)
def silver_fitness() -> BuildResult:
    """Typed Garmin fitness snapshots — one row per snapshot day (VO2max / status / race)."""
    con = connect()
    mm = list_payload_files(settings.bronze_root, "garmin", "max_metrics")
    ts = list_payload_files(settings.bronze_root, "garmin", "training_status")
    rp = list_payload_files(settings.bronze_root, "garmin", "race_predictions")
    sql = fitness_sql(mm, ts, rp)
    dest = fitness_path(FITNESS_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(mm) + len(ts) + len(rp), "path": dest}


FITNESS_TABLES = [silver_fitness]
