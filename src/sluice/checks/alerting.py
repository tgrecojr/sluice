"""Make a failing check emit a distinct, alertable log line.

A failed check is only a return value until something reports it. When a wrapped check
returns a **failing, ERROR-severity** result this logs one structured
``asset_check_failed`` line through the shared logger, which ships to Loki. A single
Grafana rule on that line then covers every layer's page-worthy checks.

WARN-severity failures are intentionally *not* emitted here: they are logged by the runner
and don't page. A check that *raises* emits the same line before the exception propagates,
so a crash pages like a clean failure.

The line is named ``asset_check_failed`` and its field ``asset`` because the alert rule and
the dashboards that read it match on those names.
"""

from __future__ import annotations

import functools
from collections.abc import Callable

from sluice.logging_config import get_logger

_logger = get_logger("sluice.checks.alerting")


def _is_failing_error(result: object) -> bool:
    severity = getattr(result, "severity", None)
    return getattr(result, "passed", True) is False and getattr(severity, "value", None) == "ERROR"


# @spec CORE-CHECKS-ALERT-001, CORE-CHECKS-ALERT-002, CORE-CHECKS-ALERT-004
def alerting_check(_fn: Callable | None = None, *, name: str | None = None, asset: object = None):
    """Decorate a check function so a failing ERROR result logs ``asset_check_failed``.

    Usable bare (``@alerting_check``; the check name is the function name) or
    parametrized (``@alerting_check(name=..., asset=...)``). A check that raises logs the
    same line and the exception is re-raised. Never lets logging break a check: any
    error while emitting is swallowed.
    """

    def deco(fn: Callable) -> Callable:
        check_name = name or getattr(fn, "__name__", "check")

        def _signal() -> None:
            fields = {"check": check_name}
            if asset is not None:
                fields["asset"] = str(asset)
            _logger.error("asset_check_failed", **fields)

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                result = fn(*args, **kwargs)
            except Exception:
                # A check that crashes pages like one that fails; the run still records it.
                try:
                    _signal()
                except Exception:  # noqa: BLE001 - alerting must never mask the error
                    pass
                raise
            try:
                if _is_failing_error(result):
                    _signal()
            except Exception:  # noqa: BLE001 - alerting must never break a check
                pass
            return result

        return wrapper

    return deco(_fn) if _fn is not None else deco
