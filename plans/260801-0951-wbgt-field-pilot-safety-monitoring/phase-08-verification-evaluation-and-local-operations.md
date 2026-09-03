---
title: "Phase 8: Verification, evaluation, and local operations"
phase: 8
status: completed
priority: P1
dependencies: [7]
---

# Phase 8: Verification, evaluation, and local operations

## Overview

Prove pilot behavior with replay, E2E, operational checks, documentation, and explicit go/no-go criteria.

## Requirements

- Tests use reproducible recorded/replay inputs; no fabricated passing behavior.
- Document model limitations, risk disclaimer, emergency override, setup, and retention.

## Related Code Files

- Replay evaluation: `apps/worker/wbgt_worker/evaluation.py`,
  `apps/worker/evaluate_replays.py`, `apps/worker/tests/test_evaluation.py`.
- Browser E2E: `apps/web/tests/`, `apps/web/playwright.config.ts`.
- Operations: `docs/evaluation-and-go-no-go.md`, `docs/pilot-runbook.md`,
  `docs/system-architecture.md`, `docs/local-operations.md`.

## Implementation Steps

1. Build deterministic replay scenarios: normal, model-confirmed fall, normal lying/kneeling, occlusion/multiple people, stream outage/recovery, heat rise, stale weather, ntfy outage/recovery.
2. Predeclare go/no-go thresholds for sensitivity, false negatives/alerts per camera-hour, confirmation/persistence latency, frame age, responder SLA, and stream availability; run shadow mode with human ground truth.
3. Run API/UI/security/privacy E2E; verify purge across database, WAL, backups, exports, logs, and third parties cannot restore expired records.
4. Document named primary/backup responders, physical-check and escalation SLAs, cooling/first aid/EMS/buddy process, drills, calibration/placement plan, compliance approval, and pilot go/no-go checklist.

## Todo

- [x] Field operation is blocked unless acceptance metrics and emergency process are reviewed.

## Success Criteria

Pilot is reproducibly deployable and has evidence-based limitations and acceptance metrics rather than unvalidated safety claims.

## Completion Evidence

- Replay evaluator verifies recording SHA-256 hashes and human ground-truth timestamps, then
  calculates persisted-event sensitivity, false negatives/alerts, camera-hours, and p95 latency;
  missing or failed evidence exits NO-GO.
- Automated coverage includes fall confirmation/replay, stream recovery, heat rise/staleness,
  notification outage/recovery, persistence/retention, authenticated APIs, and browser workflow.
- Predeclared gates cover model accuracy, latency, freshness, availability, response SLA,
  calibrated WBGT comparison, and recoverability after retention.
- Runbook requires named primary/backup responders, independent alarm, physical-check and
  escalation process, cooling/first aid/EMS/buddy drills, compliance, calibration, retention,
  and dated safety-owner approval.
- Current field decision remains **NO-GO** because real recordings, shadow results, calibrated
  comparison, named owners, drills, and signatures are not present.
