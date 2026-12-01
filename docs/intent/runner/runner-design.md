---
parent: high-level-design
prefix: RUNNER
---

# Runner

## Context and Design Philosophy

The runner is everything between "the container started" and "the tables are rebuilt and
checked": it knows which tables and checks exist, builds and checks them in order once a day,
supervises each run, and writes the log that is Sluice's only record of what happened.

It replaces what an orchestrator would provide (HLD: *No orchestrator*,
`docs/decisions/no-orchestrator.md`), so its guarantees are stated here rather than inherited
from a platform: ordering, isolation between tables, a time limit, catch-up after downtime,
and a log complete enough to reconstruct any run.

Three principles shape it:

- **The runner knows tables and checks only through the registry.** It never imports a
  transform or reads a column. Adding a table is registering it.
- **A problem in one table costs that table, not the run.** Everything that can still be built
  and checked is.
- **The runner keeps no state.** What it needs to know about the past, it reads from the lake's
  files and the clock (*Derive, don't remember*).

## Registry

Silver and gold register two kinds of thing.

**A table:**

| Field | Meaning |
|---|---|
| `name` | Unique, for example `silver_sleep` |
| `layer` | `silver` or `gold` |
| `upstream` | Names of the registered tables it reads. Empty for a table that reads bronze only |
| `path` | A function returning the table's Parquet path, evaluated when needed so the configured root applies |
| `build` | A function that rebuilds the table and returns its **build result**: `rows`, `path`, and `bronze_files` for a table that reads bronze |

**A check:** a `name`, the `table` it belongs to, and a function returning a `CheckResult`
([check helpers](../core/checks/checks-design.md)). A check can only be defined through the
helper that wraps it in `alerting_check`, and the registry accepts nothing else, so every
registered check pages on an ERROR failure.

The registry is validated once, when the process starts, and a violation stops the process
before anything is built:

- table names and check names are each unique;
- every upstream names a registered table, and the upstream graph has no cycle;
- a gold table's upstreams are silver or gold; a silver table's upstreams are silver;
- every check's table is registered;
- **every table has a check named `<table>_freshness`**. A table that could stop being rebuilt
  without anything noticing cannot be registered.

## Commands

| Command | Does |
|---|---|
| `sluice schedule` | The container's process: one full run each day at 07:05 UTC |
| `sluice run` | One full run now: every table, then every check |
| `sluice run --only <table>...` | Builds the named tables and every table downstream of them, then runs the checks of the tables it built |
| `sluice checks` | Runs every check and builds nothing |
| `sluice compare <left> <right>` | Compares two layer roots file by file |
| `sluice healthcheck` | Exits 0 when the three lake roots are usable; the container's health probe |
| `sluice version` | Prints the package version and the image's git SHA |

A table name that is not registered is a usage error: nothing runs and the exit status is 2.

Exit status: `0` the run succeeded (or the comparison matched, or the roots are usable); `1`
the run failed (or the comparison differed, or a root is unusable); `2` a usage error or an
invalid registry. A missing lake root stops the process with status 1 before any command runs
([runtime](../core/runtime/runtime-design.md)).

## Run sequence

A run has two phases and one outcome.

**Build phase.** The selected tables are built one at a time, each after every table it lists
as upstream. Among tables whose upstreams are satisfied, registration order decides, so the
order is the same every run. For each table the runner calls `build`, then logs the result.

- A table whose `build` raises is **failed**. Its previous Parquet is still in place, because
  the writer replaces a table only after the new file is complete.
- **A failed table skips the tables downstream of it in the same layer.** `silver_sleep` is not
  rebuilt when one of its source tables failed, so the previous unified table stands rather
  than a join of one fresh half and one stale half.
- **A failed table does not skip a table in the layer above.** Gold is built from whatever
  silver is on disk, including the previous version of a table that failed today
  ([gold design](../gold/gold-design.md): *A failed silver build does not skip a mart*).
- A table unrelated to the failure is built as usual.

**Check phase.** Every selected check runs, in registration order, whatever happened in the
build phase. A table whose build failed or was skipped still gets all its checks, including
freshness. A check that raises is recorded as raised and the remaining checks still run.

**Outcome.** The run **failed** if any table failed or was skipped, or any check raised.
Otherwise it **succeeded**. A check that returns a failing result does not fail the run: it is
reported on its own lines, and an ERROR one pages through `asset_check_failed`.

## Supervision

`sluice run`, `sluice checks` and each scheduled run execute the work in a **child process**,
with the invoking process as its supervisor.

- **Time limit: 30 minutes** of wall-clock time. A full run normally takes minutes. A child
  that exceeds the limit is terminated, then killed if it has not exited 10 seconds later.
- **The supervisor reports the failure.** When the child exits non-zero, is ended for exceeding
  the limit, or dies from a signal, the supervisor logs one `sluice_run_failed` line with the
  reason. A child that dies without logging anything (out of memory, for example) is therefore
  still reported.
- **A stop request is not a failure.** When the supervisor is asked to stop (the container is
  being stopped or redeployed), it ends the child, logs `sluice_run_interrupted` at WARNING and
  exits. Nothing pages: the catch-up rule reruns the work when the container starts again, and
  a redeploy that happens to land during a run should not wake anyone.
- The child inherits the run id, so supervisor and child lines for one run share it.
- The child tells the supervisor why it failed through its exit status: one value for a table
  that failed or was skipped, another for a run where only a check raised.

Because every table is written to a uniquely named temporary file and renamed into place, a run
ended at any moment leaves each table either as it was or completely rebuilt, and a run started
by hand while another is in progress cannot corrupt a table: the last complete write wins.

## Schedule

`sluice schedule` is a loop: work out the next run time, wait for it, perform a full run,
repeat.

- **One run a day at 07:05 UTC.** After WearStream's daily Garmin capture (05:30 UTC) and
  hourly Whoop captures, and off the top of the hour, when the shared host runs its own jobs.
- **Runs never overlap.** The loop performs one run at a time, and the 30-minute limit is far
  shorter than a day.
- **Catch-up on start.** On starting, the scheduler finds the most recent scheduled time that
  has already passed. If the last gold table in build order was last written before that time,
  or does not exist, it performs a run at once. A host that was down across 07:05, or a
  redeploy that interrupted the run, costs nothing. The last gold table is the marker because
  it is the last file a successful run writes.
- **A failed run does not stop the schedule.** The loop logs the failure and waits for the next
  run time. It does not retry: a rebuild that failed on today's bronze will usually fail again
  minutes later, the failure has already paged, and the fix is a person's.
- **Waiting reads the clock.** The loop sleeps in short intervals and compares the wall clock
  each time, so a suspended host or an adjusted clock cannot make it miss or double a run.
- There is no enable step and no saved schedule state. Running the container is running the
  schedule.

## Log events

Every line goes through the shared logger ([runtime](../core/runtime/runtime-design.md)).
Event names are fixed; alert rules and dashboards match on them. Every line logged during a
run carries `run_id` (a UTC timestamp and a short random suffix, for example
`20261201T070500Z-a1b2`) and the run's `trigger`, so any single line says whether it came from
the schedule or from a run started by hand.

| Event | Level | When | Fields |
|---|---|---|---|
| `sluice_scheduler_waiting` | INFO | The scheduler starts, and after each run | `next_run_at` |
| `sluice_run_started` | INFO | A run begins | `trigger` (`schedule`, `catch_up`, `manual`), `command`, `selection` (table names, or `all`), `version` |
| `sluice_table_built` | INFO | A table's Parquet was written | `layer`, `table`, `duration_s`, and the build result: `rows`, `path`, `bronze_files` when present |
| `sluice_table_failed` | ERROR | A table's build raised | `layer`, `table`, `duration_s`, `error_type`, and the traceback |
| `sluice_table_skipped` | WARNING | A same-layer upstream failed | `layer`, `table`, `upstream` |
| `sluice_check_result` | INFO when passed, WARNING when not | A check returned a result | `layer`, `table`, `check`, `passed`, `severity`, `duration_s`, `metadata` |
| `sluice_check_raised` | ERROR | A check raised | `layer`, `table`, `check`, `duration_s`, `error_type`, and the traceback |
| `asset_check_failed` | ERROR | A failing ERROR check, or a check that raised (logged by `alerting_check`) | `check`, `asset` |
| `sluice_run_finished` | INFO | The child completes both phases | `status` (`succeeded`, `failed`), `trigger`, `command`, `duration_s`, `tables_built`, `tables_failed`, `tables_skipped`, `checks_passed`, `checks_warned`, `checks_failed`, `checks_raised` |
| `sluice_run_failed` | ERROR | The supervisor sees a failed, crashed or timed-out run | `reason` (`table_failed`, `check_raised`, `timeout`, `crashed`), `exit_code` |
| `sluice_run_interrupted` | WARNING | The supervisor was asked to stop during a run | none beyond `run_id` |

- **A run started by hand is in the container's log too.** `docker exec sluice sluice run`
  writes to the terminal that started it, which the log store never sees. So a command whose
  standard output is not the container's main process's writes each line to both. Its lines
  carry trigger `manual`. A failure in a hand-started run therefore pages like any other, and
  the run leaves the same history. Where the main process's output cannot be opened (outside a
  container, for example) the command logs to its own output alone.
- **`sluice_check_result` is the check history.** It is logged for every check in every run,
  passes and WARN failures included. A WARN failure is visible here and nowhere else.
- `checks_warned` counts failing WARN results and `checks_failed` failing ERROR results.
- **`error_type` is the exception's class name.** The message appears only inside the
  traceback, which the shared logger renders without local variables.
- **Tracebacks are logged** because nothing else stores them.
- `sluice_table_built` carries `rows` every day, so a table that suddenly shrinks is visible
  in the log without opening the lake.

## Alert rules

The runner emits signals; Grafana turns them into pages (HLD: *Failures page through Loki and
Grafana to Slack*). The rules are provisioned on the host, and their reference definitions
ship with this repository ([delivery](../delivery/delivery-design.md)).

| Rule | Fires when | For |
|---|---|---|
| Sluice check failing | any `asset_check_failed` line | 10 minutes |
| Sluice run failing | any `sluice_run_failed` line | immediately |
| Sluice did not run | no `sluice_run_finished` line with trigger `schedule` or `catch_up` in the last 26 hours | 15 minutes |

**"Sluice did not run" is the one alert that cannot depend on Sluice.** A container that is
stopped, cannot start, or hangs before its first log line emits nothing, so only the absence of
a line can report it.

- It counts `sluice_run_finished` lines of either status. A run that completed and failed has
  already paged through "Sluice run failing".
- **It counts only runs the scheduler started.** A run or a checks pass started by hand also
  logs `sluice_run_finished`; counting those would let a hand run hide a scheduler that has
  stopped.
- **Missing data and query errors both count as alerting.** A query over a stream with no
  matching lines returns nothing rather than zero, and a log store that is down returns an
  error; neither may read as health.
- 26 hours is one day plus room for a slow run and a late catch-up. The 15-minute hold keeps a
  brief log-store error, or the minutes a catch-up run takes after a start, from paging.
- **The rules read JSON.** They parse each line and match the `event` field, so the deployed
  container logs in the JSON format (`ENVIRONMENT=production`).
- Its working is proved on the host, by stopping the container and receiving the page.
- **It fires once on a first deployment, and that is expected.** If the tables are already
  current when Sluice first starts (another system built them that day), no catch-up run is
  needed, so no scheduler-started run exists until the next 07:05 UTC. The rule sees none and
  fires after its hold, for up to a day. Silence it until the first scheduled run has
  finished. It cannot recur afterwards: from then on a scheduled run is always inside the
  26-hour window, and a container that was down long enough to leave the window finds stale
  tables on start and catches up.

## Comparing two roots

`sluice compare <left> <right>` reads two directory trees of Parquet files and reports, for each
relative path found on either side:

- whether the file exists on both sides;
- whether the schemas are equal: column names, order and types;
- whether the row counts are equal;
- whether any row is on one side only (rows compared as whole rows, with duplicates counted).

It writes one line per file and a summary, changes nothing, and exits 0 only when every file
matches. It is how a DuckDB upgrade or a refactor of a transform is shown to leave the tables
unchanged: build to a scratch root and compare against the live one.

## Decisions & Alternatives

| Decision | Chosen | Alternatives Considered | Rationale |
|---|---|---|---|
| How tables are known | A registry validated at start | The runner importing each table module and calling it in a fixed list | A hand-kept list is the kind that a new table is forgotten from. Validation turns a missing upstream, a duplicate name or a table without a freshness check into a startup error. |
| Freshness requirement | The registry refuses a table with no `<table>_freshness` check | Leave it to each table's specs; add the check automatically | A table without one can go stale silently. Refusing is one rule in one place; adding it automatically would hide a check that each table's design lists by name. |
| Failed upstream, same layer | Skip the downstream table | Build it anyway from the previous upstream | The only such case joins two halves of one night's data; a join of today's Whoop and yesterday's Garmin intermediate would be written with a fresh timestamp and look current. |
| Failed upstream, layer above | Build gold anyway | Skip gold when any silver table failed | One silver table's failure would freeze all seven dimensions of the mart. Each silver table on disk is a complete earlier version, and the failure has already paged. |
| Checks after failures | Always run every selected check | Skip the checks of a failed table | Freshness and structural checks are how a table that keeps failing is noticed on later days. |
| Failing check and run status | Does not fail the run | Any failing ERROR check fails the run | They are different facts with different pages. A run that built everything did its job; the table's content is what is wrong. |
| Isolation | One child process per run | One per table; everything in the supervising process | A single child gives the time limit and crash reporting. A process per table multiplies start-up cost for no added protection, since a failure is already caught per table. |
| Time limit | 30 minutes | None; per-table limits | A hung run must end and page. One limit for the run is enough when the whole run takes minutes. |
| Stop request during a run | Log a warning, do not page | Report it as a failed run | Redeploys are routine and can land at any time; catch-up reruns the work. Paging on them teaches the reader to ignore the alert. |
| Retry | None | Retry a failed table once | Builds read local files, so failures are deterministic. A retry delays the page and doubles the log. |
| Catch-up marker | Modification time of the last gold table | A state file recording the last successful run | The lake already holds the answer (*Derive, don't remember*), and a state file can disagree with the tables it describes. |
| Scheduling | A wait loop in the process | A scheduler library; host cron or a systemd timer | One fixed daily time needs no library. Keeping the loop in the process keeps the schedule, catch-up rule and limit beside the code and tests that depend on them (`docs/decisions/no-orchestrator.md`). |
| Check numbers in the log | One `metadata` mapping per result | Each number as its own top-level field | Check-specific names could collide with the event's own fields, and a fixed shape is simpler to query. |
| Hand-started runs | Mirrored into the container's log, marked `manual` on every line | Terminal only; a separate log file | A run nobody else can see leaves no history and cannot page. The container's own log is already collected, so nothing new needs shipping. |
| Silence alert | Absence of `sluice_run_finished` for 26 hours, evaluated in Grafana | A heartbeat file; a self-check inside Sluice | Anything inside the container shares its failure. |

## Open Questions & Future Decisions

### Deferred

1. **A dashboard of the run log.** Last run status and duration, rows per table over time and
   check results over time can all be drawn from the events above. Which panels are worth
   having is better decided after living with the log for a while.

## References

- `src/sluice/runner/` (`registry.py`, `run.py`, `supervise.py`, `schedule.py`, `compare.py`,
  `mirror.py`),
  `src/sluice/catalog.py` (the registry of every table and check), `src/sluice/cli.py`
- [Check helpers](../core/checks/checks-design.md), [runtime](../core/runtime/runtime-design.md)
- [Silver](../silver/silver-design.md), [gold](../gold/gold-design.md): what is registered
- `docs/decisions/no-orchestrator.md`
