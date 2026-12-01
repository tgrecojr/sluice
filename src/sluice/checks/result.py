"""What a check is and what it returns.

A check is a function of no arguments that reads one table's written Parquet and says
whether it is sound. It *returns* a failing result for a table that is wrong and *raises*
only when it cannot evaluate at all.
"""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass, field

from sluice.checks.alerting import alerting_check


class Severity(enum.Enum):
    """What a failure of a check means: ERROR pages, WARN is logged."""

    ERROR = "ERROR"
    WARN = "WARN"


# @spec CORE-CHECKS-RESULT-001
@dataclass(frozen=True)
class CheckResult:
    """A check's verdict. ``metadata`` holds counts and aggregates, never row values."""

    passed: bool
    severity: Severity
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class Check:
    """A named check on one table. Calling it runs it."""

    name: str
    table: str
    fn: Callable[[], CheckResult]

    def __call__(self) -> CheckResult:
        return self.fn()


# @spec RUNNER-REG-002
def check(*, table: object, name: str) -> Callable[[Callable[[], CheckResult]], Check]:
    """Define a check on ``table`` (a table or its name).

    This is the only way to make a :class:`Check`, and it wraps the function in
    :func:`alerting_check`, so a check that does not page on an ERROR failure cannot exist.
    """
    table_name = str(getattr(table, "name", table))

    def deco(fn: Callable[[], CheckResult]) -> Check:
        return Check(
            name=name, table=table_name, fn=alerting_check(name=name, asset=table_name)(fn)
        )

    return deco
