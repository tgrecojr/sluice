"""Pick, per Garmin activity, the one capture a per-activity-detail table reads.

``garmin/activity_details`` and ``garmin/activity_summary`` hold one payload per activity
per capture, each carrying a JSON array (the samples, the sensors). Positions in such an
array mean something only within one capture, so a table takes everything it holds for an
activity from a single capture: the latest that has the array.
"""

from __future__ import annotations

from sluice.lake import json_str, payloads_relation_sql

# Bronze filename carries the 13-digit fetch-millis; the latest capture wins.
_FETCHED_MS = r"TRY_CAST(regexp_extract(p.filename, '_([0-9]{13})_', 1) AS BIGINT)"


def latest_array_capture_sql(
    files: list[str], array_path: str, extra: dict[str, str] | None = None
) -> str:
    """One row per activity: ``activity_id_str``, ``items`` (``JSON[]``) and any ``extra``.

    ``array_path`` is the dotted path of the array inside the payload. A capture where it
    is missing or JSON null is ignored; every other capture is cast to an array before one
    is chosen, so a non-array in any capture fails the rebuild. A payload without an
    ``activityId`` is ignored. Captures that tie on fetch time are split by filename, so
    exactly one supplies the activity's items. ``extra`` maps a column name to a SQL
    expression over the payload ``p.j``.
    """
    array = f"p.j -> '$.{array_path}'"
    extras = "".join(f", {expr} AS {name}" for name, expr in (extra or {}).items())
    captures = (
        f"SELECT p.filename AS filename, {json_str('p.j', 'activityId')} AS activity_id_str, "
        f"{_FETCHED_MS} AS fetched_ms, CAST({array} AS JSON[]) AS items{extras} "
        f"FROM ({payloads_relation_sql(files)}) AS p "
        f"WHERE coalesce(json_type({array}), 'NULL') <> 'NULL' "
        f"AND {json_str('p.j', 'activityId')} IS NOT NULL"
    )
    return (
        "SELECT * EXCLUDE (_capture_rn, fetched_ms) FROM ("
        "  SELECT *, row_number() OVER ("
        "    PARTITION BY activity_id_str ORDER BY fetched_ms DESC NULLS LAST, filename DESC"
        f"  ) AS _capture_rn FROM ({captures})"
        ") WHERE _capture_rn = 1"
    )
