# High-Level Design: Sluice

## Problem

One person's raw Whoop and Garmin data lands as files in a local lake: every response each
vendor returned, captured as-is by WearStream. That raw record is complete but not usable. The
same night appears in many captures, vendors restate history, timestamps are UTC while the
questions are about local days, and two devices describe the same body differently. Answering
"how did I sleep, recover and train" needs typed, deduplicated tables and day-level marts, kept
current without anyone tending them.

## Approach

Sluice is one self-scheduling container that turns the raw layer of the lake into the two
derived ones, once a day:

- **Bronze**: raw source responses, immutable and append-only, written by **WearStream**
  (`chainringlabs/wearstream`). Sluice only reads it. It is the only source of truth.
- **Silver**: typed, deduplicated Parquet tables, one family per subject (sleep, workouts,
  recovery, strain, daily activity, body, fitness), built from bronze with DuckDB.
- **Gold**: analysis marts built from silver (a daily wellness table: one row per local day).

Every run rebuilds every table in full, then runs every data-quality check, and writes a
structured log of what it did. There is no orchestrator, no database and no UI: the Parquet
files are the product, and the log is the record of how they were made.

## Target Users

A single person who owns the data, runs the host and reads the tables through Grafana
dashboards and ad hoc DuckDB queries. Sluice encodes that person's devices, dates and
questions directly.

## Goals

- Silver and gold can be deleted and regenerated from bronze by one run, at any time.
- Silver carries everything bronze holds that a table models, including data a source synced
  or restated after the fact.
- A broken table, a failed run and a run that never happened each page, without anyone
  looking at a dashboard.
- The log alone answers what ran, when, how long it took, how many rows each table has and
  which check failed with what numbers.
- Operating it is one container with three mounts and no secrets.

## Non-Goals

- Capturing from any source. Capture, credentials and bronze-level checks belong to WearStream.
- A reusable product. No configuration, plugin points or packaging for other people's data.
- An orchestrator, a metadata store or a web UI.
- A transactional database for lake data.
- Run or check history kept beyond the log store's retention.
- Location, glucose or weather processing.
- Multi-user support.

## Tenets

Ordered. The higher tenet wins a conflict.

- **Completeness over economy.** When keeping more of what bronze holds (rows, restatements,
  columns a table models) and a smaller or cheaper table pull in opposite directions, keep the
  more complete table.
- **Rebuild over repair.** When a table could be kept current incrementally or rebuilt whole,
  rebuild it whole. A derived file is never patched in place.
- **Derive, don't remember.** When a behaviour could read state Sluice saved earlier or work
  the answer out from the lake's files and the clock, work it out. Sluice keeps no state of
  its own.
- **Personal over general.** When a choice is between encoding this person's devices, dates
  and questions directly and making them configurable, encode them directly.
- **Shared helpers, table-specific overrides.** Put reading, dedup, writing and check
  behaviour in the shared helpers and have each table use them. Add table-specific logic only
  where that table's data demands it, and write down why in the table's design doc.

## System Design

```mermaid
flowchart LR
  WS["WearStream (external)<br/>whoop, garmin"]
  WS -- BRONZE_ROOT files --> Silver
  subgraph Sluice["sluice container (one daily run)"]
    Runner[runner<br/>schedule, supervise, log]
    Silver[silver<br/>DuckDB → Parquet]
    Gold[gold<br/>marts]
    Checks[checks]
    Runner --> Silver --> Gold --> Checks
  end
  Silver -- SILVER_ROOT files --> Gold
  Gold -- GOLD_ROOT files --> Grafana[Grafana<br/>DuckDB datasource]
  Runner -- structured log --> Loki[Loki → Grafana alerts → Slack]
```

One Python package, `sluice`, in one image. The layers are its structure, not separate
deployables.

| Component | Design | Role |
|---|---|---|
| Lake helpers | `docs/intent/core/silver/` | DuckDB connection, sidecar-safe bronze reading, the dedup-to-latest idiom, and the atomic Parquet writer with its protected-root guard |
| Check helpers | `docs/intent/core/checks/` | The check result type, the wrapper that turns a failing ERROR check into a page, and the table-freshness check |
| Runtime | `docs/intent/core/runtime/` | Settings (the three lake roots) and the shared logger with its no-locals guarantee |
| Silver | `docs/intent/silver/` | Typed, deduplicated Parquet projections of bronze, one table family per child doc, with their checks |
| Gold | `docs/intent/gold/` | Analysis marts built from silver, with their checks |
| Runner | `docs/intent/runner/` | The table and check registry, the run sequence, supervision, the daily schedule, the log events, the alert rules that read them, and the comparison of two roots |
| Delivery | `docs/intent/delivery/` | The image, CI, supply-chain checks and the reference deployment |

Silver and gold depend on the helpers, never the reverse. The runner depends on silver and
gold only through what they register: a table (name, upstream tables, output path, build
function) or a check (name, table, severity, function). A change to a helper contract is
therefore a cross-segment change that cascades to every table relying on it.

## Key Design Decisions

- **No orchestrator: one container runs one command.** The workload is about a dozen
  whole-table rebuilds a day with a fixed order, no partitions, no backfills and no
  incremental state. A self-scheduling process that builds the tables in dependency order and
  logs each step covers it. An orchestrator (Dagster, which ran these tables before Sluice
  existed) brings a daemon, a webserver, a metadata database and a version-coupled protocol
  between them, all to schedule that dozen queries. The options and the weighing are in
  `docs/decisions/no-orchestrator.md`.
- **One daily run, in dependency order, at 07:05 UTC.** Tables build one at a time, each
  after the tables it reads; every check runs after the builds, whatever their outcome, so a
  table whose build failed still gets its freshness check. The time is after the day's
  WearStream captures have landed and off the top of the hour, when the shared host runs its
  own jobs. A run started by hand can rebuild chosen tables and everything downstream of them
  (after a WearStream backfill, for example).
- **The scheduler is a plain loop, and it catches up.** The container's process waits until
  the next run time, runs, and repeats; no scheduler library. Started after the day's run
  time with no run completed since, it runs at once, so a reboot or redeploy across the run
  time does not cost a day. It learns this from the modification time of the last file a
  successful run writes, not from saved state.
- **Each run is a supervised child process with a 30-minute limit.** The parent kills a run
  that exceeds the limit and reports any run that failed, crashed or timed out, so a run that
  dies without logging is still reported. A rebuild normally takes minutes.
- **Bronze is an external, read-only input.** WearStream owns Whoop and Garmin capture end to
  end and writes `whoop/` and `garmin/` under `BRONZE_ROOT`, which Sluice mounts read-only.
  - **The bronze layout is a read contract owned by WearStream:**
    `{source}/{collection}/dt=YYYY-MM-DD/` folders holding payload files named with a 13-digit
    fetch time, each beside a `.meta.json` sidecar, at `schema_version` `v1`. Sluice's readers
    depend on exactly this. A layout change is a WearStream release first, then a Sluice
    change before Sluice can rely on it.
  - **Sluice never waits on WearStream.** It runs on its own clock over whatever bronze holds
    then. A capture that lands after the run is picked up the next day.
- **Silver reads bronze as re-captured UTC fetch-slices.**
  - **Partitions are UTC fetch-slices, not local days.** A `dt=` folder is the fetch window
    `[day 00:00Z, next day 00:00Z)`. Local-day semantics ("day", "night") are applied in
    silver at read time over the payload's own timestamps, never inferred from the folder name.
  - **The same record may appear in many captures.** Sources sync late and restate history,
    so bronze holds every capture that differed from the one before. Silver resolves them by
    taking the latest capture per logical key, and tolerates a record appearing in several
    folders.
- **There is no database.** Silver and gold are Parquet files written through DuckDB, fully
  overwritten each run by a write to a temporary file that is renamed into place, so a reader
  never sees a half-written table and concurrent runs cannot corrupt one. The rejected
  alternative, parsed rows in a database with incremental upserts, needs a database to run,
  migrate and pool, and an incremental store drifts from bronze in ways a full rebuild can't.
- **A layer never writes under the layer below it.** Bronze is never modified, and gold never
  writes under silver. The writer refuses any destination inside its protected root. Because
  one container builds both derived layers, silver is mounted writable while gold builds; the
  guard in code, not the mount, is what enforces the rule there. Two containers with
  read-only mounts between them were rejected as a second image and deployment to maintain
  for a rule the writer already enforces.
- **Failures page through Loki and Grafana to Slack.** Sluice has no alerting of its own:
  page-worthy conditions are distinct structured log lines, and Grafana rules on those lines
  route to Slack. The Slack credential lives only in Grafana. The signals are:
  - `asset_check_failed`, from any failing ERROR check or any check that raises;
  - `sluice_run_failed`, from the supervising parent, for a run that failed, crashed or
    timed out;
  - **silence**: no `sluice_run_finished` line in 26 hours. This rule is evaluated outside the
    container and treats missing data and query errors as alerting, because a run that never
    starts logs nothing and a broken log path must not read as health.

  WARN-level check failures are logged and do not page.
- **The log is the only run history.** Every run logs its start, each table built (with row
  count and duration), each table failed or skipped, every check result including passes, and
  its finish, all carrying one run id. Nothing else records runs, so exception tracebacks are
  logged too.
- **Logs never carry row values or local variables.** Logs ship to Loki, which keeps them for
  weeks and is readable by anything with Grafana access. Checks report counts and aggregates
  only, and the shared logger renders tracebacks without local variables in every code path,
  whether or not that path configures logging explicitly. Sluice holds no credentials.
- **Dependencies are pinned and few.** DuckDB, structlog and a settings library. DuckDB is
  pinned exactly, because a new version can change query results; its upgrades are deliberate,
  never merged automatically, and checked against the existing tables.
- **Nothing newer than seven days is installed, and nothing reaches `main` unchecked.** A
  compromised release is usually caught and pulled within days, so both the package resolver
  and the update bot refuse anything published in the last seven. `main` accepts changes only
  by pull request with the tests and a secret scan passing. Every image is built from the
  lock after vulnerability scans pass, then signed, with an SBOM and build provenance attested
  to the registry. The rejected alternative, updating to the newest release at once, trades a
  week of delay on fixes for exposure to every bad release on the day it ships.

## Success Metrics

Sluice is working when all of these hold, and broken when any does not:

- Every day has exactly one scheduled run that logs `sluice_run_finished` with status
  `succeeded`.
- Deleting `SILVER_ROOT` and `GOLD_ROOT` and starting one run restores every table.
- Stopping the container produces a page within 26 hours of the last finished run.
- A failing ERROR check produces a page within minutes of the run that found it.
- Any question about a past run inside the log store's retention can be answered from the
  log without opening the lake.

## References

- `docs/decisions/no-orchestrator.md`
- `docs/intent/`: the design tree
- `https://github.com/chainringlabs/wearstream`: Whoop and Garmin capture, the sole producer
  of `BRONZE_ROOT`
- `https://github.com/tgrecojr/grecohome-dagster`: the archived predecessor, where these
  tables were first built
