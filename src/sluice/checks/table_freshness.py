"""Table freshness for the derived layers (silver, gold).

A table whose Parquet wasn't rewritten recently fails at ERROR. A failed rebuild leaves
the previous Parquet in place, where every structural check still passes, so freshness is
what keeps a rebuild that fails day after day from going quiet. It measures the table's
last write (file modification time), not the newest data in it: a day with nothing new
still rewrites the table.

Checked right after the day's builds, a table is minutes old normally, about 24 h after
one missed rebuild and about 48 h after two, so a 36 h limit pages on the second
consecutive miss. See docs/intent/core/checks/checks-design.md (Table freshness).
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable

from sluice.checks.result import Check, CheckResult, Severity, check

MAX_AGE_HOURS = 36.0


# @spec CORE-CHECKS-TABLE-001, CORE-CHECKS-TABLE-002, CORE-CHECKS-TABLE-003
def table_freshness_check(table: object, path_fn: Callable[[], str]) -> Check:
    """An ERROR check ``<table>_freshness`` on ``path_fn()``'s Parquet modification time.

    ``table`` is a table or its name. ``path_fn`` is called at check time (so a test or
    config change to the layer root applies). A missing table fails at ERROR, like every
    check. Built with :func:`check`, so it alerts like any other.
    """
    table_name = str(getattr(table, "name", table))
    name = f"{table_name}_freshness"

    @check(table=table_name, name=name)
    def _check() -> CheckResult:
        path = path_fn()
        if not os.path.exists(path):
            return CheckResult(
                passed=False,
                severity=Severity.ERROR,
                metadata={"error": f"output missing: {path}"},
            )
        age_h = (time.time() - os.path.getmtime(path)) / 3600
        return CheckResult(
            passed=age_h <= MAX_AGE_HOURS,
            severity=Severity.ERROR,
            metadata={"age_hours": round(age_h, 2), "max_age_hours": MAX_AGE_HOURS},
        )

    return _check
