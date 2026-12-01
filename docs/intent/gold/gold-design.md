---
parent: high-level-design
prefix: GOLD
---

# Gold layer

## Context

Gold is **analysis**: marts that answer questions, built from silver. Silver keeps one faithful,
typed row per event; gold joins across sources and rolls up to a useful grain, usually the local
day, and adds everyday units (°F, inches, pounds, kilocalories). Gold is derived and
rebuildable: it can be dropped and regenerated from silver at any time. Silver, and bronze beneath
it, stay the sources of truth.

Gold is built in the same daily run as silver, after it.

## Layer rules

- **Rebuilt every run.** Each build fully overwrites its mart from current silver.
- **Outside silver.** Gold writes only under `GOLD_ROOT`. The shared writer refuses any
  destination inside `SILVER_ROOT` (`protected_root`). Silver is writable in the container,
  because the same run builds it, so this guard is what keeps gold out of silver (HLD: *A layer
  never writes under the layer below it*). Gold never reads bronze.
- **Missing silver degrades, never fails.** A mart reading a silver table whose Parquet doesn't
  exist yet (a fresh deploy, a newly added table) substitutes a correctly typed empty relation, so
  that dimension comes out null rather than failing the whole mart. A missing table also stops
  contributing to the date spine's bounds; with every source missing, the mart is empty.
- **Per-event detail stays in silver.** Gold rows are per day; the events behind them are in
  silver, joinable by date, `sleep_id` or `cycle_id`.
- **Continuous date spines.** Daily marts cover every day between their first and last source
  day, so gaps are explicit rows for rolling and streak analysis, not missing rows.
- **Provenance flags.** Each source a mart joins has a `has_*` flag per row, so every null is
  explainable.
- **No source calls.** Gold reads silver's files only.

## Architecture

- **A mart declares the silver tables it reads as upstream,** so the runner builds it after
  them ([runner](../runner/runner-design.md)). The reads are filesystem reads of `SILVER_ROOT`
  through DuckDB; gold imports no silver code.
- **A failed silver build does not skip a mart.** A failed build leaves the previous silver
  table in place, so the mart is still built, from whatever silver is on disk. This is the
  same stance as *Missing silver degrades, never fails*: one silver table's trouble should cost
  one dimension a day of staleness, not every dimension.
- **Shared machinery comes from core:** the DuckDB connection and the guarded atomic Parquet
  writer ([lake helpers](../core/silver/silver-design.md)), and the
  [check helpers](../core/checks/checks-design.md).

## Storage

Parquet (zstd), written atomically, under `{GOLD_ROOT}/<mart>/<table>.parquet`:
`wellness/daily_wellness.parquet`. No partitioning.

## Checks

Every mart has checks: a unique, non-null key and plausible value ranges at **ERROR**, coverage at
**WARN** (fails only if the mart is empty, reporting per-source coverage), and **table
freshness** at ERROR, built with core's `table_freshness_check` (fails when the mart's Parquet is
more than 36 hours old). Checked right after the day's builds, a mart is minutes old
normally, about 24 hours after one missed rebuild and about 48 after two, so freshness pages on
the second consecutive miss, as in silver. Every check is wrapped in `alerting_check`, and every
check fails at ERROR if its mart's Parquet doesn't exist. Every gold check runs in every run,
after the builds and whatever their outcome. Rebuild a mart on demand with
`sluice run --only gold_daily_wellness`.

## When gold is built

Once a day, in the runner's daily run at **07:05 UTC**, after every silver table.

## Marts

| Node | Doc | Contents |
|---|---|---|
| Wellness | [wellness/wellness-design.md](wellness/wellness-design.md) | `gold_daily_wellness` (`GOLD-WELLNESS`) |

This parent doc owns no specs.

## Future marts

Not built; ideas to revisit when wanted:

- **Fitness** over `silver_fitness`: VO2max trend, training load.
- **Weekly rollups** (steps, stress, intensity minutes) derived from `silver_daily`, rather than
  projecting Garmin's weekly collections into silver.

## Configuration

| Variable | Meaning |
|---|---|
| `SILVER_ROOT` | Required; silver, which gold reads and never writes |
| `GOLD_ROOT` | Required; gold output, never under `SILVER_ROOT` |

## References

- `docs/high-level-design.md`: layers are rebuildable; failures page through Loki and Grafana
- [Runner](../runner/runner-design.md): when and in what order tables are built and checked
