---
phase: 1
title: "Project Bootstrap and Local Runtime"
status: completed
priority: P1
dependencies: []
---

# Phase 1: Project Bootstrap and Local Runtime

## Overview

Create the reproducible Python/React workspace and local MediaMTX runtime contract without adding domain behavior.

## Requirements

- Functional: local API, worker, UI, and MediaMTX start independently with documented commands.
- Non-functional: strict lint/type/test scripts; no secrets or model weights committed.

## Related Code Files
- Create: `pyproject.toml`, `apps/api/`, `apps/worker/`, `apps/web/`, `docker-compose.yml`, `.env.example`, `.gitignore`.
- Reference: `docs/tech-stack.md`, `docs/design-guidelines.md`.

## Implementation Steps

1. Bootstrap uv Python workspace and Bun/Vite React workspace with strict tooling.
2. Define least-privilege local data/snapshot directories, disk-space health, backup/restore, and service-supervisor startup ordering.
3. Add MediaMTX configuration with VPN or certificate-validated encrypted publish transport, path-scoped non-anonymous credentials, loopback inference, and private management ports.
4. Document development and production-shaped local startup, outage alarm, and independent emergency override.

## Todo

- [x] Tooling checks run on a clean checkout.
- [x] Media stream credentials are injected, never browser-visible.

## Success Criteria

MacOS and Linux developers can start empty services with health/restart policy; plaintext streams and exposed management endpoints are rejected.

## Completion Evidence

- An isolated source-only copy without local environment, virtual environment, package
  installation, or generated files passed locked dependency installation, Ruff, 85 tests,
  strict TypeScript, and a production build.
- Docker Compose configuration validates with required injected credentials; encrypted
  publish binds to the configured private address while plaintext inference and management
  ports bind only to loopback.
- `docs/local-operations.md` records startup order, health checks, storage, backup/restore,
  outage handling, and the independent emergency boundary.
