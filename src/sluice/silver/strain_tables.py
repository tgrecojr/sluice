"""Silver strain table (Whoop cycle, single source).

``silver_strain`` reads the Whoop cycle bronze from the filesystem and writes one typed,
deduped Parquet — one row per cycle (per ``cycle_id``).
The read is a filesystem read of ``BRONZE_ROOT`` via DuckDB.

Whole-table rebuild — same conventions as the other silver tables.
"""

import os

from sluice.config import settings
from sluice.lake import connect, list_payload_files, write_parquet_atomic
from sluice.runner.registry import BuildResult, table
from sluice.silver.strain import strain_sql

STRAIN_SUBDIR = "strain"
STRAIN_PARQUET = "silver_strain.parquet"


def strain_path(filename: str) -> str:
    """Absolute path to a strain silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, STRAIN_SUBDIR, filename)


# @spec SILVER-CYCLES-STRAIN-006
@table(
    name="silver_strain",
    layer="silver",
    path=lambda: strain_path(STRAIN_PARQUET),
)
def silver_strain() -> BuildResult:
    """Typed, deduped Whoop strain — one row per cycle (deduped on the latest rescore)."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "whoop", "cycle")
    sql = strain_sql(files)
    dest = strain_path(STRAIN_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


STRAIN_TABLES = [silver_strain]
