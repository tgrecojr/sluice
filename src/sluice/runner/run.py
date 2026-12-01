"""One run: build the selected tables in order, run the selected checks, log every step.

A problem in one table costs that table, not the run: a failed build is recorded and
everything that can still be built and checked is. The log lines written here are
Sluice's only record of what a run did.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

import structlog

from sluice.checks.result import Check, Severity
from sluice.logging_config import get_logger
from sluice.runner.registry import BuildResult, Registry, Table

_logger = get_logger("sluice.runner")

EXIT_OK = 0
EXIT_TABLE_FAILED = 10
EXIT_CHECK_RAISED = 11


class UnknownTable(Exception):
    """``--only`` named a table that is not registered."""


@dataclass(frozen=True)
class Selection:
    """What one run will build and check. ``label`` is ``"all"`` or the table names."""

    tables: tuple[Table, ...]
    checks: tuple[Check, ...]
    label: str | list[str]


@dataclass
class RunReport:
    """What a run did."""

    status: str = "succeeded"
    built: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    results: dict[str, BuildResult] = field(default_factory=dict)
    checks_passed: int = 0
    checks_warned: int = 0
    checks_failed: int = 0
    checks_raised: int = 0

    @property
    def success(self) -> bool:
        return self.status == "succeeded"

    # @spec RUNNER-SUP-003
    @property
    def exit_status(self) -> int:
        """The child's exit status: how the supervisor learns why a run failed."""
        if self.failed or self.skipped:
            return EXIT_TABLE_FAILED
        if self.checks_raised:
            return EXIT_CHECK_RAISED
        return EXIT_OK


# @spec RUNNER-LOG-001
def new_run_id(now: datetime | None = None) -> str:
    """A run id: the UTC start time, a hyphen and four random hex characters."""
    now = now or datetime.now(UTC)
    return f"{now.astimezone(UTC):%Y%m%dT%H%M%SZ}-{secrets.token_hex(2)}"


# @spec RUNNER-LOG-001, RUNNER-LOG-009
def bind_run_id(run_id: str, trigger: str | None = None) -> None:
    """Attach ``run_id``, and ``trigger`` when given, to every line this process logs from now on.

    The trigger on every line is what marks a run started by hand as such in the log.
    """
    structlog.contextvars.bind_contextvars(run_id=run_id)
    if trigger is not None:
        structlog.contextvars.bind_contextvars(trigger=trigger)


# @spec RUNNER-RUN-001, RUNNER-RUN-002, RUNNER-RUN-003, RUNNER-RUN-004
def select(
    registry: Registry, *, only: Sequence[str] | None = None, checks_only: bool = False
) -> Selection:
    """Choose what a run covers.

    Nothing named: every table and check. ``only``: those tables, every table downstream
    of them, and the checks of the tables selected. ``checks_only``: every check, no table.
    """
    if checks_only:
        return Selection(tables=(), checks=registry.checks, label="all")
    if not only:
        return Selection(tables=registry.tables, checks=registry.checks, label="all")

    unknown = [name for name in only if registry.get(name) is None]
    if unknown:
        raise UnknownTable("not a registered table: " + ", ".join(unknown))
    chosen = set(only)
    grew = True
    while grew:  # follow "reads" edges downstream until nothing new is reached
        grew = False
        for t in registry.tables:
            if t.name not in chosen and chosen.intersection(t.upstream):
                chosen.add(t.name)
                grew = True
    tables = tuple(t for t in registry.tables if t.name in chosen)
    checks = tuple(c for c in registry.checks if c.table in chosen)
    return Selection(tables=tables, checks=checks, label=[t.name for t in tables])


def _layer(registry: Registry, table_name: str) -> str:
    found = registry.get(table_name)
    return found.layer if found is not None else "unknown"


# @spec RUNNER-RUN-005, RUNNER-RUN-006, RUNNER-RUN-007, RUNNER-RUN-008
# @spec RUNNER-LOG-003, RUNNER-LOG-004, RUNNER-LOG-005
def _build_phase(
    registry: Registry, tables: Sequence[Table], report: RunReport, *, reraise: bool
) -> None:
    stopped: set[str] = set()  # failed or skipped in this run
    for t in registry.build_order(tables):
        # Only a same-layer upstream blocks: gold is built from whatever silver is on disk.
        blocker = next(
            (u for u in t.upstream if u in stopped and _layer(registry, u) == t.layer), None
        )
        if blocker is not None:
            stopped.add(t.name)
            report.skipped.append(t.name)
            _logger.warning("sluice_table_skipped", layer=t.layer, table=t.name, upstream=blocker)
            continue
        started = time.monotonic()
        try:
            result = t.build()
        except Exception as exc:
            stopped.add(t.name)
            report.failed.append(t.name)
            _logger.error(
                "sluice_table_failed",
                layer=t.layer,
                table=t.name,
                duration_s=round(time.monotonic() - started, 3),
                error_type=type(exc).__name__,
                exc_info=True,
            )
            if reraise:
                raise
            continue
        report.built.append(t.name)
        report.results[t.name] = result
        _logger.info(
            "sluice_table_built",
            layer=t.layer,
            table=t.name,
            duration_s=round(time.monotonic() - started, 3),
            **result,
        )


# @spec RUNNER-RUN-009, RUNNER-RUN-010, RUNNER-LOG-006, RUNNER-LOG-007
def _check_phase(registry: Registry, checks: Sequence[Check], report: RunReport) -> None:
    for c in checks:
        layer = _layer(registry, c.table)
        started = time.monotonic()
        try:
            result = c()
        except Exception as exc:
            report.checks_raised += 1
            _logger.error(
                "sluice_check_raised",
                layer=layer,
                table=c.table,
                check=c.name,
                duration_s=round(time.monotonic() - started, 3),
                error_type=type(exc).__name__,
                exc_info=True,
            )
            continue
        if result.passed:
            report.checks_passed += 1
        elif result.severity is Severity.WARN:
            report.checks_warned += 1
        else:
            report.checks_failed += 1
        log = _logger.info if result.passed else _logger.warning
        log(
            "sluice_check_result",
            layer=layer,
            table=c.table,
            check=c.name,
            passed=result.passed,
            severity=result.severity.value,
            duration_s=round(time.monotonic() - started, 3),
            metadata=dict(result.metadata),
        )


# @spec RUNNER-RUN-011, RUNNER-LOG-002, RUNNER-LOG-008
def execute(
    registry: Registry,
    selection: Selection,
    *,
    trigger: str = "manual",
    command: str = "run",
    version: str = "unknown",
    reraise: bool = False,
) -> RunReport:
    """Run both phases over ``selection`` and return what happened."""
    started = time.monotonic()
    report = RunReport()
    _logger.info(
        "sluice_run_started",
        trigger=trigger,
        command=command,
        selection=selection.label,
        version=version,
    )
    _build_phase(registry, selection.tables, report, reraise=reraise)
    _check_phase(registry, selection.checks, report)
    # A check that returns a failing result is reported on its own lines; it does not
    # fail the run. A table that was not built, or a check that could not run, does.
    if report.failed or report.skipped or report.checks_raised:
        report.status = "failed"
    _logger.info(
        "sluice_run_finished",
        status=report.status,
        trigger=trigger,
        command=command,
        duration_s=round(time.monotonic() - started, 3),
        tables_built=len(report.built),
        tables_failed=len(report.failed),
        tables_skipped=len(report.skipped),
        checks_passed=report.checks_passed,
        checks_warned=report.checks_warned,
        checks_failed=report.checks_failed,
        checks_raised=report.checks_raised,
    )
    return report


def build_tables(tables: Sequence[Table], *, raise_on_error: bool = True) -> RunReport:
    """Build ``tables`` in dependency order, with no checks. For tests and hand use.

    Goes through the same build path as a run, so a failure is isolated and logged the
    same way. With ``raise_on_error`` (the default) the first failure is re-raised.
    """
    registry = Registry(tables, [])
    selection = Selection(tables=tuple(tables), checks=(), label=[t.name for t in tables])
    return execute(registry, selection, reraise=raise_on_error)
