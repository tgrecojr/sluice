---
parent: high-level-design
prefix: DELIVERY
---

# Delivery

## Context and Design Philosophy

How Sluice gets from a commit to a running container, and what stands between a bad change or
a bad dependency and the host. One person maintains it, so the protections are automatic and
the routine work (dependency updates, image builds, pruning) needs no attention unless
something fails.

The stance is **slow and verified over fast**: nothing published in the last seven days is
installed, nothing reaches `main` without the checks passing, and every image can be traced to
the commit and dependencies it was built from.

## Dependencies

| Package | Why |
|---|---|
| `duckdb` | Every transform, read and write |
| `pydantic`, `pydantic-settings` | Settings from the environment |
| `python-dotenv` | Loading a local `.env` for hand runs |
| `structlog`, `python-json-logger`, `rich` | The shared logger, its JSON output, and the traceback renderer that lets it leave local variables out |

Development only: `pytest`, `pytest-cov`, `pytest-env`, `pyyaml`, `ruff`.

- Managed with uv: one `pyproject.toml`, one `uv.lock`, no requirements files. Python 3.15:
  `requires-python` sets the minimum, and `.python-version` pins the exact version CI and local
  shells use.
- Every dependency is pinned exactly (`==`).
- **DuckDB upgrades are deliberate.** A new DuckDB can change query results, so its update is
  never merged automatically. A person builds the tables to a scratch root with the new
  version and compares them with the live ones (`sluice compare`) before merging.

## The seven-day cooldown

A compromised release is usually detected and withdrawn within days. Two mechanisms refuse
anything newer than seven days, because neither can enforce it for the other:

- **uv:** `exclude-newer = "7 days"` in `pyproject.toml`, applied whenever the lock is resolved.
- **Renovate:** a 7-day minimum release age from the shared preset
  (`github>chainringlabs/renovate-config`).

Renovate cannot pass its age rule to uv, so the preset exempts lock-file maintenance from its
own rule and relies on uv's setting.

Container base images on `cgr.dev` carry no release date Renovate can read, so Renovate cannot
age their digest updates. The base images are therefore taken from `chainringlabs/base-images`,
which signature-verifies and records the upstream Chainguard images daily and points the `aged`
tags at the record from three days earlier. Renovate moves the pinned digests when `aged` moves.

## Renovate

`renovate.json` extends the shared preset, which supplies: digest-pinned Docker images and
GitHub Actions, one grouped pull request for all minor and patch updates, automatic merging of
aged non-major updates, major updates labelled `major-update` and never merged automatically,
security fixes opened at once and merged when seven days old, weekly lock-file maintenance
that waits for a person, and a dependency dashboard issue.

Repository rules on top of it:

- **`duckdb` is never merged automatically** (see *Dependencies*).
- **The Chainguard Python builder and runtime images update together** in one pull request, so
  the virtual environment copied from the builder always matches the runtime's Python.
- **Sluice's own image is left alone.** The reference deployment names
  `ghcr.io/tgrecojr/sluice:latest`. Every merge to `main` publishes a new image, so a digest pin
  there would be out of date the moment it merged, and Renovate would open a pull request for
  its own last merge without end. Renovate is disabled for that image, and the reference names
  the tag only.

## Repository protections

| Setting | Value |
|---|---|
| Branch protection on `main` | A pull request is required (no approvals); status checks `test`, `Lint / Workflows`, `Supply chain / Scan` and `GitGuardian Security Checks` must pass on an up-to-date branch; no force pushes; no deletion; administrators exempt |
| Merging | Squash by convention; head branches are deleted on merge |
| Workflow token | Read-only by default; workflows cannot approve pull requests |
| Actions | Every action must be pinned to a full commit SHA; a pull request from a fork runs no workflow until the owner approves it |
| Secret scanning and push protection | On |
| Dependabot | Alerts on; security updates off, because Renovate raises them and both would duplicate every fix |

Administrators are exempt so the owner can repair a broken pipeline; routine work still goes
through pull requests.

## Workflows

Third-party actions are pinned to commit SHAs with a version comment.

| Workflow | Trigger | Does |
|---|---|---|
| `test.yml` | Every pull request | Job `test`: install from the lock, `ruff check`, `pytest`. Branch protection requires this job by name |
| `supply-chain.yml` | Every pull request, Mondays 13:00 UTC, and on demand | Calls the organization's shared scan (`chainringlabs/ci`, pinned to a commit) on the locked third-party dependencies. On a pull request OSV compares against `main` and fails only on a vulnerability the pull request introduces; the weekly run fails on any known vulnerability (OSV and `pip-audit`, both honouring `osv-scanner.toml`). Socket is advisory and skips itself when its secret is absent, as it is for pull requests opened by bots. Branch protection requires its check, `Supply chain / Scan` |
| `docker-publish.yml` | Push to `main` | Runs the same shared scan in full (any known vulnerability fails it), then calls the organization's shared publish workflow (`chainringlabs/ci`, pinned to a commit) to build, push, sign and attest the image, passing the commit SHA as a build argument |
| `ghcr-retention.yml` | Mondays 06:00 UTC, and on demand | Prunes the image package: keeps `latest` and the five most recent tagged versions, deletes untagged ones |

An allowlisted vulnerability in `osv-scanner.toml` carries a reason and an expiry date.

## The image

`ghcr.io/tgrecojr/sluice`, built from `Dockerfile` at the repository root.

- **Two stages**, built from `ghcr.io/chainringlabs/base/python-dev:aged` and
  `ghcr.io/chainringlabs/base/python:aged`, the delayed copies of Chainguard's Python images. A
  Chainguard Python builder installs the locked dependencies and the package with uv; a Chainguard
  distroless Python runtime receives only the virtual environment, which holds the installed
  package. No shell, no package manager and no build tools in the running image.
- **Non-root**, `linux/amd64` only (the host's architecture).
- **Entry point `sluice`, default command `schedule`.** The scheduler handles a stop request
  itself and supervises a single child, so the image needs no separate init process.
- **Health check:** `sluice healthcheck`, which passes when the three lake roots are usable. A
  lost mount is the failure a process-level check would miss.
- **The image knows its commit.** The build passes the git SHA in, and `sluice_run_started`
  and `sluice version` report it, so any run in the log names the code that produced it.
- **Tags:** `latest` on `main`, plus one per commit SHA.
- **Each published image is signed** with cosign (keyless), and an SPDX SBOM and SLSA build
  provenance are attested to the registry beside it. The shared publish workflow does this, so
  the signer named in the certificate is `chainringlabs/ci`'s `docker-publish.yml` at its
  pinned commit, and the source repository and ref are Sluice's. Whoever verifies the image
  (the host's configuration repository does, before it pins a digest) checks all three.
- `.dockerignore` excludes `.git/`, tests, docs and local files.

## Reference deployment

Sluice is deployed by the host's own configuration repository, not from here. This repository
ships the reference that configuration is written from, under `docs/deploy/`:

- **`compose.yaml`:** one container running `sluice schedule` with restart policy
  `unless-stopped`; `BRONZE_ROOT` mounted read-only, `SILVER_ROOT` and `GOLD_ROOT` read-write;
  the three root variables and `ENVIRONMENT=production`, so the logs are JSON; no ports and no
  secrets.
- **`grafana-alerts.yaml`:** the three alert rules of the
  [runner design](../runner/runner-design.md), including the no-data and error handling of
  "Sluice did not run".

Logs reach Loki through the host's existing container log collection, labelled with the
container's name, `sluice`. The alert rules select that label and parse the JSON lines.

## Decisions & Alternatives

| Decision | Chosen | Alternatives Considered | Rationale |
|---|---|---|---|
| Update policy | Seven-day cooldown, automatic merging of aged non-major updates | Update at once; update only by hand | At once means installing a bad release the day it ships. By hand means updates pile up until one is urgent. |
| DuckDB updates | Held for a person, verified with `sluice compare` | Treated like any dependency | It is the one dependency whose update can silently change the data. |
| Base image | Chainguard distroless Python, from the 3-day-delayed `base/python*:aged` copies | A Debian slim image; Alpine; `cgr.dev` directly (no cooldown) | Rebuilt daily with current fixes and no shell or package manager to attack. |
| Init process | None | `tini` as PID 1 | Sluice has one child at a time and handles its own stop signal; an init process would exist only to forward it. |
| Health check | Lake roots usable | Process alive; none | Docker already knows whether the process is alive. A missing or read-only mount is what would otherwise surface only as a failed run at 07:05. |
| Image verification | Signature, SBOM and provenance attested at publish | Publish unsigned | The host pulls `latest` unattended, so what it pulls should be provably this repository's build. |
| Administrators and branch protection | Exempt | Bound | A sole maintainer bound by a required check has no way to repair that check. |
| Where deployment lives | The host's configuration repository, from a reference kept here | Deploy from this repository | The host's containers, networks, mounts and alert rules are managed in one place; Sluice is one of them. |
| Supply-chain scan | The organization's shared workflow, on pull requests, weekly and before publishing | This repository's own copy, run only before publishing | The copy fell behind the shared one, and a scan that runs only on `main` reports a vulnerable dependency after it has merged. |
| Who builds and signs | The organization's shared publish workflow | A publish job kept in this repository | A copy here drifted from the shared one before. Signing in the shared workflow also means nothing in this repository can change how its image is signed. |
| Architectures | `linux/amd64` | Multi-architecture | One host. A second architecture doubles build time for nothing. |

## References

- `pyproject.toml`, `uv.lock`, `renovate.json`, `osv-scanner.toml`, `Dockerfile`,
  `.dockerignore`, `.github/workflows/`, `docs/deploy/`
- `https://github.com/chainringlabs/renovate-config`: the shared Renovate preset
- HLD: *Nothing newer than seven days is installed, and nothing reaches `main` unchecked*
