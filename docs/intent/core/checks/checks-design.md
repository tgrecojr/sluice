---
parent: core
prefix: CORE-CHECKS
---

# Check helpers

## Context and Design Philosophy

Silver and gold data quality is a set of **checks**: small functions that read a table's
written Parquet and return whether it is sound. Each check belongs to one table. The runner
executes every check after the day's builds and logs each result
([runner](../../runner/runner-design.md)); this component defines what a check is and the two
behaviours every layer's checks share:

- **`alerting_check`** turns a failing ERROR check into a page.
- **`table_freshness_check`** builds the ERROR check that notices a table that stopped being
  rebuilt.

**Severity is deliberate.** A broken table or a stopped rebuild is **ERROR** and pages. Coverage
and expectation drift is frequently legitimate (a device not worn, a sparse source), so it's
**WARN**: logged, and it doesn't page. A check that cries wolf gets ignored. Each layer's design
says which of its checks is which.

## The check result

A check returns a `CheckResult`:

| Field | Meaning |
|---|---|
| `passed` | Whether the table satisfied the check |
| `severity` | `ERROR` or `WARN`: what a failure of this check means. Carried on passes too, so the log says what was at stake |
| `metadata` | The numbers the check measured, as a flat mapping of names to counts, aggregates or short strings. Never row values |

A check is a function of no arguments. It finds its table through the configured layer root at
the moment it runs, so a root changed by configuration or a test applies. A check **returns** a
failing result for a table that is wrong, and **raises** only when it cannot evaluate at all
(a file it cannot parse, for example). A check whose table's Parquet does not exist returns a
failing ERROR result whatever its own severity: a missing table is never a mere warning.

## Alerting

A failed check is only a return value until something reports it. `alerting_check` is that
report. When a wrapped check returns a **failing ERROR** result, it logs one structured
`asset_check_failed` line at ERROR, carrying only `check` (the name) and `asset` (the table),
through the shared logger, which ships to Loki. A Grafana rule on that line posts to Slack, so
one rule covers every layer's page-worthy checks. WARN failures are not emitted on this line
and don't page.

- An error while logging is swallowed and never breaks the check.
- **A check that raises also pages.** If the wrapped check raises instead of returning a result,
  the wrapper logs the same `asset_check_failed` line and re-raises, so the runner still records
  the check as raised. A check that crashes on bad input is at least as page-worthy as one that
  fails cleanly.
- **Every check is wrapped.** Defining a check applies `alerting_check`, and the runner's registry
  accepts only checks defined that way, so a check cannot exist without it, and a WARN check that hits an ERROR condition (its table's
  Parquet missing) pages too.

The line is named `asset_check_failed`, and its field `asset`, because the alert rule and the
dashboards that read it match on those names.

## Table freshness

Tables are whole-table rebuilds written by the atomic Parquet writer, so a table's age is its
file's modification time. `table_freshness_check(table, path_fn)` builds an ERROR check named
**`<table>_freshness`** that:

- **fails when the Parquet at `path_fn()` was last modified more than 36 hours** before the check
  runs, and passes at 36 hours or less, reporting the age and the limit;
- **fails at ERROR when the file doesn't exist**;
- alerts through `alerting_check`;
- calls `path_fn` when the check runs, so a layer root is read at check time.

A failed build leaves the previous Parquet in place, where every structural check still passes.
Freshness is the check that goes red when that state persists. The runner evaluates checks
right after the day's builds, so a table is minutes old normally, about 24 hours old after one
missed build and about 48 after two: the 36-hour limit pages on the **second consecutive**
miss, with wide margin on both sides. One missed day costs little, because the next build
catches up. A failed run also pages at once on its own line (runner design), so freshness is
the backstop for a failure that keeps recurring, not the first signal.

It measures rebuilds, not data: a rebuild over stale bronze still passes. Bronze freshness
belongs to WearStream's own checks.

## Decisions & Alternatives

| Decision | Chosen | Alternatives Considered | Rationale |
|---|---|---|---|
| Paging path | ERROR failures log `asset_check_failed` → Grafana rule → Slack | Sluice posting to Slack itself; email | Logs already ship to Loki and Grafana already alerts from it. A webhook in Sluice would be its only secret and its only outbound call. |
| A check that raises | Logs `asset_check_failed`, then re-raises | Pass the exception through unlogged; have each check catch its own errors | A raised check would otherwise be only a traceback in the log. Catching per check is easy to forget; one place in the wrapper covers every check. |
| Where alerting is applied | At registration, to every check | A decorator each check must remember | A check that someone forgot to wrap fails silently. Applying it where checks are registered makes an unwrapped check impossible. |
| Severity on the result | Each result carries its severity | Severity only on the check's declaration | A WARN check must be able to return an ERROR for a missing table, so the result has to be able to differ from the declared severity. |
| Metadata contents | Counts, aggregates and short strings | Free-form values including sample rows | Results are logged, and logs must carry no row values (HLD). |
| Stopped-rebuild detection | A table-freshness check per table, on file modification time | A marker file per run; comparing against the newest data in the table | The file's own timestamp needs no extra state (*Derive, don't remember*), and a day with nothing new still rewrites the table, so data recency would misfire. |
| Freshness limit | 36 hours | 24 hours; 48 hours | 24 pages on a single late or missed run, which the next run repairs unaided. 48 sits on the boundary of the second miss and would page on the third. |

## References

- `src/sluice/checks/` (`result.py`, `alerting.py`, `table_freshness.py`)
- [Runner](../../runner/runner-design.md): registers checks, runs them and logs every result
- `docs/intent/silver/` and `docs/intent/gold/`: each layer's checks
