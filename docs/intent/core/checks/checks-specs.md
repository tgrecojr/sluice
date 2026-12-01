# Check helpers — EARS specs

Design: [checks-design.md](checks-design.md). Prefix `CORE-CHECKS`. Facets: `RESULT` (the check
result), `ALERT` (`alerting_check`), `TABLE` (table freshness).

## The check result

- [x] **CORE-CHECKS-RESULT-001**: A `CheckResult` shall carry `passed` (a boolean), `severity` (`ERROR` or `WARN`) and `metadata` (a mapping of names to numbers, booleans or strings, empty by default).

## Alerting

- [x] **CORE-CHECKS-ALERT-001**: When a check wrapped by `alerting_check` returns a failing result at ERROR severity, the system shall log one `asset_check_failed` line at ERROR level with the check name and asset; a passing or WARN result shall log nothing.
- [x] **CORE-CHECKS-ALERT-002**: If logging the `asset_check_failed` line fails, then `alerting_check` shall swallow the error and return the check's result unchanged.
- [x] **CORE-CHECKS-ALERT-004**: If a check wrapped by `alerting_check` raises, then the system shall log one `asset_check_failed` line at ERROR level with the check name and asset, and re-raise the exception.

## Table freshness

- [x] **CORE-CHECKS-TABLE-001**: When a check built by `table_freshness_check(table, path_fn)` runs, it shall be named `<table>_freshness`, pass when the Parquet at `path_fn()` was last modified at most 36 hours earlier, and otherwise fail, at ERROR severity in both cases, reporting the age and the limit.
- [x] **CORE-CHECKS-TABLE-002**: If the Parquet at `path_fn()` doesn't exist, then a check built by `table_freshness_check` shall fail at ERROR severity.
- [x] **CORE-CHECKS-TABLE-003**: The system shall wrap every check built by `table_freshness_check` in `alerting_check`.
