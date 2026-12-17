# Sluice

## Overview

Sluice is a self-hosted, self-scheduling container that turns one person's raw health lake
into tables that answer their own questions. Once a day it reads **bronze** (raw Whoop and
Garmin responses written by WearStream), rebuilds **silver** (typed, deduplicated Parquet)
and **gold** (analysis marts) in full with DuckDB, runs every data-quality check, and logs
what it did. It has no UI, no database and no listening port; the Parquet files are the
product and the log is the record. Design: `docs/high-level-design.md`.

This is a personal implementation, not a reusable product. Don't add configurability for
other users.

## Tech Stack

- Language: Python 3.15; `requires-python` in `pyproject.toml` sets the minimum, and `.python-version` pins the exact version CI and local shells use; managed with uv (one `pyproject.toml`, one `uv.lock`, no requirements files)
- Transforms: DuckDB over Parquet and raw JSON files; no transactional database
- Config: pydantic-settings; logging: structlog
- Lint and format: Ruff; tests: pytest with coverage
- Runtime: Chainguard distroless Python image, non-root, `linux/amd64`
- Storage: local filesystem only (`BRONZE_ROOT` read-only, `SILVER_ROOT`, `GOLD_ROOT`)

## Commands

- `uv sync --frozen` — install from the lock
- `uv lock --check` — the lock matches `pyproject.toml`
- `uv run ruff check --no-cache` — lint
- `uv run pytest` — run tests (with coverage)
- `sluice schedule` — the container entry point: one full run each day at 07:05 UTC
- `sluice run [--only <table>...]` — one run by hand: all tables, or the named tables and everything downstream
- `sluice checks` — run every check, build nothing
- `sluice compare <left> <right>` — compare two layer roots file by file
- `sluice healthcheck`, `sluice version`

## Architecture

See the Components table in `docs/high-level-design.md`. One package, `sluice`, with the
layers as its structure: `sluice.lake` and `sluice.checks` (shared helpers), `sluice.config` and
`sluice.logging_config`, `sluice.silver`, `sluice.gold`, and `sluice.runner`. Silver and gold depend on the helpers, never the reverse; the runner
knows tables and checks only through what they register.

## Hard constraints

- **No orchestrator, no database, no scheduler library.** No Dagster, Postgres, SQLAlchemy
  or APScheduler. See `docs/decisions/no-orchestrator.md`.
- **Bronze is read-only and owned by WearStream.** Never write under `BRONZE_ROOT`, and never
  capture from Whoop or Garmin here: two refreshers on one Whoop grant revoke it.
- **Layers are rebuildable.** Silver and gold fully overwrite their Parquet each run and
  never write under the layer below (the writer's `protected_root` guard enforces it).
- **Bronze partitions are UTC fetch-slices, not local days.** Local-day semantics are applied
  in silver at read time over the payload's own timestamps.
- **Single user.** No multi-user or tenant scaling.
- **Logs carry no row values and no local variables.**
- **DuckDB is pinned `==`.** An upgrade is deliberate and checked against existing tables.

## Environment Variables

`BRONZE_ROOT` (read-only), `SILVER_ROOT`, `GOLD_ROOT`. See `.env.example`. No secrets.
Never commit `.env`.

## LID
- Mode: Full
- Version: 1.4.7

## Linked-Intent Development (MANDATORY)

**Consult the `linked-intent-dev` skill for ALL code changes.** All changes flow through the arrow of intent in one direction:

```
HLD → LLDs → EARS → Tests → Code
```

- **All changes**: consult the `linked-intent-dev` skill if your harness provides it; otherwise read `docs/lid/workflow.md` before making changes, and if it is missing and `## LID` records no decline, offer the user once to add it from https://raw.githubusercontent.com/jszmajda/lid/v1.4.7/plugins/linked-intent-dev/skills/update-lid/references/workflow-doc.md (on decline, add `- Workflow doc: declined` to `## LID`). The workflow in one line: HLD check → LLD → EARS specs → edge audit → failing tests first → code — inspected at each phase.
- **Bug fixes**: walk the arrow like any other change — find where behavior diverged from intent and cascade from there. No short-circuit.

Each phase's output is inspected — by the user or an inspector they name — before the next begins; ambiguous spec readings go back to the user. **Docs carry current intent, written to be read cold** — write each doc as if authored fresh today, from current intent alone: no narration of how it changed, no meaning that needs the conversation that produced it, no rebuttals to questions only a past discussion raised. Rationale, considered alternatives, and constraints a fresh author would independently write stay; record rejected alternatives and why in the LLD's Decisions & Alternatives table, not as asides in body prose.

**Memory vs. intent.** Before saving durable project knowledge to agent or tool memory, test whether it is project *intent* — would a fresh agent, in any tool, next session, need it to build this system correctly? If yes, record it in the arrow (HLD / LLD / EARS / decision doc), which travels and cascades — not in private, per-tool memory, where intent escapes the arrow. Knowledge about the user or how they like to work stays in memory.

### Navigation

| What you need | Where to look |
|---|---|
| High-level design | `docs/high-level-design.md` |
| Design tree (sub-HLDs, LLDs, their specs) | `docs/intent/` — one folder per node |
| EARS specs | beside each design doc as `{node}-specs.md` in the node's folder under `docs/intent/` |
| Decision docs | `docs/decisions/` (project-level) and `docs/intent/<segment>/decisions/` |

### Terminology

- **HLD**: High-Level Design — single project-level doc at `docs/high-level-design.md`.
- **LLD**: Low-Level Design — detailed component design doc in `docs/intent/`. The design layer is a recursive tree: the root is the HLD, leaf LLDs own EARS, and a component deep enough to outgrow one doc becomes a sub-HLD (HLD-shaped, owns no EARS) with children beneath it. "HLD" and "LLD" are roles by position; depth-2 (one HLD over flat leaf LLDs) is the default.
- **EARS**: Easy Approach to Requirements Syntax — structured one-line requirements beside each design doc as `{node}-specs.md` in the node's folder under `docs/intent/`. IDs are path-concatenated — the root-to-leaf path of the owning segment plus a number — so a prefix grep gathers a subtree. Markers: `[x]` implemented, `[ ]` active gap, `[D]` deferred.
- **Arrow**: the unidirectional chain from vision to code (HLD → LLDs → EARS → Tests → Code). Strictly a DAG of intent.
- **Arrow segment**: the territory owned by one leaf LLD — the LLD itself plus the specs, tests, and code that cite its EARS IDs. The boundary is the leaf prefix. Within-segment cascade is free; across-segment cascade pauses.
- **Cascade**: propagating a change downstream through the arrow so adjacent levels stay coherent.

### Code annotations

Annotate code and tests with `@spec` comments citing EARS IDs:

```
# @spec SILVER-SLEEP-JOIN-003
```

Place the annotation at the *entry point of the behavior's implementation graph* — the topmost function or module owning the specified behavior, not every helper. Tests follow the same rule: annotate the test that directly exercises the spec, not every inner assertion.
