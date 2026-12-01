# Sluice

*A channel used to wash raw earth and separate out gold.*

Sluice turns a personal health data lake into tables worth querying. Once a day it reads
**bronze** (raw Whoop and Garmin responses captured by
[WearStream](https://github.com/chainringlabs/wearstream)), rebuilds **silver** (typed,
deduplicated Parquet) and **gold** (analysis marts) in full with DuckDB, checks the results,
and logs what it did.

It is one self-scheduling container with no UI, no database and no orchestrator. It is a
personal implementation built around one person's devices and questions, not a reusable
product.

**Status:** built and tested; not yet deployed. The tables are ported from
[grecohome-dagster](https://github.com/tgrecojr/grecohome-dagster), which still runs them
until cutover.

- Design: [`docs/high-level-design.md`](docs/high-level-design.md)
- Why there is no orchestrator: [`docs/decisions/no-orchestrator.md`](docs/decisions/no-orchestrator.md)
- Port plan: [`docs/plans/port-from-grecohome-dagster.md`](docs/plans/port-from-grecohome-dagster.md)

## Configuration

Three environment variables, no secrets. See [`.env.example`](.env.example).

| Variable | Meaning |
|---|---|
| `BRONZE_ROOT` | The raw layer, written by WearStream. Mounted read-only. |
| `SILVER_ROOT` | Where silver tables are written. |
| `GOLD_ROOT` | Where gold marts are written. |

## License

MIT. See [`LICENSE`](LICENSE).
