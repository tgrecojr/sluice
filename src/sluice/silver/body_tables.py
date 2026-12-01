"""Silver body table (Garmin weigh-ins, single source).

``silver_body`` reads the Garmin weigh-in bronze from the filesystem and writes one typed,
deduped Parquet — one row per weigh-in (per ``sample_pk``).
The read is a filesystem read of ``BRONZE_ROOT`` via DuckDB.

Whole-table rebuild — same conventions as the other silver tables.
"""

import os

from sluice.config import settings
from sluice.lake import connect, list_payload_files, write_parquet_atomic
from sluice.runner.registry import BuildResult, table
from sluice.silver.body import body_sql

BODY_SUBDIR = "body"
BODY_PARQUET = "silver_body.parquet"


def body_path(filename: str) -> str:
    """Absolute path to a body silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, BODY_SUBDIR, filename)


# @spec SILVER-DAILY-BODY-006
@table(
    name="silver_body",
    layer="silver",
    path=lambda: body_path(BODY_PARQUET),
)
def silver_body() -> BuildResult:
    """Typed, deduped Garmin weigh-ins — one row per weigh-in (latest fetch)."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "garmin", "daily_weigh_ins")
    sql = body_sql(files)
    dest = body_path(BODY_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


BODY_TABLES = [silver_body]
