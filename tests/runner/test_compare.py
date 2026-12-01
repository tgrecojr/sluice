"""Comparing two layer roots."""

from __future__ import annotations

import os

import pytest

from sluice.cli import main
from sluice.lake import connect
from sluice.runner.compare import compare_roots

pytestmark = pytest.mark.unit


def write(root, rel: str, select: str) -> None:
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    connect().execute(f"COPY ({select}) TO '{path}' (FORMAT parquet)")


ROWS = "SELECT * FROM (VALUES (1, 'a'), (2, 'b'), (2, 'b')) AS t(id, name)"


@pytest.fixture
def roots(tmp_path):
    left, right = str(tmp_path / "left"), str(tmp_path / "right")
    for root in (left, right):
        write(root, "sleep/silver_sleep.parquet", ROWS)
    return left, right


def by_path(left, right):
    return {d.path: d for d in compare_roots(left, right)}


# @spec RUNNER-COMPARE-001, RUNNER-COMPARE-002
def test_identical_roots_match(roots):
    d = by_path(*roots)["sleep/silver_sleep.parquet"]
    assert d.in_left and d.in_right and d.schema_equal
    assert (d.rows_left, d.rows_right, d.only_left, d.only_right) == (3, 3, 0, 0)
    assert d.matches and main(["compare", *roots]) == 0


# @spec RUNNER-COMPARE-001, RUNNER-COMPARE-002
def test_a_file_on_one_side_only(roots, capsys):
    write(roots[0], "body/silver_body.parquet", ROWS)
    d = by_path(*roots)["body/silver_body.parquet"]
    assert d.in_left and not d.in_right and not d.matches
    assert main(["compare", *roots]) == 1
    assert "body/silver_body.parquet" in capsys.readouterr().out


# @spec RUNNER-COMPARE-001
@pytest.mark.parametrize(
    "other",
    [
        "SELECT * FROM (VALUES (1, 'a'), (2, 'b'), (2, 'b')) AS t(id, label)",  # a name
        "SELECT name, id FROM (VALUES (1, 'a'), (2, 'b'), (2, 'b')) AS t(id, name)",  # order
        "SELECT id::BIGINT AS id, name FROM (VALUES (1, 'a'), (2, 'b'), (2, 'b')) AS t(id, name)",
    ],
)
def test_schema_differences_are_found(roots, other):
    write(roots[1], "sleep/silver_sleep.parquet", other)
    d = by_path(*roots)["sleep/silver_sleep.parquet"]
    assert not d.schema_equal and not d.matches


# @spec RUNNER-COMPARE-001
def test_row_differences_count_duplicates(roots):
    # Same distinct rows, but (2, 'b') appears once on the right instead of twice.
    write(
        roots[1],
        "sleep/silver_sleep.parquet",
        "SELECT * FROM (VALUES (1, 'a'), (2, 'b'), (3, 'c')) AS t(id, name)",
    )
    d = by_path(*roots)["sleep/silver_sleep.parquet"]
    assert d.schema_equal and (d.rows_left, d.rows_right) == (3, 3)
    assert (d.only_left, d.only_right) == (1, 1) and not d.matches


# @spec RUNNER-COMPARE-003
def test_compare_changes_nothing(roots):
    def snapshot():
        return sorted(
            (
                os.path.join(dp, f),
                os.path.getmtime(os.path.join(dp, f)),
                os.path.getsize(os.path.join(dp, f)),
            )
            for root in roots
            for dp, _, fs in os.walk(root)
            for f in fs
        )

    before = snapshot()
    main(["compare", *roots])
    assert snapshot() == before


# @spec RUNNER-COMPARE-004
def test_a_missing_root_is_a_usage_error(roots, tmp_path, capsys):
    missing = str(tmp_path / "nope")
    assert main(["compare", roots[0], missing]) == 2
    assert missing in capsys.readouterr().err
