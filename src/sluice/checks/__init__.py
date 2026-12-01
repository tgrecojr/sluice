"""Table-agnostic check helpers shared by silver and gold.

* :class:`CheckResult`, :class:`Severity` and :func:`check` — what a check is.
* :func:`alerting_check` — a failing ERROR check (or one that raises) logs one
  ``asset_check_failed`` line, which Grafana pages on.
* :func:`~sluice.checks.table_freshness.table_freshness_check` — the ERROR check that a
  table's Parquet was rebuilt recently.
"""

from sluice.checks.alerting import alerting_check
from sluice.checks.result import Check, CheckResult, Severity, check

__all__ = ["Check", "CheckResult", "Severity", "alerting_check", "check"]
