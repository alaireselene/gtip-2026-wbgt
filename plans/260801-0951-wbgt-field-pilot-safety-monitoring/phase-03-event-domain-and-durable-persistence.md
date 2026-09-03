---
title: "Phase 3: Event domain and durable persistence"
phase: 3
status: completed
priority: P1
dependencies: [2]
---

# Phase 3: Event domain and durable persistence

## Overview

Persist event state, evidence, acknowledgement, device health, outbox, and seven-day deletion using SQLite migrations.

## Requirements

- Fall and heat events have stable opaque IDs and explicit lifecycle transitions.
- Duplicate observations cannot create duplicate active events for the same source/rule window.

## Related Code Files

- Domain/persistence: `apps/api/src/wbgt_pilot/events.py`,
  `apps/api/src/wbgt_pilot/event_store.py`.
- Snapshot transaction boundary: `apps/worker/wbgt_worker/evidence.py`,
  `apps/worker/wbgt_worker/runner.py`.
- Tests: `apps/api/tests/test_event_lifecycle.py`,
  `apps/api/tests/test_event_store.py`, `apps/api/tests/test_notifications.py`,
  `apps/worker/tests/test_evidence.py`.

## Implementation Steps

1. Model sites, cameras, observations, events, acknowledgements, snapshots, delivery attempts, and health checks.
2. Implement transition rules: candidate, model-confirmed alert, active, acknowledged, human-verified/resolved; reject illegal transitions.
3. Configure SQLite WAL/busy timeout/single-writer policy; transactionally create event/outbox with idempotency keys and atomic leased delivery claims.
4. Write/fsync temporary snapshot, atomically rename, commit reference, and reconcile missing/orphan files after restart.
5. Define retention for every table, WAL, backup, log, export, and cache; test idempotency, restart recovery, concurrent acknowledgement, and deletion boundaries.

## Todo

- [x] Event and delivery histories survive restart.

## Success Criteria

One qualifying event has one active record, immutable audit details, a local snapshot reference, and a durable outbox item.

## Completion Evidence

- SQLite WAL, bounded lock waits, transactional event/outbox creation, stable opaque IDs,
  idempotency keys, leased delivery claims, and restart recovery are tested.
- Concurrent acknowledgement returns the persisted winner and records one audit change.
- Seven-day startup retention transactionally deletes expired events, outbox work, audit
  changes, and safe in-directory snapshot references.
- Snapshot staging fsyncs before atomic rename and restart reconciliation handles staged,
  missing, and orphan files.
