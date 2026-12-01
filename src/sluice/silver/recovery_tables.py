"""Silver recovery table (Whoop recovery, single source).

``silver_recovery`` reads the Whoop recovery bronze and writes one typed, deduped
Parquet — one row per ``cycle_id``. The read is a filesystem read of
``BRONZE_ROOT`` via DuckDB. Whole-table rebuild.
"""

import os

from sluice.config import settings
from sluice.lake import connect, list_payload_files, write_parquet_atomic
from sluice.runner.registry import BuildResult, table
from sluice.silver.recovery import recovery_sql

RECOVERY_SUBDIR = "recovery"
RECOVERY_PARQUET = "silver_recovery.parquet"


def recovery_path(filename: str) -> str:
    """Absolute path to a recovery silver Parquet under ``SILVER_ROOT``."""
    return os.path.join(settings.silver_root, RECOVERY_SUBDIR, filename)


# @spec SILVER-CYCLES-RECOVERY-007
@table(
    name="silver_recovery",
    layer="silver",
    path=lambda: recovery_path(RECOVERY_PARQUET),
)
def silver_recovery() -> BuildResult:
    """Typed, deduped Whoop recovery — one row per cycle."""
    con = connect()
    files = list_payload_files(settings.bronze_root, "whoop", "recovery")
    sql = recovery_sql(files)
    dest = recovery_path(RECOVERY_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.bronze_root)
    return {"rows": rows, "bronze_files": len(files), "path": dest}


RECOVERY_TABLES = [silver_recovery]
