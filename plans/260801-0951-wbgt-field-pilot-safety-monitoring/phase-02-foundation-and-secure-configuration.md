---
title: "Phase 2: Foundation and secure configuration"
phase: 2
status: completed
priority: P1
dependencies: [1]
---

# Phase 2: Foundation and secure configuration

## Overview

Build typed settings, secret boundaries, encrypted-password supervisor login, and single-site/camera configuration.

## Requirements

- Settings validate URLs, retention, coordinates, weather mode, notification topic, and source freshness.
- One supervisor can authenticate; API and event snapshot access require a session.

## Related Code Files

- Settings/auth: `apps/api/src/wbgt_pilot/settings.py`,
  `apps/api/src/wbgt_pilot/auth.py`, `apps/api/src/wbgt_pilot/app.py`.
- Capture approval: `apps/worker/wbgt_worker/compliance.py`,
  `apps/worker/run_fall_worker.py`.
- Tests: `apps/api/tests/test_settings.py`, `apps/api/tests/test_auth.py`,
  `apps/worker/tests/test_compliance.py`.

## Implementation Steps

1. Parse environment/config into typed immutable settings at process boundary.
2. Create bootstrap-only supervisor credential flow using server-side hashed opaque sessions, rotation, idle/absolute expiry, revocation, CSRF, strict origin policy, rate limiting, and secure cookie flags.
3. Add site/camera configuration schema; hide site switcher until multiple sites are configured.
4. Add a pre-capture compliance gate: jurisdiction/controller, worker notice/consultation, DPIA, vendor/cross-border assessment, and documented approval.
5. Test invalid configuration, unauthenticated/SSE/snapshot access, session theft defenses, and secret redaction.

## Todo

- [x] No credential appears in logs, API response, or frontend bundle.

## Success Criteria

Invalid deployment configuration fails safely before monitoring begins; only authenticated supervisor reaches protected resources.

## Completion Evidence

- Typed immutable settings reject invalid retention, site/camera, outdoor coordinates,
  notification transport/authentication, and short supervisor passwords.
- Opaque hashed sessions enforce rotation, idle/absolute expiry, revocation, CSRF, origin
  checks, secure-cookie policy, and login throttling.
- Live capture requires a validated local approval record covering jurisdiction/controller,
  worker notice/consultation, DPIA, vendor/cross-border assessment, approving role, and time.
- Protected API/SSE/snapshot tests pass; generated frontend bundle scan found no configured
  credential names or test secret sentinel.
