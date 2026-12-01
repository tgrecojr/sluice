---
parent: core
prefix: CORE-RUNTIME
---

# Runtime: settings and logging

## Context and Design Philosophy

Two small pieces every other component imports: where the lake is, and how to log. Both are
deliberately plain. Settings are three paths. The logger's job is to make sure that whatever
any code path logs is safe to ship and matches what the alert rules read.

## Settings

`sluice.config` reads the environment once into one settings object:

| Variable | Required | Meaning |
|---|---|---|
| `BRONZE_ROOT` | yes | The raw layer, written by WearStream. Read only; the protected root for every silver write |
| `SILVER_ROOT` | yes | Where silver tables are written; the protected root for every gold write |
| `GOLD_ROOT` | yes | Where gold marts are written |
| `LOG_LEVEL` | no (`INFO`) | Standard level name |
| `ENVIRONMENT` | no (`development`) | `production` renders logs as JSON; anything else renders the console format |

- Names are case-insensitive, and unknown variables are ignored.
- A local `.env` file, searched upward from the working directory, is loaded when present and
  never overrides a variable that is already set. Deployments inject the environment directly.
- **A missing or invalid variable stops the process at startup** with a message that names each
  missing variable, on standard error, with exit status 1. A lake root that is silently wrong
  is the one misconfiguration that could write in the wrong place, so nothing runs without all
  three.

The roots are plain configuration, not constants, so tests and one-off runs can point Sluice at
scratch directories.

## Logging

`sluice.logging_config` provides `get_logger(name)` and `configure_logging(log_level,
environment)`, built on structlog.

- **Tracebacks never show local variables, in any code path.** structlog's default traceback
  formatter prints each frame's locals, which would put row values and file contents into logs
  that ship to Loki. `get_logger` applies safe defaults the first time it is used in a process
  that has not configured logging, so the guarantee does not depend on every entry point
  remembering to call `configure_logging`.
- **The safe defaults change nothing else.** Only the traceback rendering differs from
  structlog's own defaults, and colour follows structlog's usual rule (`NO_COLOR`,
  `FORCE_COLOR`, otherwise whether output is a terminal). A container therefore logs plain
  text, and the Grafana rules that match event names in that text keep matching.
- **`configure_logging`** takes an optional stream to write to (standard output by default),
  sets the level, adds a UTC ISO timestamp and the level to each line,
  merges context variables (which is how every line of a run carries its `run_id`), and renders
  JSON when the environment is `production` and the console format otherwise.

Event names are fixed strings chosen by the component that logs them; the runner design lists
the run's events.

## Decisions & Alternatives

| Decision | Chosen | Alternatives Considered | Rationale |
|---|---|---|---|
| One settings object | One class with all three roots | A settings class per layer | One process builds both layers, so every root is always needed. |
| Variable names | Unprefixed `BRONZE_ROOT`, `SILVER_ROOT`, `GOLD_ROOT` | A `SLUICE_` prefix | These name the lake's layers, which outlive any one program that reads them; the host already defines them. |
| Missing configuration | Stop at startup with a named list | Fail at first use | A run that fails half-way because the gold root is unset has already rewritten silver. |
| Traceback safety | Safe defaults applied by `get_logger` on first use | Rely on each entry point to configure logging | A missed call fails open and silently. |
| Log format | structlog's console format by default, JSON on request | JSON always | The alert rules match event names as text and work on either; the console format is readable when a run is started by hand. |

## References

- `src/sluice/config.py`, `src/sluice/logging_config.py`
- HLD: *Logs never carry row values or local variables*
