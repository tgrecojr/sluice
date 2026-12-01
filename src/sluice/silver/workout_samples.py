"""Per-sample silver column mapping (Garmin activity details, single source).

The time series inside an activity: one typed row per **sample** (``activity_id`` +
``sample_index``), the detail a lap is too coarse for.

Source shape (profiled against live bronze: 845 activities, about 735,000 samples): each
``garmin/activity_details`` file is one activity,
``{activityId, metricDescriptors: [...], activityDetailMetrics: [...]}``. A sample is
``{"metrics": [v0, v1, …]}`` and a descriptor ``{metricsIndex, key, unit}`` names one
position in it. Which keys a payload has, and where, differs from payload to payload, so
every value is found by its descriptor key, never by a fixed position.

All of an activity's samples come from one capture (its latest with a sample array), so
two captures' series never interleave. Every activity is projected, not only runs: the
running-form columns are simply null where the watch recorded none.
"""

from __future__ import annotations

from sluice.silver.workout_captures import latest_array_capture_sql

# Column -> the descriptor key its value is found by, in schema order.
_KEYS = {
    "sample_ts_gmt": "directTimestamp",
    "elapsed_sec": "sumElapsedDuration",
    "duration_sec": "sumDuration",
    "moving_sec": "sumMovingDuration",
    "distance_m": "sumDistance",
    "speed_mps": "directSpeed",
    "heart_rate": "directHeartRate",
    # Both feet, as the activity and lap cadences are; directRunCadence is one foot.
    "cadence_spm": "directDoubleCadence",
    "stride_length_cm": "directStrideLength",
    "ground_contact_time_ms": "directGroundContactTime",
    "ground_contact_balance_left_pct": "directGroundContactBalanceLeft",
    "vertical_oscillation_cm": "directVerticalOscillation",
    "vertical_ratio_pct": "directVerticalRatio",
    "step_speed_loss_mps": "directStepSpeedLoss",
    "step_speed_loss_pct": "directStepSpeedLossPercent",
    "power_w": "directPower",
    "bike_cadence_rpm": "directBikeCadence",
    "elevation_m": "directElevation",
    "respiration_rate": "directRespirationRate",
    "performance_condition": "directPerformanceCondition",
}

_JSON_NUMBER_TYPES = "('BIGINT', 'UBIGINT', 'DOUBLE')"


def _captures(files: list[str]) -> str:
    """Each activity's chosen capture: its samples (``items``) and descriptors."""
    return latest_array_capture_sql(
        files,
        "activityDetailMetrics",
        # Missing or JSON null gives NULL; anything else that isn't an array fails the cast.
        extra={"descriptors": "CAST(p.j -> '$.metricDescriptors' AS JSON[])"},
    )


def _index_of(key: str) -> str:
    """The payload's ``metricsIndex`` for a descriptor key, NULL when it has no usable one."""
    descriptor = (
        f"list_filter(descriptors, lambda d: json_extract_string(d, '$.key') = '{key}')[1]"
    )
    index = f"TRY_CAST(json_extract_string({descriptor}, '$.metricsIndex') AS INTEGER)"
    return f"CASE WHEN {index} >= 0 THEN {index} END"


def _value(column: str) -> str:
    """The sample's number at a column's index, NULL when absent or not a JSON number."""
    element = f"metrics[_i_{column} + 1]"
    return (
        f"CASE WHEN json_type({element}) IN {_JSON_NUMBER_TYPES} "
        f"THEN TRY_CAST({element} AS DOUBLE) END"
    )


def _typed(column: str) -> str:
    if column == "sample_ts_gmt":  # milliseconds since the epoch, UTC
        return f"epoch_ms(TRY_CAST({_value(column)} AS BIGINT))"
    if column == "heart_rate":
        return f"TRY_CAST({_value(column)} AS INTEGER)"
    return _value(column)


# @spec SILVER-WORKOUTS-SAMPLES-001, SILVER-WORKOUTS-SAMPLES-002, SILVER-WORKOUTS-SAMPLES-003
# @spec SILVER-WORKOUTS-SAMPLES-004, SILVER-WORKOUTS-SAMPLES-005, SILVER-WORKOUTS-SAMPLES-006
# @spec SILVER-WORKOUTS-SAMPLES-007
def samples_sql(files: list[str]) -> str:
    """Typed Garmin samples — one row per ``(activity_id, sample_index)``."""
    indexes = ", ".join(f"{_index_of(key)} AS _i_{col}" for col, key in _KEYS.items())
    indexed = f"SELECT activity_id_str, items, {indexes} FROM ({_captures(files)})"
    # The index columns are resolved once per payload, then carried onto each sample.
    exploded = (
        "SELECT * EXCLUDE (items), unnest(items) AS sample, "
        f"generate_subscripts(items, 1) AS sample_index FROM ({indexed})"
    )
    # A sample whose metrics isn't an array has none: every value is NULL, the row stays.
    with_metrics = (
        f"SELECT *, TRY_CAST(sample -> '$.metrics' AS JSON[]) AS metrics FROM ({exploded})"
    )
    columns = ",\n            ".join(f"{_typed(col)} AS {col}" for col in _KEYS)
    return f"""
        SELECT
            TRY_CAST(activity_id_str AS BIGINT) AS activity_id,
            CAST(sample_index AS INTEGER) AS sample_index,
            {columns}
        FROM ({with_metrics})
    """


def bronze_sample_count_sql(files: list[str]) -> str:
    """The number of samples in the captures the table uses."""
    return f"SELECT coalesce(sum(len(items)), 0) AS n FROM ({_captures(files)})"
