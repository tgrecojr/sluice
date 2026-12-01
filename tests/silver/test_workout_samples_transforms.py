"""Transform-level tests for silver workout samples over a synthetic Garmin details tree."""

from __future__ import annotations

import json
import os

import duckdb
import pytest

from sluice.lake import connect, list_payload_files
from sluice.silver.workout_samples import bronze_sample_count_sql, samples_sql

pytestmark = pytest.mark.unit

COLUMNS = [
    "activity_id",
    "sample_index",
    "sample_ts_gmt",
    "elapsed_sec",
    "duration_sec",
    "moving_sec",
    "distance_m",
    "speed_mps",
    "heart_rate",
    "cadence_spm",
    "stride_length_cm",
    "ground_contact_time_ms",
    "ground_contact_balance_left_pct",
    "vertical_oscillation_cm",
    "vertical_ratio_pct",
    "step_speed_loss_mps",
    "step_speed_loss_pct",
    "power_w",
    "bike_cadence_rpm",
    "elevation_m",
    "respiration_rate",
    "performance_condition",
]

# Descriptor key -> (column, a value to write, the value expected back).
KEYS = {
    "directTimestamp": ("sample_ts_gmt", 1_700_000_000000, "2023-11-14T22:13:20"),
    "sumElapsedDuration": ("elapsed_sec", 12.0, 12.0),
    "sumDuration": ("duration_sec", 11.0, 11.0),
    "sumMovingDuration": ("moving_sec", 10.0, 10.0),
    "sumDistance": ("distance_m", 40.5, 40.5),
    "directSpeed": ("speed_mps", 3.4, 3.4),
    "directHeartRate": ("heart_rate", 151.0, 151),
    "directDoubleCadence": ("cadence_spm", 182.0, 182.0),
    "directStrideLength": ("stride_length_cm", 91.5, 91.5),
    "directGroundContactTime": ("ground_contact_time_ms", 248.0, 248.0),
    "directGroundContactBalanceLeft": ("ground_contact_balance_left_pct", 48.1, 48.1),
    "directVerticalOscillation": ("vertical_oscillation_cm", 7.6, 7.6),
    "directVerticalRatio": ("vertical_ratio_pct", 8.2, 8.2),
    "directStepSpeedLoss": ("step_speed_loss_mps", 0.31, 0.31),
    "directStepSpeedLossPercent": ("step_speed_loss_pct", 10.7, 10.7),
    "directPower": ("power_w", 210.0, 210.0),
    "directBikeCadence": ("bike_cadence_rpm", 88.0, 88.0),
    "directElevation": ("elevation_m", -3.5, -3.5),
    "directRespirationRate": ("respiration_rate", 32.3, 32.3),
    "directPerformanceCondition": ("performance_condition", -4.0, -4.0),
}


def _descriptors(keys: list[str]) -> list[dict]:
    return [{"metricsIndex": i, "key": k, "unit": {"key": "x"}} for i, k in enumerate(keys)]


def _details(activity_id, keys: list[str], samples: list[list]) -> dict:
    return {
        "activityId": activity_id,
        "metricDescriptors": _descriptors(keys),
        "activityDetailMetrics": [{"metrics": m} for m in samples],
        "detailsAvailable": True,
    }


def _write(root: str, fetched_ms: int, payload, short: str = "aa") -> None:
    pdir = os.path.join(root, "garmin", "activity_details", "dt=2024-01-01")
    os.makedirs(pdir, exist_ok=True)
    with open(os.path.join(pdir, f"activity_details_{fetched_ms}_{short}.json"), "w") as fh:
        json.dump(payload, fh)
    with open(os.path.join(pdir, f"activity_details_{fetched_ms}_{short}.meta.json"), "w") as fh:
        fh.write('{"sha256": "x"}')


def _query(root: str) -> tuple[list[str], list[dict]]:
    files = list_payload_files(root, "garmin", "activity_details")
    cur = connect().execute(
        f"SELECT * FROM ({samples_sql(files)}) ORDER BY activity_id, sample_index"
    )
    cols = [d[0] for d in cur.description]
    return cols, [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def _rows(root: str) -> list[dict]:
    return _query(root)[1]


def _count(root: str) -> int:
    files = list_payload_files(root, "garmin", "activity_details")
    return int(connect().execute(bronze_sample_count_sql(files)).fetchone()[0])


HR = ["directHeartRate"]


# @spec SILVER-WORKOUTS-SAMPLES-001, SILVER-WORKOUTS-SAMPLES-003, SILVER-WORKOUTS-SAMPLES-005
def test_every_column_is_typed_from_its_descriptor_key_in_schema_order(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    keys = list(reversed(KEYS))  # a payload's own order, not the schema's
    _write(root, 1_700_000_000000, _details(555, keys, [[KEYS[k][1] for k in keys]]))
    cols, (row,) = _query(root)
    assert cols == COLUMNS
    assert row["activity_id"] == 555 and row["sample_index"] == 1
    for _key, (col, _value, expected) in KEYS.items():
        got = row[col].isoformat() if col == "sample_ts_gmt" else row[col]
        assert got == expected, col
    assert isinstance(row["heart_rate"], int)


# @spec SILVER-WORKOUTS-SAMPLES-002
def test_sample_index_is_the_position_in_the_array_from_one(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _details(7, HR, [[100], [110], [120]]))
    assert [(r["sample_index"], r["heart_rate"]) for r in _rows(root)] == [
        (1, 100),
        (2, 110),
        (3, 120),
    ]


# @spec SILVER-WORKOUTS-SAMPLES-003
def test_value_is_found_by_metrics_index_not_descriptor_position(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    payload = _details(7, [], [[3.3, 150]])
    payload["metricDescriptors"] = [
        {"metricsIndex": 1, "key": "directHeartRate"},
        {"metricsIndex": 0, "key": "directSpeed"},
    ]
    _write(root, 1_700_000_000000, payload, short="a")
    # Another activity with the same keys at other indexes.
    _write(root, 1_700_000_000000, _details(8, ["directHeartRate", "directSpeed"], [[140, 2.5]]))
    a, b = _rows(root)
    assert (a["heart_rate"], a["speed_mps"]) == (150, 3.3)
    assert (b["heart_rate"], b["speed_mps"]) == (140, 2.5)


# @spec SILVER-WORKOUTS-SAMPLES-003
def test_a_repeated_descriptor_key_uses_one_of_them(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _details(7, ["directHeartRate", "directHeartRate"], [[1, 2]]))
    (row,) = _rows(root)
    assert row["heart_rate"] in (1, 2)


# @spec SILVER-WORKOUTS-SAMPLES-004
def test_a_value_that_cannot_be_found_is_null_and_the_row_is_kept(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    payload = _details(
        7,
        ["directHeartRate", "directSpeed", "sumDistance"],
        [[150, 3.3, 10.0], [151], [152, "fast", None]],
    )
    payload["metricDescriptors"][2]["metricsIndex"] = "x"  # not a number
    payload["activityDetailMetrics"].append({"metrics": {"0": 153}})  # not an array
    payload["activityDetailMetrics"].append({})  # no metrics at all
    _write(root, 1_700_000_000000, payload)
    rows = _rows(root)
    assert [r["sample_index"] for r in rows] == [1, 2, 3, 4, 5]
    assert [r["heart_rate"] for r in rows] == [150, 151, 152, None, None]
    assert [r["speed_mps"] for r in rows] == [3.3, None, None, None, None]
    assert all(r["distance_m"] is None for r in rows)  # unusable metricsIndex
    assert all(r["cadence_spm"] is None for r in rows)  # no such descriptor


# @spec SILVER-WORKOUTS-SAMPLES-004
@pytest.mark.parametrize("missing", ["absent", "null"])
def test_without_descriptors_every_value_is_null_and_rows_are_kept(tmp_path, missing) -> None:
    root = str(tmp_path / "bronze")
    payload = _details(7, HR, [[150], [151]])
    if missing == "absent":
        del payload["metricDescriptors"]
    else:
        payload["metricDescriptors"] = None
    _write(root, 1_700_000_000000, payload)
    rows = _rows(root)
    assert [(r["activity_id"], r["sample_index"]) for r in rows] == [(7, 1), (7, 2)]
    assert all(r[c] is None for r in rows for c in COLUMNS[2:])


# @spec SILVER-WORKOUTS-SAMPLES-001, SILVER-WORKOUTS-CHECKS-017
def test_every_sample_comes_from_the_latest_capture(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _details(7, HR, [[100], [101], [102]]), short="old")
    _write(root, 1_700_000_900000, _details(7, HR, [[200], [201]]), short="new")
    assert [r["heart_rate"] for r in _rows(root)] == [200, 201]  # old sample 3 is gone
    assert _count(root) == 2  # coverage counts the same captures the table uses


# @spec SILVER-WORKOUTS-SAMPLES-001, SILVER-WORKOUTS-CHECKS-017
def test_capture_without_the_array_is_ignored_and_an_empty_one_clears(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _details(7, HR, [[100], [101]]), short="a7")
    _write(root, 1_700_000_900000, {"activityId": 7, "detailsAvailable": False}, short="b7")
    null_array = {"activityId": 7, "activityDetailMetrics": None, "metricDescriptors": None}
    _write(root, 1_700_000_950000, null_array, short="c7")
    _write(root, 1_700_000_000000, _details(8, HR, [[100]]), short="a8")
    _write(root, 1_700_000_900000, _details(8, HR, []), short="b8")  # empty: 8 has none now
    assert [(r["activity_id"], r["sample_index"]) for r in _rows(root)] == [(7, 1), (7, 2)]
    assert _count(root) == 2


# @spec SILVER-WORKOUTS-SAMPLES-001
def test_captures_tied_on_fetch_time_never_mix(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _details(7, HR, [[100], [101], [102]]), short="x")
    _write(root, 1_700_000_000000, _details(7, HR, [[200], [201]]), short="y")
    hrs = [r["heart_rate"] for r in _rows(root)]
    assert hrs in ([100, 101, 102], [200, 201])
    assert _count(root) == len(hrs)


# @spec SILVER-WORKOUTS-SAMPLES-001
def test_no_bronze_yields_no_rows_with_the_schema(tmp_path) -> None:
    cols, rows = _query(str(tmp_path / "bronze"))
    assert cols == COLUMNS and rows == []


# @spec SILVER-WORKOUTS-SAMPLES-006
@pytest.mark.parametrize("field", ["activityDetailMetrics", "metricDescriptors"])
@pytest.mark.parametrize("value", [{"metrics": [1]}, "oops", 5])
def test_a_non_array_fails_the_rebuild(tmp_path, field, value) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _details(7, HR, [[100]]), short="ok")
    bad = _details(9, HR, [[100]])
    bad[field] = value
    _write(root, 1_700_000_900000, bad, short="bad")
    with pytest.raises(duckdb.Error):
        _rows(root)


# @spec SILVER-WORKOUTS-SAMPLES-007
def test_missing_activity_id_dropped_non_numeric_kept_null(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _details(7, HR, [[100]]), short="a")
    no_id = _details(0, HR, [[101]])
    del no_id["activityId"]
    _write(root, 1_700_000_000000, no_id, short="b")
    _write(root, 1_700_000_000000, _details(None, HR, [[102]]), short="c")
    _write(root, 1_700_000_000000, _details("abc", HR, [[103]]), short="d")
    got = sorted(
        ((r["activity_id"], r["heart_rate"]) for r in _rows(root)),
        key=lambda x: (x[0] is None, x[1]),
    )
    assert got == [(7, 100), (None, 103)]
