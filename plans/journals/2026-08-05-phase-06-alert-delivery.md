---
title: Phase 6 alert delivery
date: 2026-08-05
---

## What happened

Completed authenticated alert APIs, durable SSE cursors, and the ntfy outbox dispatcher. Focused testing caught a malformed offline mock; review then found and closed a real cross-process lease race by moving claims into `BEGIN IMMEDIATE` transactions.

## Decisions

- Local SQLite state remains authoritative through internet and SSE failures.
- Hosted ntfy requires HTTPS plus token; unauthenticated notification is accepted only for loopback self-hosting.
- Third-party payload stays generic text with no event, site, camera, person, snapshot, credential, or deep-link data.
- SSE accelerates UI updates; periodic REST resync remains the recovery authority.

## Evidence

Ruff passed, 65 Python tests passed, frontend typecheck passed, production build passed.

## Next steps

Phase 5 supplies heat events through the same generic event/outbox contract. Phase 8 validates end-to-end outage recovery and operational evidence.
