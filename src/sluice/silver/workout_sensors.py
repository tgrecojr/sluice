"""Per-sensor silver column mapping (Garmin activity summary, single source).

Which strap, power meter or other paired sensor an activity was recorded with: one typed
row per **device** (``activity_id`` + ``serial_number``), so a change of strap is visible
beside the running-form numbers it may shift. The watch is not a sensor; it is
``silver_workouts.device_id``.

Source shape (profiled against live bronze): each ``garmin/activity_summary`` file is one
activity with ``metadataDTO.sensors``, an array of
``{serialNumber, sku, fitProductNumber, manufacturer, sourceType, softwareVersion, …}``.
A strap paired over ANT+ appears once per role with the same ``serialNumber``, so entries
collapse to one row per serial. Bike sensors paired over Bluetooth carry no
``serialNumber`` and are dropped: nothing identifies the device.

All of an activity's sensors come from one capture (its latest with a sensors array).
"""

from __future__ import annotations

from sluice.lake import json_num, json_str
from sluice.silver.workout_captures import latest_array_capture_sql


def _entries(files: list[str]) -> str:
    """One row per sensor entry that has a serial, from each activity's chosen capture."""
    captures = latest_array_capture_sql(files, "metadataDTO.sensors")
    serial = json_str("sensor", "serialNumber")
    return (
        f"SELECT activity_id_str, {serial} AS serial_str, sensor "
        f"FROM (SELECT activity_id_str, unnest(items) AS sensor FROM ({captures})) "
        f"WHERE {serial} IS NOT NULL"
    )


# @spec SILVER-WORKOUTS-SENSORS-001, SILVER-WORKOUTS-SENSORS-002, SILVER-WORKOUTS-SENSORS-003
# @spec SILVER-WORKOUTS-SENSORS-004
def sensors_sql(files: list[str]) -> str:
    """Typed Garmin sensors — one row per ``(activity_id, serial_number)``."""
    # any_value takes the first non-null, so a role entry lacking a field doesn't blank it.
    return f"""
        SELECT
            TRY_CAST(activity_id_str AS BIGINT)                                AS activity_id,
            TRY_CAST(serial_str AS BIGINT)                                     AS serial_number,
            any_value({json_str('sensor', 'sku')})                             AS sku,
            any_value(TRY_CAST({json_str('sensor', 'fitProductNumber')} AS INTEGER))
                AS fit_product_number,
            any_value({json_str('sensor', 'manufacturer')})                    AS manufacturer,
            any_value({json_str('sensor', 'sourceType')})                      AS source_type,
            any_value({json_num('sensor', 'softwareVersion')})                 AS software_version
        FROM ({_entries(files)})
        GROUP BY activity_id_str, serial_str
    """


def bronze_sensor_count_sql(files: list[str]) -> str:
    """Distinct numeric (``activityId``, ``serialNumber``) pairs in the captures used."""
    activity_id = "TRY_CAST(activity_id_str AS BIGINT)"
    serial = "TRY_CAST(serial_str AS BIGINT)"
    return (
        f"SELECT count(DISTINCT ({activity_id}, {serial})) AS n FROM ({_entries(files)}) "
        f"WHERE {activity_id} IS NOT NULL AND {serial} IS NOT NULL"
    )
