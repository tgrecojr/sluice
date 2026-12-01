# Runner — EARS specs

Design: [runner-design.md](runner-design.md). Prefix `RUNNER`. Facets: `REG` (the registry),
`RUN` (the run sequence and selection), `SUP` (supervision), `SCHED` (the daily schedule),
`LOG` (log events), `CMD` (exit statuses, `healthcheck`, `version`), `COMPARE`.

The alert rules that read these log events are specified with the reference deployment
(`DELIVERY-DEPLOY`), because the rule definitions are files that ship from there.

## Registry

- [x] **RUNNER-REG-001**: The registry shall hold, for each table, its name, its layer (`silver` or `gold`), the names of its upstream tables, a function returning its Parquet path and a function that builds it; and for each check, its name, the table it belongs to and a function returning a `CheckResult`.
- [x] **RUNNER-REG-002**: Every registered check's function shall be wrapped in `alerting_check` with the check's name and, as the asset, the name of the table it belongs to; the registry shall refuse anything that was not defined as a check.
- [x] **RUNNER-REG-003**: If two registered tables share a name, or two registered checks share a name, then registry validation shall fail.
- [x] **RUNNER-REG-004**: If a table declares an upstream that is not a registered table, or the upstream declarations form a cycle, then registry validation shall fail.
- [x] **RUNNER-REG-005**: If a silver table declares a gold table as upstream, then registry validation shall fail.
- [x] **RUNNER-REG-006**: If a check belongs to a table that is not registered, then registry validation shall fail.
- [x] **RUNNER-REG-007**: If a registered table has no registered check named `<table>_freshness`, then registry validation shall fail.
- [x] **RUNNER-REG-008**: When `sluice schedule`, `sluice run` or `sluice checks` starts, the system shall validate the registry before building or checking anything, and if validation fails shall name every violation on standard error and exit with status 2.
- [x] **RUNNER-REG-009**: The registry shall contain exactly these tables, in this registration order, with these layers and upstreams: `silver_sleep_garmin`, `silver_sleep_whoop` (silver, none); `silver_sleep` (silver; `silver_sleep_garmin`, `silver_sleep_whoop`); `silver_workouts`, `silver_workout_splits`, `silver_workout_samples`, `silver_workout_sensors`, `silver_whoop_workouts`, `silver_recovery`, `silver_strain`, `silver_daily`, `silver_body`, `silver_fitness` (silver, none); `gold_daily_wellness` (gold; `silver_sleep`, `silver_recovery`, `silver_workouts`, `silver_strain`, `silver_daily`, `silver_body`, `silver_whoop_workouts`).

## Run sequence and selection

- [x] **RUNNER-RUN-001**: When `sluice run` is invoked without `--only`, the system shall select every registered table and every registered check.
- [x] **RUNNER-RUN-002**: When `sluice run --only` names one or more registered tables, the system shall select those tables, every table that declares one of them as upstream directly or through other tables, and the checks belonging to the selected tables.
- [x] **RUNNER-RUN-003**: If `sluice run --only` names a table that is not registered, then the system shall build and check nothing and exit with status 2.
- [x] **RUNNER-RUN-004**: When `sluice checks` is invoked, the system shall select every registered check and no table.
- [x] **RUNNER-RUN-005**: While building the selected tables, the system shall build one table at a time, each only after every selected table it declares as upstream has been built, failed or skipped, and among tables that are ready shall take them in registration order.
- [x] **RUNNER-RUN-006**: If a table's build function raises, then the system shall mark that table failed and continue with the remaining selected tables.
- [x] **RUNNER-RUN-007**: If a selected table declares as upstream a table of its own layer that failed or was skipped in the same run, then the system shall skip it without calling its build function.
- [x] **RUNNER-RUN-008**: The system shall build a selected gold table whose silver upstream failed or was skipped in the same run.
- [x] **RUNNER-RUN-009**: When the build phase ends, the system shall run every selected check, in registration order, whatever the outcome of any build.
- [x] **RUNNER-RUN-010**: If a check raises, then the system shall record it as raised and continue with the remaining selected checks.
- [x] **RUNNER-RUN-011**: When both phases end, the run's status shall be `failed` if any table failed or was skipped or any check raised, and `succeeded` otherwise; a check that returns a failing result shall not change the status.

## Supervision

- [x] **RUNNER-SUP-001**: The system shall execute the work of `sluice run`, of `sluice checks` and of each run started by `sluice schedule` in a child process of the invoking process.
- [x] **RUNNER-SUP-002**: If the child process has run for more than 30 minutes, then the supervising process shall send it a termination signal, and shall kill it if it has not exited 10 seconds later.
- [x] **RUNNER-SUP-003**: When the child process completes a run whose status is `succeeded`, it shall exit with status 0; when the status is `failed` because a table failed or was skipped, with status 10; and when it is `failed` only because a check raised, with status 11.
- [x] **RUNNER-SUP-004**: If the child process exits with a non-zero status, is ended for exceeding the time limit, or is ended by a signal the supervising process did not send, then the supervising process shall log one `sluice_run_failed` line at ERROR level with `exit_code` and a `reason` of `table_failed` (status 10), `check_raised` (status 11), `timeout` (the time limit) or `crashed` (anything else).
- [x] **RUNNER-SUP-005**: When the supervising process receives SIGTERM or SIGINT while a child process is running, it shall end the child as for the time limit, log one `sluice_run_interrupted` line at WARNING level, log no `sluice_run_failed` line, and exit.
- [x] **RUNNER-SUP-006**: The supervising process shall choose the run id and pass it to the child process, so that the lines both log for one run carry the same `run_id`.
- [x] **RUNNER-SUP-007**: When `sluice run` or `sluice checks` ends, the process shall exit with status 0 if the run succeeded and status 1 if it failed, timed out, crashed or was interrupted.

## Schedule

- [x] **RUNNER-SCHED-001**: While `sluice schedule` is running, the system shall start one full run, with trigger `schedule`, at 07:05 UTC each day.
- [x] **RUNNER-SCHED-002**: When `sluice schedule` starts, if the Parquet of the last gold table in build order does not exist or was last modified before the most recent 07:05 UTC that has already passed, the system shall start one full run immediately, with trigger `catch_up`.
- [x] **RUNNER-SCHED-003**: While a run started by `sluice schedule` is in progress, `sluice schedule` shall not start another.
- [x] **RUNNER-SCHED-004**: If a run started by `sluice schedule` fails, times out or crashes, then `sluice schedule` shall keep running, shall not retry the run, and shall wait for the next 07:05 UTC.
- [x] **RUNNER-SCHED-005**: While waiting for a run time, `sluice schedule` shall sleep for no more than 60 seconds at a time and decide whether the run time has arrived by reading the wall clock after each sleep.
- [x] **RUNNER-SCHED-006**: When `sluice schedule` starts, and after each run it starts has ended, it shall log one `sluice_scheduler_waiting` line at INFO level with `next_run_at`, the next run time in UTC.
- [x] **RUNNER-SCHED-007**: When `sluice schedule` receives SIGTERM or SIGINT while no run is in progress, it shall exit with status 0.

## Log events

- [x] **RUNNER-LOG-001**: The system shall attach to every line logged during a run a `run_id` made of the run's UTC start time as `YYYYMMDDTHHMMSSZ`, a hyphen and four random lowercase hexadecimal characters.
- [x] **RUNNER-LOG-002**: When a run starts, the system shall log one `sluice_run_started` line at INFO level with `trigger` (`schedule`, `catch_up` or `manual`), `command` (`run` or `checks`), `selection` (the selected table names, or `all` when every table is selected) and `version` (the image's git SHA, or `unknown`).
- [x] **RUNNER-LOG-003**: When a table's build function returns, the system shall log one `sluice_table_built` line at INFO level with `layer`, `table`, `duration_s` and every field of the build result.
- [x] **RUNNER-LOG-004**: If a table's build function raises, then the system shall log one `sluice_table_failed` line at ERROR level with `layer`, `table`, `duration_s`, `error_type` (the exception's class name) and the exception's traceback.
- [x] **RUNNER-LOG-005**: When a table is skipped, the system shall log one `sluice_table_skipped` line at WARNING level with `layer`, `table` and `upstream`, the name of the failed or skipped upstream table that caused it.
- [x] **RUNNER-LOG-006**: When a check returns a result, the system shall log one `sluice_check_result` line with `layer`, `table`, `check`, `passed`, `severity`, `duration_s` and `metadata`, at INFO level when the result passed and at WARNING level when it did not.
- [x] **RUNNER-LOG-007**: If a check raises, then the system shall log one `sluice_check_raised` line at ERROR level with `layer`, `table`, `check`, `duration_s`, `error_type` and the exception's traceback.
- [x] **RUNNER-LOG-008**: When the child process completes both phases, it shall log one `sluice_run_finished` line at INFO level with `status`, `trigger`, `command`, `duration_s`, `tables_built`, `tables_failed`, `tables_skipped`, `checks_passed`, `checks_warned` (failing WARN results), `checks_failed` (failing ERROR results) and `checks_raised`.
- [x] **RUNNER-LOG-009**: While a run is in progress, the system shall attach the run's `trigger` to every line the child process logs and to every line the supervising process logs about that run.
- [x] **RUNNER-LOG-010**: When `sluice run`, `sluice checks` or the child process of either is running with a standard output that is not the standard output of the container's main process, the system shall write each log line both to its own standard output and, appended, to the main process's standard output.
- [x] **RUNNER-LOG-011**: If the main process's standard output does not exist or cannot be opened for writing, then the system shall log to its own standard output only and continue.

## Commands

- [x] **RUNNER-CMD-001**: When `sluice healthcheck` is invoked, the system shall exit with status 0 if `BRONZE_ROOT` is an existing readable directory and `SILVER_ROOT` and `GOLD_ROOT` are existing writable directories, and otherwise shall name each unusable root on standard error and exit with status 1.
- [x] **RUNNER-CMD-002**: When `sluice version` is invoked, the system shall print the package version and the value of the `SLUICE_GIT_SHA` environment variable, or `unknown` when it is unset or empty.
- [x] **RUNNER-CMD-003**: If `sluice` is invoked with an unknown command or invalid arguments, then the system shall print a usage message on standard error and exit with status 2.

## Comparing two roots

- [x] **RUNNER-COMPARE-001**: When `sluice compare <left> <right>` is invoked, the system shall, for every relative path of a `.parquet` file found under either directory, report whether the file exists on both sides, whether the two schemas are equal in column names, order and types, whether the row counts are equal, and how many rows appear on one side only when rows are compared whole and duplicates are counted.
- [x] **RUNNER-COMPARE-002**: When `sluice compare` ends, the system shall exit with status 0 if every file exists on both sides with equal schemas, equal row counts and no row on one side only, and with status 1 otherwise.
- [x] **RUNNER-COMPARE-003**: The system shall not create, modify or delete any file under either directory given to `sluice compare`.
- [x] **RUNNER-COMPARE-004**: If either directory given to `sluice compare` does not exist, then the system shall name it on standard error and exit with status 2.
