"""Gold tables: the daily wellness mart.

``gold_daily_wellness`` reads the seven silver tables from the filesystem and writes one
Parquet — one row per local day. It declares those tables as upstream, so the runner
builds it after silver; the reads are filesystem reads of ``SILVER_ROOT`` via DuckDB.
Whole-table rebuild.
"""

import os

from sluice.config import settings
from sluice.gold.daily_wellness import daily_wellness_sql
from sluice.lake import connect, write_parquet_atomic
from sluice.runner.registry import BuildResult, table

WELLNESS_SUBDIR = "wellness"
WELLNESS_PARQUET = "daily_wellness.parquet"


def gold_path(filename: str) -> str:
    """Absolute path to a gold mart Parquet under ``GOLD_ROOT``."""
    return os.path.join(settings.gold_root, WELLNESS_SUBDIR, filename)


# @spec GOLD-WELLNESS-MART-010
@table(
    name="gold_daily_wellness",
    layer="gold",
    upstream=[
        "silver_sleep",
        "silver_recovery",
        "silver_workouts",
        "silver_strain",
        "silver_daily",
        "silver_body",
        "silver_whoop_workouts",
    ],
    path=lambda: gold_path(WELLNESS_PARQUET),
)
def gold_daily_wellness() -> BuildResult:
    """One row/day: sleep + recovery + strain + daily activity + workouts + weight."""
    con = connect()
    sql = daily_wellness_sql(settings.silver_root)
    dest = gold_path(WELLNESS_PARQUET)
    rows = write_parquet_atomic(con, sql, dest, protected_root=settings.silver_root)
    return {"rows": rows, "path": dest}


ALL_TABLES = [gold_daily_wellness]
