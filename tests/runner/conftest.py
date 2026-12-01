"""Shared helpers for runner tests: tiny fake tables and checks, and a recording logger."""

from __future__ import annotations

import pytest

from sluice.checks import CheckResult, Severity, check
from sluice.runner.registry import Registry, table


class Recorder:
    """Stands in for a structlog logger and remembers every line."""

    def __init__(self) -> None:
        self.lines: list[tuple[str, str, dict]] = []

    def _log(self, level: str, event: str, **fields) -> None:
        self.lines.append((level, event, fields))

    def info(self, event, **f):
        self._log("info", event, **f)

    def warning(self, event, **f):
        self._log("warning", event, **f)

    def error(self, event, **f):
        self._log("error", event, **f)

    def events(self, name: str | None = None) -> list[tuple[str, str, dict]]:
        return [ln for ln in self.lines if name is None or ln[1] == name]

    def names(self) -> list[str]:
        return [ln[1] for ln in self.lines]


def make_table(name, layer="silver", upstream=(), *, fails=False, calls=None, tmp=None):
    path = str(tmp / f"{name}.parquet") if tmp is not None else f"/nowhere/{name}.parquet"

    @table(name=name, layer=layer, upstream=upstream, path=lambda: path)
    def _build():
        if calls is not None:
            calls.append(name)
        if fails:
            raise ValueError(f"{name} broke")
        if tmp is not None:
            open(path, "w").close()
        return {"rows": 1, "path": path}

    return _build


def make_check(name, table_name, *, passed=True, severity=Severity.ERROR, raises=False, calls=None):
    @check(table=table_name, name=name)
    def _fn():
        if calls is not None:
            calls.append(name)
        if raises:
            raise RuntimeError(f"{name} crashed")
        return CheckResult(passed=passed, severity=severity, metadata={"n": 1})

    return _fn


def freshness(table_name, **kw):
    return make_check(f"{table_name}_freshness", table_name, **kw)


def registry_of(tables, extra_checks=()):
    """A valid registry: every table gets a passing freshness check, plus any extras."""
    return Registry(tables, [freshness(t.name) for t in tables] + list(extra_checks))


@pytest.fixture
def log(monkeypatch):
    import sluice.checks.alerting as alerting
    import sluice.runner.run as run

    rec = Recorder()
    monkeypatch.setattr(run, "_logger", rec)
    monkeypatch.setattr(alerting, "_logger", rec)
    return rec
