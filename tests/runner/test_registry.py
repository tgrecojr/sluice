"""The registry: what it holds, and what it refuses."""

from __future__ import annotations

import pytest

from sluice.checks import Severity
from sluice.runner.registry import Registry, RegistryError, Table

from .conftest import freshness, make_check, make_table, registry_of

pytestmark = pytest.mark.unit


# @spec RUNNER-REG-001
def test_holds_tables_and_checks():
    a = make_table("a")
    b = make_table("b", "gold", upstream=("a",))
    reg = registry_of([a, b])
    assert isinstance(a, Table)
    assert [(t.name, t.layer, t.upstream) for t in reg.tables] == [
        ("a", "silver", ()),
        ("b", "gold", ("a",)),
    ]
    assert a.path() == "/nowhere/a.parquet" and a.build() == {"rows": 1, "path": a.path()}
    assert [(c.name, c.table) for c in reg.checks] == [("a_freshness", "a"), ("b_freshness", "b")]
    reg.validate()


# @spec RUNNER-REG-002
def test_a_registered_check_alerts_with_its_name_and_table(log):
    reg = registry_of([make_table("a")], [make_check("a_ranges", "a", passed=False)])
    failing = next(c for c in reg.checks if c.name == "a_ranges")
    assert failing().passed is False
    assert log.events("asset_check_failed") == [
        ("error", "asset_check_failed", {"check": "a_ranges", "asset": "a"})
    ]


# @spec RUNNER-REG-002
def test_the_registry_refuses_a_bare_function_as_a_check():
    with pytest.raises(TypeError):
        Registry([make_table("a")], [lambda: None])


def _violations(tables, checks):
    with pytest.raises(RegistryError) as exc:
        Registry(tables, checks).validate()
    return exc.value.violations


# @spec RUNNER-REG-003
def test_duplicate_names_are_refused():
    v = _violations([make_table("a"), make_table("a")], [freshness("a"), freshness("a")])
    assert any("a" in m and "table" in m for m in v)
    assert any("a_freshness" in m and "check" in m for m in v)


# @spec RUNNER-REG-004
def test_unknown_upstream_and_cycles_are_refused():
    v = _violations([make_table("a", upstream=("ghost",))], [freshness("a")])
    assert any("ghost" in m for m in v)
    x = make_table("x", upstream=("y",))
    y = make_table("y", upstream=("x",))
    v = _violations([x, y], [freshness("x"), freshness("y")])
    assert any("cycle" in m for m in v)


# @spec RUNNER-REG-005
def test_silver_may_not_read_gold():
    g = make_table("g", "gold")
    s = make_table("s", "silver", upstream=("g",))
    v = _violations([g, s], [freshness("g"), freshness("s")])
    assert any("s" in m and "gold" in m for m in v)


# @spec RUNNER-REG-006
def test_a_check_for_an_unregistered_table_is_refused():
    v = _violations([make_table("a")], [freshness("a"), make_check("orphan", "nope")])
    assert any("orphan" in m and "nope" in m for m in v)


# @spec RUNNER-REG-007
def test_a_table_without_a_freshness_check_is_refused():
    v = _violations([make_table("a")], [make_check("a_ranges", "a", severity=Severity.ERROR)])
    assert any("a_freshness" in m for m in v)


# @spec RUNNER-REG-003, RUNNER-REG-004, RUNNER-REG-007
def test_every_violation_is_reported_at_once():
    v = _violations([make_table("a", upstream=("ghost",)), make_table("b")], [])
    assert len(v) >= 3  # ghost upstream, and two missing freshness checks
