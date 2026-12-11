# syntax=docker/dockerfile:1.29@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# @spec DELIVERY-IMAGE-001, DELIVERY-IMAGE-002, DELIVERY-IMAGE-003, DELIVERY-IMAGE-004
# Sluice: one image, one process. Build context is the repo root:
#   docker build -t sluice .
#
# Stage 1: builder  - install the locked dependencies and the package with uv
# Stage 2: runtime  - Chainguard distroless Python; no shell, no package manager
#
# Base images come from chainringlabs/base-images: signature-verified copies of
# cgr.dev/chainguard/python, held back 3 days (`aged`). Both tags move together
# from the same daily record, so the builder's venv matches the runtime Python.

# =============================================================================
# Stage 1: Builder
# =============================================================================
FROM ghcr.io/chainringlabs/base/python-dev:aged@sha256:4ce2a816a359b0fd231a23361edaa15284143d2209bfc3e85ea4fca8a4dfc8d5 AS builder

USER root
WORKDIR /app

ENV UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never

# Dependency layer: only the lock and the manifest, so third-party dependencies cache
# independently of source changes.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# Source layer: install the package itself into the venv (not editable), so the runtime
# needs the venv and nothing else.
COPY README.md ./
COPY src src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# =============================================================================
# Stage 2: Runtime (distroless)
# =============================================================================
FROM ghcr.io/chainringlabs/base/python:aged@sha256:132d5a4bcae283946e429b5f727acd8e13188c56d8cc0dc86a9c4e4c7be50797

# The commit this image was built from; reported by `sluice version` and in every run's
# sluice_run_started line.
ARG SLUICE_GIT_SHA=unknown

LABEL org.opencontainers.image.title="sluice"
LABEL org.opencontainers.image.description="Turns a personal health data lake into silver tables and gold marts"
LABEL org.opencontainers.image.source="https://github.com/tgrecojr/sluice"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    SLUICE_GIT_SHA="${SLUICE_GIT_SHA}"

WORKDIR /app

# The virtual environment holds the dependencies and the installed package source.
COPY --chown=nonroot:nonroot --from=builder /app/.venv /app/.venv

USER nonroot

# Passes when the three lake roots are usable: a lost mount is the failure a
# process-level check would miss. Runs the binary directly; there is no shell.
HEALTHCHECK --interval=5m --timeout=15s --start-period=30s --retries=3 \
    CMD ["sluice", "healthcheck"]

# The Chainguard base image's ENTRYPOINT is `python`; replace it so CMD is a sluice command.
ENTRYPOINT ["sluice"]

# The scheduler: one full run each day at 07:05 UTC. It handles a stop request itself.
CMD ["schedule"]
