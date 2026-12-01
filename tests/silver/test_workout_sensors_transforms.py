"""Transform-level tests for silver workout sensors over a synthetic Garmin summary tree."""

from __future__ import annotations

import json
import os

import duckdb
import pytest

from sluice.lake import connect, list_payload_files
from sluice.silver.workout_sensors import bronze_sensor_count_sql, sensors_sql

pytestmark = pytest.mark.unit

COLUMNS = [
    "activity_id",
    "serial_number",
    "sku",
    "fit_product_number",
    "manufacturer",
    "source_type",
    "software_version",
]


def _strap(serial=3441959959, role: str = "HEART_RATE", **over) -> dict:
    entry = {
        "manufacturer": "GARMIN",
        "serialNumber": serial,
        "sku": "006-B4130-00",
        "fitProductNumber": 4130,
        "sourceType": "ANTPLUS",
        "antplusDeviceType": role,
        "softwareVersion": 8.8,
        "batteryStatus": "OK",
    }
    entry.update(over)
    return entry


def _summary(activity_id, sensors) -> dict:
    return {
        "activityId": activity_id,
        "summaryDTO": {"distance": 5000.0},
        "metadataDTO": {"sensors": sensors, "deviceMetaDataDTO": {"deviceId": "1"}},
    }


def _write(root: str, fetched_ms: int, payload, short: str = "aa") -> None:
    pdir = os.path.join(root, "garmin", "activity_summary", "dt=2024-01-01")
    os.makedirs(pdir, exist_ok=True)
    with open(os.path.join(pdir, f"activity_summary_{fetched_ms}_{short}.json"), "w") as fh:
        json.dump(payload, fh)
    with open(os.path.join(pdir, f"activity_summary_{fetched_ms}_{short}.meta.json"), "w") as fh:
        fh.write('{"sha256": "x"}')


def _query(root: str) -> tuple[list[str], list[dict]]:
    files = list_payload_files(root, "garmin", "activity_summary")
    cur = connect().execute(
        f"SELECT * FROM ({sensors_sql(files)}) ORDER BY activity_id, serial_number"
    )
    cols = [d[0] for d in cur.description]
    return cols, [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def _rows(root: str) -> list[dict]:
    return _query(root)[1]


def _keys(root: str) -> list[tuple]:
    return sorted(
        ((r["activity_id"], r["serial_number"]) for r in _rows(root)),
        key=lambda k: tuple((v is None, v or 0) for v in k),
    )


def _count(root: str) -> int:
    files = list_payload_files(root, "garmin", "activity_summary")
    return int(connect().execute(bronze_sensor_count_sql(files)).fetchone()[0])


# @spec SILVER-WORKOUTS-SENSORS-001
def test_one_typed_row_per_sensor_in_schema_order(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    power = {
        "manufacturer": "SRAM",
        "serialNumber": 2925920466,
        "sourceType": "ANTPLUS",
        "antplusDeviceType": "BIKE_POWER",
        "softwareVersion": 1.4,
    }
    _write(root, 1_700_000_000000, _summary(555, [_strap(), power]))
    cols, rows = _query(root)
    assert cols == COLUMNS
    assert rows == [
        {
            "activity_id": 555,
            "serial_number": 2925920466,
            "sku": None,
            "fit_product_number": None,
            "manufacturer": "SRAM",
            "source_type": "ANTPLUS",
            "software_version": 1.4,
        },
        {
            "activity_id": 555,
            "serial_number": 3441959959,
            "sku": "006-B4130-00",
            "fit_product_number": 4130,
            "manufacturer": "GARMIN",
            "source_type": "ANTPLUS",
            "software_version": 8.8,
        },
    ]


# @spec SILVER-WORKOUTS-SENSORS-002
def test_role_entries_of_one_device_collapse_to_one_row(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    bare = {"serialNumber": 3441959959, "sourceType": "ANTPLUS", "antplusDeviceType": "RUN"}
    roles = [bare, _strap(role="HEART_RATE"), _strap(role="STRIDE_SPEED_DISTANCE")]
    _write(root, 1_700_000_000000, _summary(555, roles))
    (row,) = _rows(root)
    # The first entry lacks these fields; they come from one that has them.
    assert row["sku"] == "006-B4130-00" and row["fit_product_number"] == 4130
    assert row["manufacturer"] == "GARMIN" and row["software_version"] == 8.8
    assert _count(root) == 1


# @spec SILVER-WORKOUTS-SENSORS-001, SILVER-WORKOUTS-CHECKS-019
def test_every_sensor_comes_from_the_latest_capture(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _summary(7, [_strap(1), _strap(2)]), short="old")
    _write(root, 1_700_000_900000, _summary(7, [_strap(3)]), short="new")
    assert _keys(root) == [(7, 3)]
    assert _count(root) == 1


# @spec SILVER-WORKOUTS-SENSORS-001, SILVER-WORKOUTS-CHECKS-019
def test_capture_without_the_array_is_ignored_and_an_empty_one_clears(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _summary(7, [_strap(1)]), short="a7")
    _write(root, 1_700_000_900000, {"activityId": 7, "metadataDTO": {}}, short="b7")
    _write(root, 1_700_000_950000, _summary(7, None), short="c7")
    _write(root, 1_700_000_960000, {"activityId": 7}, short="d7")  # no metadataDTO
    _write(root, 1_700_000_000000, _summary(8, [_strap(1)]), short="a8")
    _write(root, 1_700_000_900000, _summary(8, []), short="b8")  # empty: 8 has none now
    assert _keys(root) == [(7, 1)]
    assert _count(root) == 1


# @spec SILVER-WORKOUTS-SENSORS-001
def test_captures_tied_on_fetch_time_never_mix(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _summary(7, [_strap(1), _strap(2)]), short="x")
    _write(root, 1_700_000_000000, _summary(7, [_strap(3)]), short="y")
    assert _keys(root) in ([(7, 1), (7, 2)], [(7, 3)])


# @spec SILVER-WORKOUTS-SENSORS-001
def test_no_bronze_yields_no_rows_with_the_schema(tmp_path) -> None:
    cols, rows = _query(str(tmp_path / "bronze"))
    assert cols == COLUMNS and rows == []


# @spec SILVER-WORKOUTS-SENSORS-003
@pytest.mark.parametrize("sensors", [{"serialNumber": 1}, "oops", 5])
def test_non_array_sensors_fails_the_rebuild(tmp_path, sensors) -> None:
    root = str(tmp_path / "bronze")
    _write(root, 1_700_000_000000, _summary(7, [_strap(1)]), short="ok")
    _write(root, 1_700_000_900000, _summary(9, sensors), short="bad")
    with pytest.raises(duckdb.Error):
        _rows(root)


# @spec SILVER-WORKOUTS-SENSORS-004, SILVER-WORKOUTS-CHECKS-019
def test_missing_keys_dropped_non_numeric_kept_null(tmp_path) -> None:
    root = str(tmp_path / "bronze")
    ble = {"sourceType": "BLUETOOTH_LOW_ENERGY", "bleDeviceType": "BIKE_POWER"}  # no serial
    entries = [_strap(1), ble, _strap(None), _strap("x")]
    _write(root, 1_700_000_000000, _summary(7, entries), short="a")
    no_id = _summary(0, [_strap(5)])
    del no_id["activityId"]
    _write(root, 1_700_000_000000, no_id, short="b")
    _write(root, 1_700_000_000000, _summary(None, [_strap(6)]), short="c")
    _write(root, 1_700_000_000000, _summary("abc", [_strap(8)]), short="d")
    assert _keys(root) == [(7, 1), (7, None), (None, 8)]
    assert _count(root) == 1  # only the numeric pair
