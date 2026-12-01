---
node: high-level-design
---

# Decision: no orchestrator

## Context

Sluice rebuilds about a dozen Parquet tables from a local lake once a day and checks them.
The tables have a fixed dependency order, every rebuild is a full overwrite, there are no
partitions or backfills, and one person operates the host. Something has to start the work,
order it, report failures and leave a record of what happened.

Data pipelines are usually run by an orchestrator, and these tables were first built under
one (self-hosted Dagster, in `grecohome-dagster`). A reader who knows that convention will
ask why Sluice has none. If the choice is wrong in one direction, a single person maintains
a platform larger than the workload it runs. If it is wrong in the other, failures go unseen
or history is unavailable when it is needed.

## Decision Elements

**Gates**

- **Open source and self-hosted** (inherited). The lake and everything that reads it run on
  one personally operated host. A hosted control plane is out.

**Weighted criteria**

- **Operating surface: major.** How many long-running services, data stores and
  version-coupled parts exist only to run the workload. Each is something to upgrade, monitor
  and recover.
- **Failure visibility: major.** Whether a broken table, a failed run and a run that never
  happened each reach a person without that person looking.
- **Fit to the workload: moderate.** Whether the tool's central features are ones this
  workload uses. Derives from the tenet *Rebuild over repair*: with whole-table rebuilds,
  partitioning, incremental state and backfill machinery have nothing to do.
- **State kept: moderate.** How much the system must remember between runs. Derives from the
  tenet *Derive, don't remember*.
- **Inspection and history: minor.** How easily a past run can be examined, and how far back.
- **Code owned: minor.** How much scheduling, supervision and reporting code lives in this
  repository and must be tested here.

## Options in the Domain

### A self-hosted orchestrator (Dagster)

Tables are declared as assets with dependencies and checks. A daemon evaluates schedules and
launches runs; a webserver shows lineage, run history, check history and logs, and offers a
button to rebuild any table; a database stores all of it indefinitely. Table code ships as
one or more images that the daemon talks to over gRPC. This is the mainstream answer and the
one the tables were first built with. Prefect, Airflow and Kestra have the same shape: a
scheduler service, a UI service and a metadata database.

- Open source and self-hosted: **passes**.
- Operating surface: **weak.** A daemon, a webserver and a database run permanently beside
  the table code, and the daemon and the table images must run matching versions.
- Failure visibility: **partial.** Failures are recorded and shown in the UI. The open-source
  edition does not push alerts, so paging still needs log lines and external rules, plus
  sensors to turn failed runs into log lines. A daemon that stops schedules nothing and says
  nothing.
- Fit to the workload: **weak.** Partitions, backfills, sensors, concurrency pools and
  multi-location lineage are unused by a dozen daily full rebuilds.
- State kept: **weak.** Run, event and schedule state live in a database that must be backed
  up, migrated and kept reachable from every image.
- Inspection and history: **strong.** A UI with indefinite run and check history and
  one-click rebuilds.
- Code owned: **strong.** Scheduling, ordering, supervision and history are the platform's.

Summary: the richest inspection and the least code owned, bought with three permanent
services and a version coupling.

### A plain runner in one self-scheduling container

A Python command builds the tables in dependency order, runs the checks, and logs each step
as a structured line. The container's process is a loop that waits for the daily run time
and executes the run in a supervised child process with a time limit. Paging is Grafana
rules over the log, including one on the absence of a finished run. On-demand rebuilds are
the same command run by hand.

- Open source and self-hosted: **passes**.
- Operating surface: **strong.** One container, three mounts, no ports, no database, no
  version coupled to anything else on the host.
- Failure visibility: **strong.** Failing checks and failed runs are log lines that page.
  The absence rule covers the container being stopped, hung or unable to start, and is
  evaluated outside the container.
- Fit to the workload: **strong.** It does what the workload needs and nothing else.
- State kept: **strong.** None. Catch-up after downtime is derived from a file's
  modification time.
- Inspection and history: **partial.** Everything about a run is in the log and queryable,
  but only for as long as the log store retains it, and there is no UI or rebuild button.
- Code owned: **weak.** Ordering, supervision, the schedule loop and the log vocabulary are
  written and tested here.

Summary: the smallest thing that runs the workload, at the cost of owning a few hundred
lines of runner and living with log-retention history.

### A plain runner started by a host timer

The same build-and-check command, but run to completion by a systemd timer (or cron) on the
host that starts a short-lived container each day. No scheduling code exists in the
repository.

- Open source and self-hosted: **passes**.
- Operating surface: **partial.** No long-running process, but the schedule, the missed-run
  policy and the run's time limit move into host configuration, split from the code they
  govern, and logs must be collected reliably from containers that exist for minutes.
- Failure visibility: **partial.** The same log lines and rules apply. A timer that is
  disabled or a unit that fails to start is visible only through the absence rule.
- Fit to the workload: **strong.**
- State kept: **strong.** The timer's persistence handles missed runs.
- Inspection and history: **partial.** As the self-scheduling runner.
- Code owned: **strong.** Less than the self-scheduling runner: no loop, no catch-up logic.

Summary: the least code, with the schedule living in a different repository from the thing
it schedules.

### A SQL transformation framework (dbt with DuckDB, or SQLMesh)

Each table becomes a SQL model, dependencies are inferred from references between models,
and checks become the framework's tests. A scheduler is still needed to invoke it.

- Open source and self-hosted: **passes**.
- Operating surface: **partial.** No services of its own, but it needs one of the runners
  above to start it, so it adds a framework without removing a scheduler.
- Failure visibility: **partial.** Test failures are reported in the framework's output
  format, which must be mapped to page-worthy log lines.
- Fit to the workload: **partial.** Dependency ordering and tests fit. The tables' SQL is
  generated by Python helpers over raw JSON files with source-specific dedup, which fits a
  templated-SQL model awkwardly, and writing each table as an external Parquet file with an
  atomic replace and a protected-root guard is outside the framework's normal path.
- State kept: **strong.**
- Inspection and history: **partial.** Generated lineage documentation; run history only
  through the log.
- Code owned: **partial.** Ordering and tests come from the framework; the supervision,
  schedule, logging and writer guarantees are still written here.

Summary: a real gain for many models and many authors; for a dozen tables and one author it
replaces working Python with a framework and still needs a runner.

## Selection

**A plain runner in one self-scheduling container.**

It is the only option strong on both major criteria. The orchestrator is weak on operating
surface, which is the cost paid every week, and only partial on failure visibility, because
its failures still have to be turned into log lines to page anyone. What it does better,
inspection and indefinite history, is a minor criterion here: one person looks at a past run
occasionally, and the log answers the question for as long as the log is kept.

Against the host timer, the self-scheduling container keeps the schedule, the catch-up rule
and the time limit beside the code and tests that depend on them, and it behaves like the
other long-running containers on the host: one restart policy, one log stream, one absence
alert. That is judged worth the extra loop.

The framework option is set aside because it does not remove the need for a runner and its
strengths apply to a scale Sluice does not have.

The decision turns on *Rebuild over repair* (which removes most of what an orchestrator
offers) and *Derive, don't remember* (which removes the metadata store).

Committing to this forecloses a UI and history beyond log retention, and it obligates the
runner design to specify, and the tests to cover, what a platform would otherwise provide:
dependency ordering, failure isolation between tables, a run time limit, catch-up after
downtime, and a log vocabulary complete enough to reconstruct any run. It should be
revisited if the workload gains partitions, incremental tables or many more tables with
real fan-in, or if more than one person needs to operate it.
