# Work spec: run silver and gold without Dagster

**Status:** steps 1 and 2 are done: Sluice is designed, built and tested, and its image builds. Steps 3 to 6 (deploy, cut over, remove Dagster from the host, archive `grecohome-dagster`) remain. This is a transitional work spec, not part of the
arrow of intent. It is the input to the LID walk (HLD → LLDs → EARS → tests → code); the
requirements in section 7 carry provisional IDs and get their real EARS IDs during that walk.
**The work happens here, in the `sluice` repository**, not in `grecohome-dagster`, where silver
and gold run today. This file is the seed for this repository's first design pass.
`grecohome-dagster` is not modified; it keeps running until cutover and is then archived.

**The new application is called Sluice**: a channel used to wash raw earth and separate out
gold, which is what it does to the lake. `sluice` names the repository, the Python package,
the command, the image, the container and the Loki stream label, and `sluice_` prefixes its
log events.

**Bronze, silver and gold remain the model.** Sluice reads bronze and builds silver, then
gold; the layer names, roots and table names are unchanged.

## 1. Summary

Silver and gold are a dozen whole-table DuckDB rebuilds and their checks, run once a day. They
are orchestrated today by a self-hosted Dagster instance: a daemon, a webserver, Postgres
storage and two gRPC code-location images whose Dagster version must match the host's.

This work replaces that with **one container running a plain Python command**: build silver,
build gold, run every check, log what happened. That command is built in this repository,
into which the transforms, helpers, checks and their tests are ported. After cutover the
Dagster instance, its Postgres storage and both code-location images are removed and this
repository is archived.

## 2. Goals and non-goals

**Goals**

1. **Silver and gold outputs are exactly what they are today.** Same files, same paths, same
   schemas, same rows for the same bronze. Section 3 defines this and section 8 says how it is
   proven.
2. **Every check that exists today still exists**, with the same name, severity, threshold and
   paging behaviour.
3. **Logs alone answer what Dagster's UI answers today**: what ran, when, how long it took, how
   many rows each table has, which check failed and with what numbers (section 5).
4. **A run that never happens pages.** An alert that does not depend on the job itself fires
   when a day passes with no completed run (section 6).
5. **No Dagster anywhere** in this repository or on the host: it is never added as a
   dependency there, and the host's instance is removed.

**Non-goals**

- Changing any transform, column, dedup rule, join or check threshold.
- Changing Grafana data dashboards. They read the same Parquet paths and need no edits.
- Moving processing into WearStream. It stays a separate project.
- Adopting another orchestrator or dbt.
- Making Sluice a reusable product. It is a personal, single-user implementation: its tables,
  device rules and checks encode one person's data and questions. No configurability, plugin
  points or generic packaging are added for other users.
- Keeping run or check history beyond Loki's retention (see section 12, item 3).

## 3. The parity contract

"Exactly as today" means all of the following hold after cutover.

| Thing | Stays identical |
|---|---|
| Transform code | `grecohome_silver/*.py`, `grecohome_gold/daily_wellness.py` and `grecohome_core/silver/*` are copied into this repository with nothing changed except import paths. They already import nothing from Dagster. |
| DuckDB version | This repository starts on the DuckDB version `grecohome-dagster` is pinned to at cutover (`2.0.1` today), so a library upgrade cannot be confused with a porting error. Upgrades resume after cutover. |
| Output files | The same 12 Parquet files at the same paths under `SILVER_ROOT` and `GOLD_ROOT` (list below), written by the same `write_parquet_atomic` with the same `protected_root` guard. |
| Output content | For the same bronze input: identical column names, order and types, identical row count and identical rows. |
| Host paths | `/opt/datalake/bronze`, `/opt/datalake/silver`, `/opt/datalake/gold` are unchanged, so Grafana's mounts and queries are untouched. |
| Checks | Every current check keeps its name, the table it belongs to, its severity (ERROR or WARN), its pass condition and the numbers it reports. Table freshness stays at 36 hours on file modification time. |
| Check paging line | A failing ERROR check, or a check that raises, still logs `asset_check_failed` with `check` and `asset`. WARN failures still do not page. |
| Config | `BRONZE_ROOT`, `SILVER_ROOT`, `GOLD_ROOT` keep their names and meaning. |

The 12 output files:

| Layer | Table | Path under the layer root |
|---|---|---|
| silver | `silver_sleep_garmin` | `sleep/_garmin.parquet` |
| silver | `silver_sleep_whoop` | `sleep/_whoop.parquet` |
| silver | `silver_sleep` | `sleep/silver_sleep.parquet` |
| silver | `silver_workouts` | `workouts/silver_workouts.parquet` |
| silver | `silver_workout_splits` | `workout_splits/silver_workout_splits.parquet` |
| silver | `silver_whoop_workouts` | `whoop_workouts/silver_whoop_workouts.parquet` |
| silver | `silver_recovery` | `recovery/silver_recovery.parquet` |
| silver | `silver_strain` | `strain/silver_strain.parquet` |
| silver | `silver_daily` | `daily/silver_daily.parquet` |
| silver | `silver_body` | `body/silver_body.parquet` |
| silver | `silver_fitness` | `fitness/silver_fitness.parquet` |
| gold | `gold_daily_wellness` | `wellness/daily_wellness.parquet` |

**What does change, deliberately**

- **Timing.** Today silver rebuilds between 06:00 and 06:53 UTC, gold at 07:30, and checks run
  at 07:05 and 08:05. The new run does all of it in one pass starting at **07:05 UTC**. Every
  table is therefore built from bronze at least as recent as today's, and gold is ready about
  25 minutes earlier.
- **Checks run once a day, not twice.** Today a table's checks run with its rebuild and again
  in the checks-only job. One pass after the builds covers both purposes (section 4.3).
- **Log stream name and run-level log lines** (section 5). The Loki label changes from
  `dagster_silver` / `dagster_gold` to `sluice`.
- **Silver's mount is writable in the one container.** Today the gold container mounts silver
  read-only. In a single container that builds both, the `protected_root` guard in code is the
  only thing stopping a gold build writing under silver. The bronze mount stays read-only.

## 4. Target design

### 4.1 Shape

- **One Python package** (`sluice`, `src/` layout), not a workspace
  of several. One image and one process no longer need core, silver and gold to be separate
  installable packages. The layers stay as the package's structure: `sluice.silver` and
  `sluice.gold` beside the shared helpers, checks and runner. Ported into them:
  - the silver transforms and the gold mart, ported as they are;
  - the shared DuckDB helpers (connection, bronze reading, dedup, atomic writer), ported as
    they are;
  - the shared logger, ported as it is;
  - checks: `alerting_check` and `table_freshness_check` ported, with a small result type
    (passed, severity, metadata) in place of Dagster's `AssetCheckResult`;
  - new code: a declaration of each table's build (name, upstream tables, output path, SQL
    builder) and its checks, the runner, the scheduler loop and the command-line entry point.
- **Not ported:** the `dagster/` subpackages (assets, schedules, definitions, the two
  sensors), the checks-job and checks-schedule builders, and every Dagster dependency.
- One image, `ghcr.io/tgrecojr/sluice`, replaces the two code-location images. Same Chainguard distroless base, non-root,
  multi-stage build, signing and SBOM as today.
- This repository is scaffolded on current stable versions of everything except DuckDB
  (section 3), with its own CI, Renovate config and LID setup from the first commit.

### 4.2 Commands

| Command | Does |
|---|---|
| `sluice run` | One full run: all silver tables, then gold, then every check. |
| `sluice run --only <table>...` | Builds the named tables and anything downstream of them, then runs their checks. The on-demand rebuild after a WearStream backfill. |
| `sluice checks` | Runs every check without building anything. |
| `sluice schedule` | The container's long-running process: waits until 07:05 UTC, performs a run, repeats. |
| `sluice compare <left> <right>` | Compares two layer roots file by file (section 8). Used for parity, kept afterwards as a diagnostic. |

### 4.3 Run sequence

1. **Build phase.** Tables build one at a time in dependency order: the two sleep
   intermediates before `silver_sleep`, every silver table before `gold_daily_wellness`.
   A table whose build raises is marked failed; tables downstream of it are skipped; tables
   that do not depend on it still build.
2. **Check phase.** Every check runs, whatever happened in the build phase. This keeps today's
   property that a table whose rebuild failed still gets its freshness check. A check that
   raises is recorded and the remaining checks still run.
3. **Outcome.** The run has failed if any table failed or was skipped, or any check raised.
   A check that returns a failing result does not fail the run; it is reported on its own
   line, as today.

Freshness arithmetic is unchanged in effect: checked just after the build, a table is minutes
old normally, about 24 hours old after one missed build and about 48 after two, so the 36-hour
limit still pages on the second consecutive miss. A failed run pages immediately on its own.

### 4.4 Supervision and scheduling

- `run` and `schedule` execute the actual work in a **child process** with a **30-minute
  wall-clock limit**, the same limit Dagster's run monitoring enforces today. The parent kills
  a child that exceeds it. The parent, not the child, reports a failed, crashed or timed-out
  run, so a child that dies without logging is still reported.
- The scheduler is a plain wait-until-next-run loop. No scheduler library (the repo's
  no-APScheduler constraint stands). Runs never overlap because the loop is serial.
- **Catch-up on start.** When `schedule` starts after 07:05 UTC and no run has completed
  since 07:05 UTC that day, it runs immediately. A host reboot or a redeploy across the run
  time therefore does not cost a day. The marker is the modification time of
  `wellness/daily_wellness.parquet`, the last file a successful run writes.
- A manual `run` during a scheduled run is safe: each write goes to a uniquely named temp
  file and is renamed into place, so the last writer wins with a complete file.
- There is no enable step. Deploying the container starts the schedule.

### 4.5 Host container

One container, `sluice`, on the `monitoring` network, running `sluice schedule`
with restart policy `unless-stopped`.

| Mount | Mode |
|---|---|
| `/opt/datalake/bronze` → `/data/bronze` | read-only |
| `/opt/datalake/silver` → `/data/silver` | read-write |
| `/opt/datalake/gold` → `/data/gold` | read-write |

Env: `BRONZE_ROOT`, `SILVER_ROOT`, `GOLD_ROOT`. No secrets, no ports, no database, no
`DAGSTER_HOME`. The unused `SILVER_MONITOR_DIR` and `GOLD_MONITOR_DIR` are dropped.

### 4.6 Repository, CI and dependency automation

The `sluice` repository is set up the way `grecohome-dagster` is today, read from that
repository's live GitHub settings and files on 2026-12-01. The rule is: same protections,
same workflows, same cooldown, adapted from two images to one. Differences are listed at the
end of this section.

**Repository settings**

| Setting | Value | Source |
|---|---|---|
| Visibility | public | same |
| Default branch | `main` | same |
| Merge methods | squash, merge commit and rebase all allowed; pull requests are squash-merged by convention | same |
| Delete head branch on merge | on | same (`sluice` is currently off) |
| Auto-merge | off | same |
| Default workflow token permissions | read; workflows cannot approve pull requests | same |
| Dependabot alerts | on | same |
| Dependabot security updates | **off**: Renovate raises security fixes, and both on means duplicate pull requests | same (`sluice` is currently on) |
| Secret scanning and push protection | **on** | differs: off in `grecohome-dagster`, on by default in `sluice`; kept on |
| Labels | the GitHub defaults plus `major-update`, `security` and `deferred` | `major-update` and `security` are applied by the Renovate preset |

**Branch protection on `main`** (classic branch protection, as in `grecohome-dagster`)

- A pull request is required before merging, with zero required approvals.
- Required status checks, with "require branches to be up to date" on: **`test`** (this
  repository's workflow) and **`GitGuardian Security Checks`** (the GitGuardian app).
- Force pushes and branch deletion are blocked.
- Administrators are not bound by the rules, so the owner can still merge in an emergency.
- Not required: signed commits, linear history, conversation resolution.

Order matters: the first commit is pushed straight to the empty `main`, because a required
check that has never run cannot be satisfied. Protection is applied immediately after, and
everything from then on arrives by pull request.

**Workflows** (third-party actions pinned to commit SHAs with a version comment, as today)

| Workflow | Trigger | Does |
|---|---|---|
| `test.yml` | every pull request | Job `test`: install uv, Python 3.15, `uv sync --frozen`, `uv run ruff check`, `uv run pytest`. The job name is what branch protection requires. |
| `supply-chain.yml` | called by the publish workflow | Exports the locked third-party dependencies, then runs the Socket scan (advisory; skipped when its secret is absent, as it is for bot pull requests), the OSV scan of `uv.lock` (hard gate, with `osv-scanner.toml` as the allowlist) and `pip-audit` (hard gate). |
| `docker-publish.yml` | push to `main` | Runs the supply-chain scan first. Then builds the one image for `linux/amd64`, pushes `ghcr.io/tgrecojr/sluice` tagged `latest` and with the commit SHA, signs it with cosign (keyless), generates an SPDX SBOM, and attests the SBOM and build provenance to the registry. |
| `ghcr-retention.yml` | Mondays 06:00 UTC and on demand | Prunes the `sluice` package: keeps `latest` and the five most recent tagged versions, deletes untagged ones. |

**Dependency automation and the cooldown**

- **Renovate (the Mend app)** with `renovate.json` extending the shared preset
  `github>chainringlabs/renovate-config`, which `grecohome-dagster` also extends. The preset
  supplies: a **7-day minimum release age**, digest-pinned Docker images and GitHub Actions,
  one grouped pull request for all minor and patch updates, automerge for aged non-major
  updates, `major-update` pull requests that always need review, security fixes opened at once
  but merged only when 7 days old, weekly lock-file maintenance that is never automerged, and
  the dependency dashboard issue.
- **uv enforces the same cooldown itself**: `[tool.uv] exclude-newer = "7 days"` in
  `pyproject.toml`. Renovate cannot pass its cooldown to uv, so the preset exempts lock-file
  maintenance and relies on this setting. "Start on the latest versions" therefore means the
  latest stable release that is at least 7 days old.
- **Repository rules in `renovate.json`:**
  - the Chainguard Python builder and runtime images move together in one pull request, so
    the virtual environment copied from the builder always matches the runtime's Python;
  - **DuckDB is never automerged.** It is pinned exactly and an upgrade can change query
    results, so its pull request waits for a person and a `compare` against the existing
    tables.
  - The `grecohome-dagster` rule that groups and holds `dagster` updates is not carried over.

**Files carried over, adapted**: `renovate.json`, `osv-scanner.toml`, the four workflows,
`CONTRIBUTING.md`, `LICENSE` (MIT), `.gitignore`, `.dockerignore`.

**Things only the repository owner can do**

- Confirm the **Renovate** and **GitGuardian** GitHub apps cover `tgrecojr/sluice`. If either
  is installed for selected repositories only, add `sluice`. Until GitGuardian reports on a
  pull request, its required check blocks every merge.
- Add the **`SOCKET_SECURITY_API_KEY`** Actions secret. Without it the Socket step skips and
  the other scans still gate.
- After the first image publishes, confirm the `sluice` package on GHCR is public and linked
  to the repository, so the host can pull it and the retention workflow can prune it.
- Create `.env.example` and a local `.env` (section 4.5 lists the three variables).

**Differences from `grecohome-dagster`, on purpose**

| Difference | Why |
|---|---|
| One image, no build matrix | One package and one container. |
| Python 3.15 in CI | The version the Chainguard runtime ships; `grecohome-dagster`'s workflows still install 3.14. |
| `pip-audit` export excludes the project itself rather than workspace members | There is no workspace. |
| Secret scanning and push protection stay on | Already on in `sluice`; nothing is gained by turning them off. |
| A DuckDB hold in Renovate; no Dagster hold | The version-sensitive dependency has changed. |

**Known gap carried over, not fixed here.** The Renovate preset notes that images outside
Docker Hub (including `cgr.dev`) give no release date, so they pass without an age check
unless the repository adds its own cooldown status check. `grecohome-dagster` has no such
check, and neither will `sluice` unless that is decided separately.

## 5. Logging

All lines go through the ported shared logger in its existing format, with
tracebacks rendered without local variables as today. Every line emitted during a run carries
`run_id`. Event names are fixed strings; alert rules and dashboards match on them.

| Event | Level | When | Fields |
|---|---|---|---|
| `sluice_scheduler_waiting` | INFO | Scheduler start and after each run | `next_run_at` |
| `sluice_run_started` | INFO | Start of a run | `run_id`, `trigger` (`schedule`, `catch_up`, `manual`), `command`, `selection`, `version` (image git SHA) |
| `sluice_table_built` | INFO | A table's Parquet was written | `layer`, `table`, `rows`, `duration_s`, `path`, and `source_files` for tables read from bronze |
| `sluice_table_failed` | ERROR | A table's build raised | `layer`, `table`, `duration_s`, `error_type`, plus the traceback |
| `sluice_table_skipped` | WARNING | An upstream table failed | `layer`, `table`, `upstream` |
| `sluice_check_result` | INFO if passed, WARNING if not | Every check, every run | `layer`, `table`, `check`, `passed`, `severity`, `duration_s`, and the check's reported numbers |
| `sluice_check_raised` | ERROR | A check raised | `layer`, `table`, `check`, `error_type`, plus the traceback |
| `asset_check_failed` | ERROR | A failing ERROR check, or a check that raised. **Unchanged from today.** | `check`, `asset` |
| `sluice_run_finished` | INFO | End of every run the child completes | `status` (`succeeded`, `failed`), `duration_s`, `tables_built`, `tables_failed`, `tables_skipped`, `checks_passed`, `checks_warned`, `checks_failed`, `checks_raised` |
| `sluice_run_failed` | ERROR | Parent sees a failed, crashed or timed-out run | `reason` (`table_failed`, `check_raised`, `timeout`, `crashed`), `exit_code` |

Rules:

- **`run_id`** is a UTC timestamp plus a short random suffix (for example
  `20261201T070500Z-a1b2`), bound once so every line in the run carries it.
- **`sluice_check_result` is the history.** It is what replaces the Dagster check timeline, so
  it is emitted for passes as well as failures, WARN checks included. WARN failures are
  visible here and nowhere else, as they are visible only in the Dagster UI today.
- **Check numbers are counts and aggregates only**, as the checks report today. No row values.
- **No credentials can appear**: this container holds none. Exception tracebacks are logged
  because nothing else stores them once Dagster is gone.
- `sluice_table_built.rows` gives a per-table row-count history for free. A sudden drop is
  visible in Loki without opening the lake.

## 6. Alerts

Grafana rules, provisioned in `greco-home-builder` beside WearStream's
(`files/grafana/provisioning/alerting/`), routed to the existing Slack contact point.

| Rule | Fires when | For | Replaces |
|---|---|---|---|
| Sluice check failing | any `asset_check_failed` line | 10 m | "Dagster asset check failing" (same line, new stream label) |
| Sluice run failing | any `sluice_run_failed` line | immediately | "Dagster run failing" |
| **Sluice did not run** | no `sluice_run_finished` line from `sluice` in the last 26 hours | immediately | nothing: this gap is open today |

Removed with no successor: "Dagster run queue backed up". There is no queue.

**The "did not run" rule** is the one alert that cannot depend on the job, because a job that
never starts logs nothing. Requirements on it:

- It is evaluated by Grafana against Loki, outside the container.
- It counts `sluice_run_finished` lines of either status. A run that completes but failed
  already pages through "Sluice run failing"; this rule is for runs that never completed:
  container stopped, image failed to start, scheduler hung, host down across the run time,
  log shipping broken.
- **No data means alerting.** A Loki query over a stream with no matching lines returns
  nothing rather than zero, so the rule's no-data state must be set to *Alerting*. Its
  error state is also *Alerting*, so a Loki outage is not read as health.
- 26 hours is one day plus slack for a slow run. Catch-up on start keeps a redeploy from
  tripping it.
- It must be **proved by test at cutover**: stop the container, confirm the page arrives.

The "Data Platform Health" dashboard is repointed at the new stream and events: last run
status and duration, per-table rows and build time, check results over time.

## 7. Draft requirements

Provisional IDs. Final IDs, segments and wording are set in the LID walk.

**Runner**

- **RUN-1**: When a full run executes, the system shall build every silver table, then
  `gold_daily_wellness`, then run every check, in that order.
- **RUN-2**: The system shall build a table only after every table it reads has been built in
  the same run.
- **RUN-3**: If a table's build raises, then the system shall mark it failed, skip every table
  downstream of it, and continue building tables that do not depend on it.
- **RUN-4**: When the build phase ends, the system shall run every selected check regardless
  of build outcomes.
- **RUN-5**: If a check raises, then the system shall record it and continue with the
  remaining checks.
- **RUN-6**: When a run ends with any table failed or skipped, or any check raised, the
  system shall report the run as failed and exit non-zero; a check that returns a failing
  result shall not by itself fail the run.
- **RUN-7**: When `run --only` names tables, the system shall build those tables and every
  table downstream of them, and run only the checks belonging to the tables built.
- **RUN-8**: When `checks` is invoked, the system shall run every check and build nothing.

**Supervision and schedule**

- **SUP-1**: The system shall execute each run in a child process and terminate a child that
  has run for more than 30 minutes.
- **SUP-2**: If the child exits non-zero, is terminated for exceeding the limit, or dies from
  a signal, then the parent shall log one `sluice_run_failed` line with the reason and exit code.
- **SCHED-1**: While `schedule` is running, the system shall start one full run each day at
  07:05 UTC.
- **SCHED-2**: When `schedule` starts after 07:05 UTC and `wellness/daily_wellness.parquet`
  is missing or was last modified before 07:05 UTC that day, the system shall start a run
  immediately.
- **SCHED-3**: The system shall not start a scheduled run while another scheduled run is in
  progress.
- **SCHED-4**: If a run fails, then `schedule` shall keep running and wait for the next
  scheduled time.

**Logging**

- **LOG-1**: The system shall attach the same `run_id` to every line logged during a run.
- **LOG-2**: When a run starts, the system shall log `sluice_run_started` with the trigger,
  command, selection and image version.
- **LOG-3**: When a table is written, the system shall log `sluice_table_built` with the layer,
  table, row count, duration and path.
- **LOG-4**: If a table's build raises, then the system shall log `sluice_table_failed` with the
  layer, table, duration, exception type and traceback.
- **LOG-5**: When a table is skipped, the system shall log `sluice_table_skipped` naming the
  failed upstream table.
- **LOG-6**: When a check returns a result, the system shall log one `sluice_check_result` line
  with the layer, table, check name, pass state, severity, duration and the check's reported
  numbers, at INFO when it passed and WARNING when it did not.
- **LOG-7**: When a run's child process completes, the system shall log `sluice_run_finished`
  with the status, duration and the table and check counts.
- **LOG-8**: The system shall render every traceback without local variables.

**Checks (carried over; wording changes only where it names Dagster)**

- **CHK-1**: When a check wrapped by `alerting_check` returns a failing ERROR result, the
  system shall log one `asset_check_failed` line with the check name and asset; a passing or
  WARN result shall log no such line. *(CORE-CHECKS-ALERT-001, unchanged.)*
- **CHK-2**: If a wrapped check raises, then the system shall log `asset_check_failed` and
  re-raise. *(CORE-CHECKS-ALERT-004, unchanged.)*
- **CHK-3**: Every existing silver and gold check shall keep its name, table, severity, pass
  condition and reported numbers.
- **CHK-4**: Table freshness shall keep its 36-hour limit, its `<table>_freshness` name and
  its ERROR result for a missing file. *(CORE-CHECKS-TABLE-001 to 003, unchanged.)*

**Parity**

- **PAR-1**: For the same bronze input, each of the 12 output files shall have the same path,
  column names, column order, column types, row count and rows as the Dagster-built file.
- **PAR-2**: The ported transform modules and DuckDB helpers shall differ from their
  `grecohome-dagster` originals only in import paths.

**Alerting (verified on the host, not by unit test)**

- **ALR-1**: If no `sluice_run_finished` line has been logged in the last 26 hours, then Grafana
  shall page; no data and query errors shall count as alerting.
- **ALR-2**: When a `sluice_run_failed` line is logged, Grafana shall page immediately.
- **ALR-3**: When an `asset_check_failed` line is logged, Grafana shall page as it does today.

## 8. Proving parity

Three layers, cheapest first. None of them delays cutover: silver and gold can always be
rebuilt from bronze, so a wrong output is repaired by one run of whichever system is correct.

1. **Verbatim port.** The SQL and the writer are the same code. A one-off diff of each ported
   file against its original shows import lines only (PAR-2).
2. **Ported tests, assertions unchanged.** The transform tests, helper tests and check tests
   come across with their fixtures and expected values intact; only the Dagster plumbing
   around them changes. Two inventories are checked by hand once, against `grecohome-dagster`:
   the list of tables with their output paths, and the list of checks with their names and
   severities. The two repositories share no code, so there is no automated side-by-side
   test; layer 3 is the direct comparison.
3. **One comparison on real data, at cutover.** This is the main proof. Before the new
   container's first live run, copy the Dagster-built `silver` and `gold` trees aside. After
   the run, `compare` the copies against the live roots. The same comparison can be run
   earlier and as often as wanted by pointing the new command at scratch output roots. Because bronze can gain a capture between the two builds, a
   mismatch is first checked against capture times before it counts. This takes minutes and
   is a check, not a waiting period; the copies are deleted afterwards.

`compare` reports, per file: present on both sides, schema equal (names, order, types), row
counts equal, and zero rows in the symmetric difference.

## 9. Work plan

Pull requests target `main` one at a time; none are stacked.

| Step | Repo | What | Reversible |
|---|---|---|---|
| 1a | sluice | Scaffold the repository: project files, design docs, `pyproject.toml` with the uv cooldown, `renovate.json`, `osv-scanner.toml`, `CONTRIBUTING.md` and the `test` workflow. Push the first commit to `main`. | yes |
| 1b | GitHub | Apply the repository settings and branch protection from section 4.6. Owner confirms the Renovate and GitGuardian apps and adds the Socket secret. | yes |
| 1c | sluice | LID walk, by pull request: LLDs and EARS, with stops for review. | yes |
| 2 | sluice | Port the transforms, helpers, logger, checks and their tests. Build the table and check declarations, the runner, the scheduler, the command line and the image. Add the supply-chain, publish and retention workflows with the Dockerfile. CI green, image published, signed and attested. | yes |
| 3 | greco-home-builder | Add the new container on the live roots and the three Grafana rules, pointed at the new stream. | yes |
| 4 | host | **Cutover, same day as step 3:** stop every Dagster schedule and both sensors, copy the current `silver` and `gold` trees aside, run once by hand, `compare` (section 8), confirm the dashboards. Then stop the container and confirm the "did not run" page arrives. | yes: re-enable the schedules |
| 5 | greco-home-builder | Remove `dagster_silver`, `dagster_gold`, the daemon, the webserver, `workspace.yaml`, `dagster.yaml`, the Dagster Postgres database and the old Grafana rules. Repoint "Data Platform Health". | **no** (Dagster run history is discarded) |
| 6 | grecohome-dagster | Archive `grecohome-dagster` (section 10). | yes (unarchive) |

There is no shadow period and no soak. Steps 5 and 6 can follow as soon as step 4 passes.

`grecohome-dagster` needs no changes at any step. Until step 5, rollback is always the same: stop
the new container and re-enable the Dagster schedules. Both systems fully overwrite the same
files, so whichever ran last wins and nothing needs repairing. After step 5 the fallback is
`grecohome-dagster`'s images and the host config from git, or simply fixing forward, since every
output is rebuildable from bronze.

## 10. What happens to `grecohome-dagster`

- **Not ported, left behind there:** the `dagster/` subpackages, `grecohome_core/checks/jobs.py`,
  the tests that exist only for Dagster (`test_checks_jobs.py`, `test_grpc_stack_imports.py`,
  `test_instance_storage.py`, `test_monitoring.py`, `test_sleep_schedule.py`), both
  Dockerfiles and the Renovate rule that groups and holds `dagster` updates.
- **At step 6:** disable Renovate so it stops opening pull requests, add a README note
  pointing at `sluice`, and archive the repository. Delete the two old GHCR image
  packages once nothing on the host references them.
- Its git history stays there. This repository starts with a clean history; `grecohome-dagster` is
  the record of how the transforms came to be.

## 11. Design docs in this repository (step 1)

This repository is a fresh LID project, so its docs are written new rather than revised.
`grecohome-dagster`'s docs are the source material: each table's design and specs describe
behaviour that is being kept.

| Doc here | Source |
|---|---|
| High-level design | Written fresh: bronze from WearStream, one package, one image, one daily run, the failure signals. The problem, tenets, bronze read contract, no-database and rebuildable-layer decisions carry over from `grecohome-dagster`'s HLD. Nothing about Dagster pins or code locations. |
| Decision doc: no orchestrator | New. The options weighed (Dagster, plain runner, dbt, another orchestrator) and why the plain runner was chosen. A cold reader will question this choice, so it earns a full doc. |
| Runner design and specs | New. Owns the run sequence, supervision, schedule, logging events and alert rules: the RUN, SUP, SCHED, LOG and ALR requirements above. |
| Check helpers design and specs | Ported from `docs/intent/core/checks/`: alerting and table freshness. The checks-job section and `CORE-CHECKS-JOB-001` to `005` are not ported. |
| DuckDB helpers design and specs | Ported from `docs/intent/core/silver/`. |
| Silver and gold table designs and specs | Ported from `docs/intent/silver/` and `docs/intent/gold/`. Per-table schedule specs become membership in the single run; lineage-by-`AssetKey` text becomes declared upstream tables; transform and check specs keep their meaning. |
| Not ported | `docs/intent/gold/monitors/`: both sensors watch a Dagster instance. Its deferred "monitoring the monitors" item is closed by the "did not run" rule. |
| Deployment, env and README | Written fresh for one container. |

Whether spec IDs are kept (`SILVER-SLEEP-…`) or renumbered is decided in that walk. Keeping
them makes the port checkable line by line against `grecohome-dagster`.

## 12. Decisions

| Decision | Outcome |
|---|---|
| Scheduling mechanism | **Decided:** a long-running, self-scheduling container, the same shape as WearStream. A host systemd timer starting a run-to-completion container was the alternative. |
| Run time | **Decided:** 07:05 UTC, the current silver-checks slot, so no table is built from older bronze than today and the run stays off the top of the hour. |
| History beyond Loki retention | **Decided: out.** Run and check history lives in Loki only, for as long as Loki keeps it. No history file is written. |
| Shadow period and soak | **Decided: none.** Cutover is immediate, because silver and gold can be recreated from bronze at any time. |
| Where the work happens | **Decided:** the `sluice` repository, with new packages. `grecohome-dagster` is left as it is and archived after cutover. |
| Name | **Decided: Sluice.** Covers the repository, the package, the command, the image, the container, the Loki stream label and the event prefix. |
| Layers | **Decided:** bronze, silver and gold remain the model, with the same roots and table names. |
| Repository setup | **Decided:** branch protection, workflows, Renovate and the 7-day cooldown match `grecohome-dagster`, adapted to one image (section 4.6). |
| Package layout | **Assumed:** one installable package with `sluice.silver` and `sluice.gold` subpackages, in place of three separately installed workspace packages. |
| Repository owner | **Decided:** the personal account, `tgrecojr/sluice`, with the image at `ghcr.io/tgrecojr/sluice`. Not `chainringlabs`: Sluice is a personal implementation that uses bronze data to answer its owner's own questions, not a reusable product. |
