"""Transform-level tests for silver workout splits over a synthetic Garmin tree."""

from __future__ import annotations

import json
import os

import duckdb
import pytest

from sluice.lake import connect, list_payload_files
from sluice.silver.workout_splits import bronze_lap_count_sql, splits_sql

pytestmark = pytest.mark.unit


def _lap(idx: int, *, distance=1000.0, avg_hr=150, dur=300.0) -> dict:
    return {
        "lapIndex": idx,
        "startTimeGMT": "2024-01-01T12:00:00.0",
        "duration": dur,
        "movingDuration": dur - 5,
        "distance": distance,
        "averageSpeed": 3.33,
        "maxSpeed": 4.0,
        "averageHR": avg_hr,
        "maxHR": avg_hr + 15,
        "calories": 50.0,
        "elevationGain": 5.0,
        "elevationLoss": 3.0,
    }


def _write(
    root: str, activity_id: int, fetched_ms: int, laps: list[dict], short: str = "aa"
) -> None:
    pdir = os.path.join(root, "garmin", "activity_splits", "dt=2024-01-01")
    os.makedirs(pdir, exist_ok=True)
    payload = {"activityId": activity_id, "lapDTOs": laps, "eventDTOs": []}
    with open(os.path.join(pdir, f"activity_splits_{fetched_ms}_{short}.json"), "w") as fh:
        json.dump(payload, fh)
    with open(os.path.join(pdir, f"activity_splits_{fetched_ms}_{short}.meta.json"), "w") as fh:
        fh.write('{"sha256": "x"}')


def _rows(root: str) -> dict[tuple, dict]:
    files = list_payload_files(root, "garmin", "activity_splits")
    con = connect()
    cur = con.execute(splits_sql(files))
    cols = [d[0] for d in cur.description]
    out = {}
    for r in cur.fetchall():
        d = dict(zip(cols, r, strict=True))
        out[(d["activity_id"], d["lap_index"])] = d
    return out


# @spec SILVER-WORKOUTS-SPLITS-001
def test_typing_one_row_per_lap(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 555, 1_700_000_000000, [_lap(1, distance=1000.0), _lap(2, distance=1200.0)])
    rows = _rows(root)
    assert set(rows) == {(555, 1), (555, 2)}
    a = rows[(555, 1)]
    assert a["distance_m"] == 1000.0 and a["avg_hr"] == 150 and a["max_hr"] == 165
    assert a["duration_sec"] == 300.0 and a["avg_speed_mps"] == 3.33
    assert a["lap_start_gmt"].isoformat() == "2024-01-01T12:00:00"
    assert rows[(555, 2)]["distance_m"] == 1200.0


# @spec SILVER-WORKOUTS-SPLITS-001
def test_dedup_keeps_latest_fetch(tmp_path) -> None:
    """The same activity re-pulled → dedup on (activity_id, lap_index)."""
    root = str(tmp_path / "bronze")
    _write(root, 555, 1_700_000_000000, [_lap(1, distance=1000.0)], short="early")
    _write(root, 555, 1_700_000_999000, [_lap(1, distance=1100.0)], short="late")
    rows = _rows(root)
    assert len(rows) == 1 and rows[(555, 1)]["distance_m"] == 1100.0


# @spec SILVER-WORKOUTS-SPLITS-001
def test_multiple_activities(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 555, 1_700_000_000000, [_lap(1)], short="a")
    _write(root, 777, 1_700_000_000000, [_lap(1), _lap(2)], short="b")
    rows = _rows(root)
    assert set(rows) == {(555, 1), (777, 1), (777, 2)}


# @spec SILVER-WORKOUTS-SPLITS-001
def test_bronze_count_and_empty(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    assert _rows(root) == {}
    _write(root, 555, 1_700_000_000000, [_lap(1), _lap(2), _lap(3)])
    files = list_payload_files(root, "garmin", "activity_splits")
    assert int(connect().execute(bronze_lap_count_sql(files)).fetchone()[0]) == 3


def _write_payload(root: str, fetched_ms: int, payload, short: str) -> None:
    pdir = os.path.join(root, "garmin", "activity_splits", "dt=2024-01-01")
    os.makedirs(pdir, exist_ok=True)
    with open(os.path.join(pdir, f"activity_splits_{fetched_ms}_{short}.json"), "w") as fh:
        json.dump(payload, fh)


def _lap_count(root: str) -> int:
    files = list_payload_files(root, "garmin", "activity_splits")
    return int(connect().execute(bronze_lap_count_sql(files)).fetchone()[0])


# @spec SILVER-WORKOUTS-SPLITS-001, SILVER-WORKOUTS-CHECKS-006
def test_relapped_activity_takes_every_lap_from_latest_capture(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 7, 1_700_000_000000, [_lap(1), _lap(2), _lap(3)], short="old")
    _write(root, 7, 1_700_000_900000, [_lap(1, distance=1600.0), _lap(2)], short="new")
    rows = _rows(root)
    assert sorted(rows) == [(7, 1), (7, 2)]  # the old capture's lap 3 is gone
    assert rows[(7, 1)]["distance_m"] == 1600.0
    assert _lap_count(root) == 2  # coverage counts the same captures the table uses


# @spec SILVER-WORKOUTS-SPLITS-001, SILVER-WORKOUTS-CHECKS-006
def test_capture_without_lapdtos_is_ignored_empty_lapdtos_clears(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 7, 1_700_000_000000, [_lap(1), _lap(2)], short="a7")
    _write_payload(root, 1_700_000_900000, {"activityId": 7}, short="b7")  # no lapDTOs
    _write_payload(root, 1_700_000_950000, {"activityId": 7, "lapDTOs": None}, short="c7")
    _write(root, 8, 1_700_000_000000, [_lap(1)], short="a8")
    _write(root, 8, 1_700_000_900000, [], short="b8")  # empty: activity 8 now has no laps
    assert sorted(_rows(root)) == [(7, 1), (7, 2)]
    assert _lap_count(root) == 2


# @spec SILVER-WORKOUTS-SPLITS-002
@pytest.mark.parametrize("laps", [{"lapIndex": 1}, "oops", 5])
def test_non_array_lapdtos_fails_the_rebuild(tmp_path, laps) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 7, 1_700_000_000000, [_lap(1)], short="ok")
    _write_payload(root, 1_700_000_900000, {"activityId": 9, "lapDTOs": laps}, short="bad")
    with pytest.raises(duckdb.Error):
        _rows(root)


# @spec SILVER-WORKOUTS-SPLITS-003
def test_missing_lap_index_dropped_non_numeric_kept_null(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    no_idx = {k: v for k, v in _lap(2).items() if k != "lapIndex"}
    _write(root, 7, 1_700_000_000000, [_lap(1), no_idx, {**_lap(3), "lapIndex": "x"}])
    files = list_payload_files(root, "garmin", "activity_splits")
    idx = sorted(
        (
            r[0]
            for r in connect().execute(f"SELECT lap_index FROM ({splits_sql(files)})").fetchall()
        ),
        key=lambda x: (x is None, x),
    )
    assert idx == [1, None]


FORM = {
    "averageRunCadence": ("avg_cadence_spm", 184.1),
    "maxRunCadence": ("max_cadence_spm", 189.0),
    "strideLength": ("stride_length_cm", 89.9),
    "groundContactTime": ("ground_contact_time_ms", 247.7),
    "groundContactBalanceLeft": ("ground_contact_balance_left_pct", 48.0),
    "verticalOscillation": ("vertical_oscillation_cm", 7.65),
    "verticalRatio": ("vertical_ratio_pct", 8.31),
    "stepSpeedLoss": ("step_speed_loss_mps", 0.321),
    "stepSpeedLossPercent": ("step_speed_loss_pct", 11.43),
}

COLUMNS = [
    "activity_id",
    "lap_index",
    "lap_start_gmt",
    "duration_sec",
    "moving_duration_sec",
    "distance_m",
    "avg_speed_mps",
    "max_speed_mps",
    "avg_hr",
    "max_hr",
    "calories",
    "elevation_gain_m",
    "elevation_loss_m",
    *(col for col, _ in FORM.values()),
]


# @spec SILVER-WORKOUTS-SPLITS-005
def test_running_form_null_when_absent_and_zero_kept(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    strap = {**_lap(1), **{field: value for field, (_, value) in FORM.items()}}
    watch_only = {**_lap(2), "averageRunCadence": 0.0}
    _write(root, 7, 1_700_000_000000, [strap, watch_only])
    rows = _rows(root)
    for col, value in FORM.values():
        assert rows[(7, 1)][col] == pytest.approx(value), col
    assert rows[(7, 2)]["avg_cadence_spm"] == 0.0  # a zero stays a zero
    assert all(rows[(7, 2)][col] is None for col, _ in list(FORM.values())[1:])


# @spec SILVER-WORKOUTS-SPLITS-006
def test_column_order(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 7, 1_700_000_000000, [_lap(1)])
    assert list(_rows(root)[(7, 1)]) == COLUMNS
