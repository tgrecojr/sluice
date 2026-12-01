"""Contracts every daily-family table keeps: its build result, its freshness check, and
what its checks do when the table is missing."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from sluice.catalog import REGISTRY
from sluice.checks import Severity
from sluice.config import settings
from sluice.runner import build_tables

pytestmark = pytest.mark.unit

TABLES = ["silver_daily", "silver_body", "silver_fitness"]


@pytest.fixture
def empty_lake(tmp_path, monkeypatch):
    (tmp_path / "bronze").mkdir()
    monkeypatch.setattr(settings, "bronze_root", str(tmp_path / "bronze"))
    monkeypatch.setattr(settings, "silver_root", str(tmp_path / "silver"))


def table(name):
    return next(t for t in REGISTRY.tables if t.name == name)


def checks_of(name):
    return [c for c in REGISTRY.checks if c.table == name]


# @spec SILVER-DAILY-SUMMARY-005, SILVER-DAILY-BODY-006, SILVER-DAILY-FITNESS-005
@pytest.mark.parametrize("name", TABLES)
def test_build_result(empty_lake, name):
    result = build_tables([table(name)]).results[name]
    assert set(result) == {"rows", "bronze_files", "path"}
    assert result["rows"] == 0 and result["bronze_files"] == 0
    assert result["path"] == table(name).path()


# @spec SILVER-DAILY-CHECKS-010
@pytest.mark.parametrize("name", TABLES)
def test_freshness_check_is_defined_and_passes_on_a_fresh_table(empty_lake, name):
    build_tables([table(name)])
    (fresh,) = [c for c in checks_of(name) if c.name == f"{name}_freshness"]
    result = fresh()
    assert result.passed and result.severity == Severity.ERROR


# @spec SILVER-DAILY-CHECKS-011, SILVER-DAILY-CHECKS-012
@pytest.mark.parametrize("name", TABLES)
def test_every_check_fails_at_error_and_alerts_when_the_table_is_missing(empty_lake, name):
    checks = checks_of(name)
    assert len(checks) == 4
    with patch("sluice.checks.alerting._logger.error") as err:
        for check in checks:
            result = check()
            assert not result.passed and result.severity == Severity.ERROR, check.name
    assert err.call_count == len(checks)
    assert {c.kwargs["check"] for c in err.call_args_list} == {c.name for c in checks}
    assert {c.kwargs["asset"] for c in err.call_args_list} == {name}
