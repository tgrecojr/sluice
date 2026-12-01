---
parent: high-level-design
prefix: SILVER
---

# Silver layer

## Context

Silver is the typed, deduplicated, analysis-ready projection of bronze. For each table it reads
the raw bronze payloads, extracts the **true event date** from the payload, unnests and types
fields, deduplicates to **one row per logical record**, and writes Parquet. Silver is derived
and rebuildable: it can be dropped and regenerated from bronze at any time, so it is neither
immutable nor precious. **Bronze stays the only source of truth**, and silver never writes to it.

Silver is one layer across subjects rather than one per source, because some
tables join subjects (sleep joins Garmin and Whoop). Gold reads silver's Parquet.

Silver does no analysis: no aggregates across days, correlations or scores of its own. Those
belong to gold.

## Layer rules

- **Rebuilt every run.** Each build fully overwrites its table from current bronze:
  last run wins, with no append, merge or history of its own.
- **Outside bronze.** Silver writes only under `SILVER_ROOT`. The shared writer refuses any
  destination inside `BRONZE_ROOT`, and bronze is mounted read-only in the container.
- **Swappable root.** `SILVER_ROOT` comes from config, mirroring the bronze convention, so an
  object-store migration stays open.
- **Sidecars are never read as payloads.** The shared reader drops `*.meta.json` before DuckDB
  sees a file.
- **The event date comes from the payload, never the bronze `dt=` folder.** Bronze partitions
  are UTC fetch slices or capture dates; each table derives its own event date and local-day
  meaning (HLD: *Silver reads bronze as re-captured UTC fetch-slices*). The one exception is Garmin
  **race predictions** in `silver_fitness`: they carry no date that tracks the snapshot, so the
  day of the once-daily capture is the meaningful day.
- **Bronze is re-captured, so deduplication is mandatory.** Every table that reads a
  re-captured collection keeps the latest capture or restatement per logical key, and tolerates
  the same record appearing in several captures or folders.
- **No source calls.** Silver reads files only: it needs no credentials and has nothing to
  rate-limit.
- **A bad read fails the rebuild loudly.** A bronze payload that can't be parsed, or a payload
  shape a table can't convert, fails that table's run. The previous Parquet stays in place,
  because the write is atomic, so a failed rebuild leaves the last good table rather than a
  partial one.

## Architecture

- **Generic machinery lives in core** (`sluice.lake`, see
  [core silver helpers](../core/silver/silver-design.md)): an in-memory DuckDB connection,
  the sidecar-safe JSON payload reader, the
  `row_number() … = 1` dedup idiom, JSON-path helpers, and the atomic Parquet writer guarded by
  `protected_root`.
- **Each table family's column mapping lives in one silver module**, the only place payload
  field names appear (for example `sluice.silver.sleep`).
- **Bronze is read as files, never through its producer.** The reads are filesystem reads of
  `BRONZE_ROOT` through DuckDB, so the image includes no capture code.
- **A table declares the tables it reads as upstream.** Most silver tables read bronze only and
  have none; `silver_sleep` reads two other silver tables. The runner orders builds by these
  declarations ([runner](../runner/runner-design.md)).
- **Payloads are read as raw JSON text** and extracted by JSON path, so a missing or renamed key
  yields `NULL` rather than an error: heterogeneous, drifting bronze never crashes a rebuild.

## Storage

- **Parquet (zstd)**, written with DuckDB `COPY … TO … (FORMAT parquet, COMPRESSION zstd)` to a
  temporary file in the destination directory, then renamed into place, so a crashed run never
  leaves a half-written table.
- **Layout:** `{SILVER_ROOT}/<family>/<table>.parquet`. A table's source intermediates use a
  leading underscore (for example `sleep/_garmin.parquet`).
- **No partitioning.** Each table is a whole-table rebuild reading every bronze partition. The
  data is small: thousands of nights and days, and under a million rows in the largest table
  (`silver_workout_samples`), which rebuilds in seconds. Partition by year only if it grows. After a WearStream
  backfill, the affected tables are rebuilt by hand (`sluice run --only <table>`); there are no
  silver partitions to backfill.

## Checks

Every table has checks:

- **Structural correctness is ERROR:** a unique, non-null key; values in plausible ranges (which
  catches unit and parsing bugs); and the table's Parquet existing.
- **Table freshness is ERROR.** Each table has a freshness check that fails when its Parquet
  file was last written more than **36 hours** ago (the file's modification time). A failed
  rebuild leaves the previous table in place, where every other check still passes, so freshness
  is what keeps a rebuild that fails day after day from going quiet. Checked right after the
  day's builds, a table is minutes old normally, about 24 hours old after one missed rebuild and
  about 48 after two, so 36 hours pages on the **second consecutive** miss, with wide margin on
  both sides. One missed day costs little (silver is rebuildable and the next
  rebuild catches up), and a missed rebuild that persists still pages within about two days.
- **Coverage and expectation drift is WARN:** silver row counts against bronze's distinct keys,
  and source mix. These are logged and don't page.
- **Every silver check is wrapped in `alerting_check`,** so any check result that fails at ERROR
  pages. That includes a WARN check whose table's Parquet is missing: a missing table is an ERROR
  failure for every check on it.
- **Every check runs in every run,** after the builds and whatever their outcome, so a table
  whose build failed still gets its freshness check ([runner](../runner/runner-design.md)). The
  freshness builder is specified in the [check helpers](../core/checks/checks-design.md).

## When silver is built

Silver is built once a day, by the runner's daily run at **07:05 UTC**. A daily cadence is
enough: silver is a whole-table projection, with nothing intraday to chase.

The run sits **after the day's bronze captures**: WearStream's daily Garmin capture (05:30
UTC) and its hourly Whoop captures (:17). A bronze capture that lands after the run reaches
silver, gold and the dashboards a day late, so a WearStream schedule that moves past the run
time means moving the run time too. Gold is built in the same run, after silver.

## Table families

| Family | Doc | Tables | Status |
|---|---|---|---|
| Sleep | [sleep/sleep-design.md](sleep/sleep-design.md) | `silver_sleep_garmin`, `silver_sleep_whoop`, `silver_sleep` | Specified (`SILVER-SLEEP`). The only two-source join; the other families are single-source reductions of the same shape |
| Cycles | [cycles/cycles-design.md](cycles/cycles-design.md) | `silver_recovery`, `silver_strain` | Specified (`SILVER-CYCLES`) |
| Workouts | [workouts/workouts-design.md](workouts/workouts-design.md) | `silver_workouts`, `silver_workout_splits`, `silver_workout_samples`, `silver_workout_sensors`, `silver_whoop_workouts` | Specified (`SILVER-WORKOUTS`) |
| Daily | [daily/daily-design.md](daily/daily-design.md) | `silver_daily`, `silver_body`, `silver_fitness` | Specified (`SILVER-DAILY`) |

This parent doc owns no specs; each family's leaf owns its tables' specs.

## Collections not projected

Silver projects the bronze collections an analysis uses, not every collection captured. Not
projected, on purpose:

- **Reference and configuration** (devices, settings, profiles, goals, badges, training plans,
  workout templates, personal records, Whoop's profile and body measurement): slowly changing
  config, not time series.
- **Intraday series** (`heart_rates`, `steps_intraday`, intraday `stress`, `spo2`, `respiration`,
  `body_battery_events`, `daily_events`): heavy and high-resolution; their daily values are in
  `silver_daily`. Projected only when a chart needs sub-daily resolution, as the series inside
  an activity is (`silver_workout_samples`).
- **Weekly rollups** (`weekly_steps`, `weekly_stress`, `weekly_intensity_minutes`): if wanted,
  derived in gold from `silver_daily` rather than projected.
- **Garmin HRV and training readiness:** captured but always empty for this user's devices;
  overnight HRV comes from Whoop recovery.
- **Other Garmin fitness and body collections** (`fitness_age`, `lactate_threshold`,
  `cycling_ftp`, `running_tolerance`, `endurance_score`, `hill_score`; `body_composition` and
  `weigh_ins`, which overlap `daily_weigh_ins`): deferred until wanted.
- **Nutrition and hydration** (`nutrition_food_log`, `nutrition_meals`, `hydration`): deferred
  until wanted.
- **Other activity detail** (`activity_hr_zones`, `activity_split_summaries`, typed splits, power
  zones, activity weather, exercise sets, gear): per-activity detail beyond what the workouts
  tables carry; deferred until wanted.
- **Blood pressure:** built only if used. Menstrual and pregnancy collections are excluded from
  capture by the host's WearStream configuration; never projected.

## Configuration

| Variable | Meaning |
|---|---|
| `BRONZE_ROOT` | Required; bronze, read-only |
| `SILVER_ROOT` | Required; silver output, never under `BRONZE_ROOT` |

## References

- `docs/high-level-design.md`: layers are rebuildable; no transactional database; local-day
  semantics at read time
- [Runner](../runner/runner-design.md): when and in what order tables are built and checked
- [Core](../core/core-design.md): the lake helpers and check helpers every table uses
