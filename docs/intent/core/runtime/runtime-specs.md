# Runtime — EARS specs

Design: [runtime-design.md](runtime-design.md). Prefix `CORE-RUNTIME`. Facets: `CONFIG`
(`sluice.config`), `LOG` (`sluice.logging_config`).

## Settings

- [x] **CORE-RUNTIME-CONFIG-001**: The settings shall be read from the environment variables `BRONZE_ROOT`, `SILVER_ROOT` and `GOLD_ROOT`, each required, and `LOG_LEVEL` (default `INFO`) and `ENVIRONMENT` (default `development`), matching names without regard to case and ignoring any other variable.
- [x] **CORE-RUNTIME-CONFIG-002**: If a required setting is missing or a setting is invalid, then the system shall print to standard error a message naming each missing or invalid variable and exit with status 1.
- [x] **CORE-RUNTIME-CONFIG-003**: Where a `.env` file exists in the working directory or one of its parents, the system shall load it before reading the settings without replacing any variable that is already set.

## Logging

- [x] **CORE-RUNTIME-LOG-001**: When `get_logger` is called in a process where structlog has not been configured, the system shall configure structlog so that a logged exception's traceback contains no local variable values.
- [x] **CORE-RUNTIME-LOG-002**: When `get_logger` applies its safe defaults, the system shall keep every structlog default other than the traceback rendering, and shall emit no colour codes when standard output is not a terminal and `FORCE_COLOR` is unset.
- [x] **CORE-RUNTIME-LOG-003**: When `configure_logging` is called, the system shall drop lines below the given level, add the level and a UTC ISO-8601 timestamp to each line, merge context variables into each line, and render each line as JSON when the environment is `production` and in the console format otherwise.
- [x] **CORE-RUNTIME-LOG-004**: While logging is configured by `configure_logging` with the console format, a logged exception's traceback shall contain no local variable values.
