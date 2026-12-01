"""The registry: every table and check Sluice knows, validated before anything runs.

The runner knows tables and checks only through this. Adding a table is registering it,
and a registry that would let a table go stale unnoticed, or build in an impossible
order, is refused at startup rather than discovered at 07:05.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sluice.checks.result import Check

LAYERS = ("silver", "gold")

BuildResult = dict[str, object]


# @spec RUNNER-REG-001
@dataclass(frozen=True)
class Table:
    """A registered table. Calling it builds it."""

    name: str
    layer: str
    upstream: tuple[str, ...]
    path: Callable[[], str]
    build: Callable[[], BuildResult]

    def __call__(self) -> BuildResult:
        return self.build()


def table(
    *, name: str, layer: str, path: Callable[[], str], upstream: Sequence[str] = ()
) -> Callable[[Callable[[], BuildResult]], Table]:
    """Declare a table: its name, layer, the registered tables it reads, and its path.

    The decorated function rebuilds the table and returns its build result (``rows``,
    ``path``, and ``bronze_files`` for a table that reads bronze).
    """

    def deco(build: Callable[[], BuildResult]) -> Table:
        return Table(name=name, layer=layer, upstream=tuple(upstream), path=path, build=build)

    return deco


class RegistryError(Exception):
    """The registry breaks one or more of its rules. ``violations`` names each."""

    def __init__(self, violations: list[str]) -> None:
        super().__init__("invalid registry:\n" + "\n".join(f"  - {v}" for v in violations))
        self.violations = violations


class Registry:
    """Tables and checks, in registration order."""

    def __init__(self, tables: Sequence[Table], checks: Sequence[Check]) -> None:
        for t in tables:
            if not isinstance(t, Table):
                raise TypeError(f"not a Table (declare it with @table): {t!r}")
        for c in checks:
            # @spec RUNNER-REG-002
            if not isinstance(c, Check):
                raise TypeError(f"not a Check (define it with @check): {c!r}")
        self.tables: tuple[Table, ...] = tuple(tables)
        self.checks: tuple[Check, ...] = tuple(checks)

    def get(self, name: str) -> Table | None:
        return next((t for t in self.tables if t.name == name), None)

    # @spec RUNNER-REG-003, RUNNER-REG-004, RUNNER-REG-005, RUNNER-REG-006, RUNNER-REG-007
    def violations(self) -> list[str]:
        """Every rule this registry breaks; empty when it is valid."""
        out: list[str] = []
        names = [t.name for t in self.tables]
        for dup in sorted({n for n in names if names.count(n) > 1}):
            out.append(f"table name used more than once: {dup}")
        check_names = [c.name for c in self.checks]
        for dup in sorted({n for n in check_names if check_names.count(n) > 1}):
            out.append(f"check name used more than once: {dup}")

        by_name = {t.name: t for t in self.tables}
        for t in self.tables:
            if t.layer not in LAYERS:
                out.append(f"table {t.name} has unknown layer {t.layer!r}")
            for up in t.upstream:
                if up not in by_name:
                    out.append(f"table {t.name} declares unregistered upstream {up}")
                elif t.layer == "silver" and by_name[up].layer == "gold":
                    out.append(f"silver table {t.name} declares gold table {up} as upstream")
        if self._has_cycle(by_name):
            out.append("the upstream declarations form a cycle")

        for c in self.checks:
            if c.table not in by_name:
                out.append(f"check {c.name} belongs to unregistered table {c.table}")
        have = set(check_names)
        for t in self.tables:
            if f"{t.name}_freshness" not in have:
                out.append(f"table {t.name} has no check named {t.name}_freshness")
        return out

    @staticmethod
    def _has_cycle(by_name: dict[str, Table]) -> bool:
        done: set[str] = set()
        visiting: set[str] = set()

        def visit(name: str) -> bool:
            if name in done:
                return False
            if name in visiting:
                return True
            visiting.add(name)
            hit = any(visit(up) for up in by_name[name].upstream if up in by_name)
            visiting.discard(name)
            done.add(name)
            return hit

        return any(visit(n) for n in by_name)

    def validate(self) -> None:
        """Raise :class:`RegistryError` naming every violation, if there is one."""
        found = self.violations()
        if found:
            raise RegistryError(found)

    def build_order(self, tables: Sequence[Table] | None = None) -> list[Table]:
        """``tables`` (default: all) with each after the selected tables it reads.

        Among tables that are ready, registration order decides, so the order is the
        same every run.
        """
        pending = list(self.tables if tables is None else tables)
        selected = {t.name for t in pending}
        ordered: list[Table] = []
        placed: set[str] = set()
        while pending:
            ready = next(
                (t for t in pending if all(u in placed or u not in selected for u in t.upstream)),
                None,
            )
            if ready is None:  # a cycle; validation reports it, don't loop forever here
                ordered.extend(pending)
                break
            pending.remove(ready)
            ordered.append(ready)
            placed.add(ready.name)
        return ordered
