# Delivery — EARS specs

Design: [delivery-design.md](delivery-design.md). Prefix `DELIVERY`. Facets: `DEPS`
(dependencies and the cooldown), `RENOVATE`, `CI` (workflows), `IMAGE`, `DEPLOY` (the reference
deployment and alert rules).

Every spec here is about a file in this repository and is verified by a test that reads that
file. The repository protections in the design (branch protection, merge settings, secret
scanning) are GitHub settings, not files; they are recorded in the design and checked by hand.

## Dependencies and the cooldown

- [x] **DELIVERY-DEPS-001**: Every runtime and development dependency declared in `pyproject.toml` shall be pinned to one exact version with `==`.
- [x] **DELIVERY-DEPS-002**: `pyproject.toml` shall set `exclude-newer` to `7 days` under `[tool.uv]`.
- [x] **DELIVERY-DEPS-003**: `pyproject.toml` shall declare `requires-python` as `>=3.15`, and no `requirements*.txt` file shall exist in the repository.

## Renovate

- [x] **DELIVERY-RENOVATE-001**: `renovate.json` shall extend `github>chainringlabs/renovate-config`.
- [x] **DELIVERY-RENOVATE-002**: `renovate.json` shall contain a package rule matching the package `duckdb` that sets `automerge` to `false`.
- [x] **DELIVERY-RENOVATE-003**: `renovate.json` shall contain a package rule that puts every update of the two base images, `ghcr.io/chainringlabs/base/python` and `ghcr.io/chainringlabs/base/python-dev`, in one group.
- [x] **DELIVERY-RENOVATE-004**: `renovate.json` shall contain a package rule matching the package `ghcr.io/tgrecojr/sluice` that sets `enabled` to `false`, and `docs/deploy/compose.yaml` shall name that image by the `latest` tag with no digest.

## Workflows

- [x] **DELIVERY-CI-001**: The `test` workflow shall run on every pull request and contain a job named `test` that checks the lock matches `pyproject.toml` (`uv lock --check`), installs from the lock (`uv sync --frozen`), and runs `ruff check` and `pytest`.
- [x] **DELIVERY-CI-002**: Every action a workflow uses from outside this repository shall be referenced by a 40-character commit SHA.
- [x] **DELIVERY-CI-003**: The supply-chain workflow shall run on every pull request, on a weekly schedule and on manual dispatch, and shall call the organization's shared supply-chain workflow (`chainringlabs/ci`) at a pinned commit, passing the Socket key by name and marking the Socket scan advisory.
- [x] **DELIVERY-CI-004**: The publish workflow shall run on a push to `main`, and its image build job shall require a call to the same shared supply-chain workflow to have succeeded.
- [x] **DELIVERY-CI-005**: The publish workflow shall publish the image by calling the organization's shared publish workflow (`chainringlabs/ci`) at a pinned commit, which builds it for `linux/amd64`, pushes it to `ghcr.io/tgrecojr/sluice` tagged `latest` and with the commit SHA, signs the pushed digest with cosign, and attests an SPDX SBOM and build provenance for that digest to the registry; the calling job shall grant exactly the permissions that workflow needs (`contents: read`, `packages: write`, `id-token: write`, `attestations: write`, `artifact-metadata: write`).
- [x] **DELIVERY-CI-006**: The retention workflow shall run weekly and on manual dispatch, and shall keep the `latest` tag and the five most recent tagged versions of the `sluice` package and delete untagged versions.
- [x] **DELIVERY-CI-007**: Every workflow shall declare its token permissions explicitly, granting write access only to the jobs that publish, sign or prune images.

## The image

- [x] **DELIVERY-IMAGE-001**: The `Dockerfile` shall have a builder stage that installs from `uv.lock` and a runtime stage, based on a different image, that copies the virtual environment, with the package installed in it, from the builder.
- [x] **DELIVERY-IMAGE-002**: The runtime stage shall run as a non-root user, with `sluice` as its entry point and `schedule` as its default command.
- [x] **DELIVERY-IMAGE-003**: The runtime stage shall declare a health check that runs `sluice healthcheck`.
- [x] **DELIVERY-IMAGE-004**: The `Dockerfile` shall accept the git SHA as a build argument and set it in the runtime stage as the `SLUICE_GIT_SHA` environment variable, and the publish workflow shall pass the commit SHA as that argument.
- [x] **DELIVERY-IMAGE-005**: `.dockerignore` shall exclude `.git/`, `tests/`, `docs/`, `.venv/` and `.env` files.

## Reference deployment

- [x] **DELIVERY-DEPLOY-001**: `docs/deploy/compose.yaml` shall define one service that runs the image's default command with restart policy `unless-stopped`, mounts the bronze root read-only and the silver and gold roots read-write, sets `BRONZE_ROOT`, `SILVER_ROOT` and `GOLD_ROOT` to the mounted paths and `ENVIRONMENT` to `production`, and publishes no ports.
- [x] **DELIVERY-DEPLOY-002**: `docs/deploy/grafana-alerts.yaml` shall define a rule "Sluice check failing" that fires when any `asset_check_failed` line from the `sluice` container is found, held for 10 minutes.
- [x] **DELIVERY-DEPLOY-003**: `docs/deploy/grafana-alerts.yaml` shall define a rule "Sluice run failing" that fires when any `sluice_run_failed` line from the `sluice` container is found, with no hold period.
- [x] **DELIVERY-DEPLOY-004**: `docs/deploy/grafana-alerts.yaml` shall define a rule "Sluice did not run" that fires when no `sluice_run_finished` line whose trigger is `schedule` or `catch_up` has been logged by the `sluice` container in the last 26 hours, held for 15 minutes, with both its no-data state and its error state set to alerting.
