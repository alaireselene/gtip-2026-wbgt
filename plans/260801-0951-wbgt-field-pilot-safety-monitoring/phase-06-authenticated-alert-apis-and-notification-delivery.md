---
title: "Phase 6: Authenticated alert APIs and notification delivery"
phase: 6
status: completed
priority: P1
dependencies: [3, 4, 5]
---

# Phase 6: Authenticated alert APIs and notification delivery

## Overview

Expose authenticated APIs/SSE and deliver text-only ntfy alerts from the durable outbox.

## Requirements

- API exposes current monitoring state, event history/detail, acknowledgement, settings, and device health.
- Notification requests never contain images, worker identity, medical data, or stream credentials.

## Related Code Files
- Implemented: `apps/api/src/wbgt_pilot/app.py`, `apps/api/src/wbgt_pilot/event_store.py`, `apps/api/src/wbgt_pilot/notifications.py`, `apps/api/run_notification_dispatcher.py`, `apps/api/tests/`, and `apps/web/src/`.

## Implementation Steps

1. Define versioned response schemas and authenticated REST/SSE routes.
2. Implement secondary ntfy wake-up adapter using authenticated/self-hosted provider where approved; no event/site/worker metadata or deep links in third-party payload.
3. Process outbox as at-least-once with leases, `Retry-After`, terminal/manual-retry state, local alarm on exhausted delivery, and authoritative REST resync/Last-Event-ID SSE recovery.
4. Test unauthorized routes, replayed sessions, retry/restart duplicate delivery, missed/reordered SSE, intercepted/unavailable push, and subscriber-visible state changes.

## Todo

- [x] Local persistence succeeds even when ntfy is offline.

## Success Criteria

Supervisor sees local active alerts even through internet failure; delivery attempts recover or expose actionable failure.

## Completion Evidence

- REST, SSE, delivery health, and manual retry routes require authenticated sessions; state-changing routes also require CSRF.
- Versioned event/delivery payloads expose authoritative local state without returning provider credentials.
- SQLite outbox claims use atomic leases, survive restart, honor `Retry-After`, bound transient backoff, and expose terminal failures for manual retry.
- ntfy receives one generic text-only wake-up with no event, site, camera, person, medical, snapshot, stream, or deep-link data.
- `Last-Event-ID` recovery uses durable ordered change records; the dashboard retains periodic REST resync and applies subscriber-visible SSE updates.
- Final validation: Ruff passed, 65 Python tests passed, frontend typecheck passed, and the production frontend build passed.
