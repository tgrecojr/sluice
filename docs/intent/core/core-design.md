---
parent: high-level-design
prefix: CORE
---

# Shared core

## Context

The shared, table-agnostic code every silver table and gold mart is built from. It has three
parts:

| Component | Doc | Spec prefix | Owns |
|---|---|---|---|
| Lake helpers | [silver/silver-design.md](silver/silver-design.md) | `CORE-SILVER` | `sluice.lake`: the DuckDB connection, the sidecar-safe bronze reader, the JSON-path and dedup SQL idioms, the `protected_root`-guarded atomic Parquet writer |
| Check helpers | [checks/checks-design.md](checks/checks-design.md) | `CORE-CHECKS` | `sluice.checks`: the check result type, `alerting_check` (ERROR-check paging), `table_freshness_check` |
| Runtime | [runtime/runtime-design.md](runtime/runtime-design.md) | `CORE-RUNTIME` | `sluice.config` (the three lake roots) and `sluice.logging_config` (the shared logger and its no-locals guarantee) |

Each table decides **how** it uses these: which bronze collections it reads, its dedup key and
recency, which checks it carries and at what severity. Those choices are recorded in the
table's own design under `docs/intent/silver/` or `docs/intent/gold/`, and so is the reason for
any logic a table carries in place of a shared helper. The core docs define
only what the shared code guarantees.

The bronze files the lake helpers read are written outside this repository by WearStream, to
the layout the HLD records as a read contract (HLD: *Bronze is an external, read-only input*).
A change to that layout is a cross-system change: it reaches the bronze reader before any table.

**Contracts flow one way.** Silver, gold and the runner depend on core; core never depends on
a table or on the runner. A change to a core guarantee is a cross-segment change. Before it
lands, every spec that relies on the guarantee must be reviewed. Examples: the reader's sidecar
exclusion, which every table relies on to parse only payloads, and the 36-hour table-freshness
limit, which is sized against the runner's daily schedule.
