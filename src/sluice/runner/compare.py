"""Compare two directory trees of Parquet files, file by file. Reads only.

How a DuckDB upgrade or a change to a transform is shown to leave the tables unchanged:
build to a scratch root and compare it with the live one.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from sluice.lake import connect


@dataclass(frozen=True)
class FileDiff:
    """How one relative path compares across the two roots."""

    path: str
    in_left: bool
    in_right: bool
    schema_equal: bool = False
    rows_left: int | None = None
    rows_right: int | None = None
    only_left: int | None = None
    only_right: int | None = None

    @property
    def matches(self) -> bool:
        return (
            self.in_left
            and self.in_right
            and self.schema_equal
            and self.rows_left == self.rows_right
            and self.only_left == 0
            and self.only_right == 0
        )


def _parquet_files(root: str) -> set[str]:
    found = set()
    for dirpath, _, files in os.walk(root):
        for name in files:
            if name.endswith(".parquet"):
                rel = os.path.relpath(os.path.join(dirpath, name), root)
                found.add(rel.replace(os.sep, "/"))
    return found


def _src(path: str) -> str:
    return "read_parquet('" + path.replace("'", "''") + "')"


# @spec RUNNER-COMPARE-001, RUNNER-COMPARE-003, RUNNER-COMPARE-004
def compare_roots(left: str, right: str) -> list[FileDiff]:
    """One :class:`FileDiff` per ``.parquet`` path found under either root, sorted.

    Raises:
        FileNotFoundError: naming a root that is not an existing directory.
    """
    for root in (left, right):
        if not os.path.isdir(root):
            raise FileNotFoundError(root)
    in_left, in_right = _parquet_files(left), _parquet_files(right)
    con = connect()
    out: list[FileDiff] = []
    for rel in sorted(in_left | in_right):
        if rel not in in_left or rel not in in_right:
            out.append(FileDiff(rel, rel in in_left, rel in in_right))
            continue
        a, b = _src(os.path.join(left, rel)), _src(os.path.join(right, rel))

        def schema(src: str) -> list[tuple[str, str]]:
            rows = con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()
            return [(r[0], r[1]) for r in rows]

        def scalar(sql: str) -> int:
            return int(con.execute(sql).fetchone()[0])

        same_schema = schema(a) == schema(b)
        only_left = only_right = None
        if same_schema:
            one_sided = "SELECT * FROM {x} EXCEPT ALL SELECT * FROM {y}"
            # EXCEPT ALL keeps duplicates, so a row that appears twice on one side and
            # once on the other counts as a difference.
            only_left = scalar(f"SELECT count(*) FROM ({one_sided.format(x=a, y=b)})")
            only_right = scalar(f"SELECT count(*) FROM ({one_sided.format(x=b, y=a)})")
        out.append(
            FileDiff(
                path=rel,
                in_left=True,
                in_right=True,
                schema_equal=same_schema,
                rows_left=scalar(f"SELECT count(*) FROM {a}"),
                rows_right=scalar(f"SELECT count(*) FROM {b}"),
                only_left=only_left,
                only_right=only_right,
            )
        )
    return out
