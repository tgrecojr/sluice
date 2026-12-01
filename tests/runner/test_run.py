"""The run sequence: selection, order, what a failure costs, and the log it leaves."""

from __future__ import annotations

import re

import pytest
import structlog

from sluice.checks import Severity
from sluice.runner.run import (
    UnknownTable,
    bind_run_id,
    build_tables,
    execute,
    new_run_id,
    select,
)

from .conftest import freshness, make_check, make_table, registry_of

pytestmark = pytest.mark.unit


def sleep_like(calls=None, *, garmin_fails=False, gold_fails=False):
    """garmin + whoop -> sleep (silver); other (silver); mart (gold) reads sleep and other."""
    garmin = make_table("garmin", calls=calls, fails=garmin_fails)
    whoop = make_table("whoop", calls=calls)
    sleep = make_table("sleep", upstream=("garmin", "whoop"), calls=calls)
    other = make_table("other", calls=calls)
    mart = make_table("mart", "gold", upstream=("sleep", "other"), calls=calls, fails=gold_fails)
    return [garmin, whoop, sleep, other, mart]


# @spec RUNNER-RUN-001
def test_run_selects_everything():
    reg = registry_of(sleep_like())
    sel = select(reg)
    assert [t.name for t in sel.tables] == ["garmin", "whoop", "sleep", "other", "mart"]
    assert len(sel.checks) == 5 and sel.label == "all"


# @spec RUNNER-RUN-002
def test_only_selects_named_tables_their_downstream_and_those_checks():
    reg = registry_of(sleep_like())
    sel = select(reg, only=["garmin"])
    assert [t.name for t in sel.tables] == ["garmin", "sleep", "mart"]
    assert {c.table for c in sel.checks} == {"garmin", "sleep", "mart"}
    assert sel.label == ["garmin", "sleep", "mart"]
    assert [t.name for t in select(reg, only=["other", "whoop"]).tables] == [
        "whoop",
        "sleep",
        "other",
        "mart",
    ]


# @spec RUNNER-RUN-003
def test_only_with_an_unknown_table_is_refused():
    with pytest.raises(UnknownTable) as exc:
        select(registry_of(sleep_like()), only=["garmin", "nope"])
    assert "nope" in str(exc.value)


# @spec RUNNER-RUN-004
def test_checks_only_selects_every_check_and_no_table():
    sel = select(registry_of(sleep_like()), checks_only=True)
    assert sel.tables == () and len(sel.checks) == 5


# @spec RUNNER-RUN-005
def test_builds_in_dependency_then_registration_order(log):
    calls: list[str] = []
    # Registered out of dependency order on purpose: the mart first.
    mart = make_table("mart", "gold", upstream=("b",), calls=calls)
    b = make_table("b", upstream=("a",), calls=calls)
    c = make_table("c", calls=calls)
    a = make_table("a", calls=calls)
    reg = registry_of([mart, b, c, a])
    report = execute(reg, select(reg))
    assert calls == ["c", "a", "b", "mart"]
    assert report.status == "succeeded" and report.built == ["c", "a", "b", "mart"]


# @spec RUNNER-RUN-006, RUNNER-RUN-007, RUNNER-RUN-008
def test_a_failure_skips_same_layer_downstream_but_not_gold_or_unrelated(log):
    calls: list[str] = []
    reg = registry_of(sleep_like(calls, garmin_fails=True))
    report = execute(reg, select(reg))
    assert calls == ["garmin", "whoop", "other", "mart"]  # sleep's build was never called
    assert report.failed == ["garmin"] and report.skipped == ["sleep"]
    assert report.built == ["whoop", "other", "mart"]
    assert report.status == "failed"


# @spec RUNNER-RUN-007
def test_a_skip_propagates_through_the_same_layer(log):
    calls: list[str] = []
    a = make_table("a", calls=calls, fails=True)
    b = make_table("b", upstream=("a",), calls=calls)
    c = make_table("c", upstream=("b",), calls=calls)
    reg = registry_of([a, b, c])
    report = execute(reg, select(reg))
    assert calls == ["a"] and report.skipped == ["b", "c"]


# @spec RUNNER-RUN-009, RUNNER-RUN-010
def test_every_check_runs_whatever_happened(log):
    ran: list[str] = []
    tables = sleep_like(garmin_fails=True)
    checks = [freshness(t.name, calls=ran) for t in tables]
    checks.insert(1, make_check("whoop_crashes", "whoop", raises=True, calls=ran))
    from sluice.runner.registry import Registry

    reg = Registry(tables, checks)
    report = execute(reg, select(reg))
    assert ran == [
        "garmin_freshness",
        "whoop_crashes",
        "whoop_freshness",
        "sleep_freshness",
        "other_freshness",
        "mart_freshness",
    ]
    assert report.checks_raised == 1 and report.checks_passed == 5


# @spec RUNNER-RUN-011
def test_status_and_child_exit_status(log):
    ok = registry_of([make_table("a")], [make_check("a_bad", "a", passed=False)])
    report = execute(ok, select(ok))
    assert (
        report.status == "succeeded" and report.exit_status == 0
    )  # a failing result is not a failed run
    assert report.checks_failed == 1

    bad_table = registry_of([make_table("a", fails=True)])
    report = execute(bad_table, select(bad_table))
    assert report.status == "failed" and report.exit_status == 10

    raised = registry_of([make_table("a")], [make_check("a_crash", "a", raises=True)])
    report = execute(raised, select(raised))
    assert report.status == "failed" and report.exit_status == 11


# @spec RUNNER-LOG-001
def test_run_id_format_and_binding():
    rid = new_run_id()
    assert re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{4}", rid)
    try:
        bind_run_id(rid)
        assert structlog.contextvars.get_contextvars()["run_id"] == rid
    finally:
        structlog.contextvars.clear_contextvars()


# @spec RUNNER-LOG-002, RUNNER-LOG-008
def test_started_and_finished_lines(log):
    reg = registry_of(sleep_like())
    execute(reg, select(reg, only=["other"]), trigger="catch_up", command="run", version="abc123")
    ((_, _, started),) = log.events("sluice_run_started")
    assert started == {
        "trigger": "catch_up",
        "command": "run",
        "selection": ["other", "mart"],
        "version": "abc123",
    }
    level, _, fin = log.events("sluice_run_finished")[0]
    assert level == "info" and log.names()[-1] == "sluice_run_finished"
    assert fin["status"] == "succeeded" and fin["trigger"] == "catch_up" and fin["command"] == "run"
    assert fin["duration_s"] >= 0
    counts = {k: fin[k] for k in fin if k.startswith(("tables_", "checks_"))}
    assert counts == {
        "tables_built": 2,
        "tables_failed": 0,
        "tables_skipped": 0,
        "checks_passed": 2,
        "checks_warned": 0,
        "checks_failed": 0,
        "checks_raised": 0,
    }


# @spec RUNNER-LOG-002
def test_selection_is_all_for_a_full_run(log):
    reg = registry_of(sleep_like())
    execute(reg, select(reg))
    assert log.events("sluice_run_started")[0][2]["selection"] == "all"


# @spec RUNNER-LOG-003, RUNNER-LOG-004, RUNNER-LOG-005
def test_table_lines(log):
    reg = registry_of(sleep_like(garmin_fails=True))
    execute(reg, select(reg))
    level, _, built = log.events("sluice_table_built")[0]
    assert level == "info" and built["table"] == "whoop" and built["layer"] == "silver"
    assert (
        built["rows"] == 1 and built["path"].endswith("whoop.parquet") and built["duration_s"] >= 0
    )
    level, _, failed = log.events("sluice_table_failed")[0]
    assert level == "error" and failed["table"] == "garmin" and failed["layer"] == "silver"
    assert failed["error_type"] == "ValueError" and failed["exc_info"] and failed["duration_s"] >= 0
    assert "broke" not in str({k: v for k, v in failed.items() if k != "exc_info"})
    level, _, skipped = log.events("sluice_table_skipped")[0]
    assert level == "warning"
    assert skipped == {"layer": "silver", "table": "sleep", "upstream": "garmin"}


# @spec RUNNER-LOG-006, RUNNER-LOG-007
def test_check_lines(log):
    reg = registry_of(
        [make_table("a")],
        [
            make_check("a_warn", "a", passed=False, severity=Severity.WARN),
            make_check("a_err", "a", passed=False),
            make_check("a_crash", "a", raises=True),
        ],
    )
    report = execute(reg, select(reg))
    results = {f["check"]: (lvl, f) for lvl, _, f in log.events("sluice_check_result")}
    lvl, ok = results["a_freshness"]
    assert lvl == "info" and ok["passed"] is True and ok["severity"] == "ERROR"
    assert ok["table"] == "a" and ok["layer"] == "silver" and ok["metadata"] == {"n": 1}
    assert ok["duration_s"] >= 0
    assert results["a_warn"][0] == "warning" and results["a_warn"][1]["severity"] == "WARN"
    assert results["a_err"][0] == "warning" and results["a_err"][1]["passed"] is False
    level, _, raised = log.events("sluice_check_raised")[0]
    assert level == "error" and raised["check"] == "a_crash" and raised["table"] == "a"
    assert raised["error_type"] == "RuntimeError" and raised["exc_info"]
    # Paging lines: the failing ERROR check and the crashed check, not the WARN one.
    assert sorted(f["check"] for _, _, f in log.events("asset_check_failed")) == [
        "a_crash",
        "a_err",
    ]
    assert (
        report.checks_passed,
        report.checks_warned,
        report.checks_failed,
        report.checks_raised,
    ) == (1, 1, 1, 1)


def test_build_tables_helper_builds_in_order_and_reports(log, tmp_path):
    a = make_table("a", tmp=tmp_path)
    b = make_table("b", upstream=("a",), tmp=tmp_path)
    res = build_tables([a, b])
    assert res.success and set(res.results) == {"a", "b"} and res.results["a"]["rows"] == 1
    bad = make_table("bad", fails=True)
    assert not build_tables([bad], raise_on_error=False).success
    with pytest.raises(ValueError):
        build_tables([bad])
