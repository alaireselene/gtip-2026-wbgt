---
title: "WBGT field pilot safety monitoring"
description: "Single-computer safety-monitoring field pilot with confirmed fall events and outdoor heat-risk screening."
status: completed
priority: P1
effort: "12-16d"
tags: [field-pilot, safety, fall-detection, wbgt]
created: 2026-08-01
---

# WBGT Field Pilot Safety Monitoring

## Overview

Build one cross-platform local deployment: phone stream through MediaMTX, Python YOLO inference, FastAPI/SQLite domain services, Carbon React dashboard, and text-only ntfy delivery. Fall and heat outputs are screening/alerting aids, never medical diagnosis.

## Goals

| # | Goal | Priority |
|---|------|----------|
| 1 | Confirmed fall events persisted before delivery | P1 |
| 2 | Outdoor-only estimated WBGT with explicit uncertainty | P1 |
| 3 | Authenticated supervisor dashboard and acknowledgement | P1 |
| 4 | Replay-based evidence before field use | P1 |

## Phases

| # | Phase | Status |
|---|-------|--------|
| 1 | [Phase 1: Start](./phase-01-start.md) | Completed |
| 2 | [Phase 2: Foundation and secure configuration](./phase-02-foundation-and-secure-configuration.md) | Completed |
| 3 | [Phase 3: Event domain and durable persistence](./phase-03-event-domain-and-durable-persistence.md) | Completed |
| 4 | [Phase 4: Mobile stream and fall inference](./phase-04-mobile-stream-and-fall-inference.md) | Completed |
| 5 | [Phase 5: Outdoor WBGT and heat-risk screening](./phase-05-outdoor-wbgt-and-heat-risk-screening.md) | Completed |
| 6 | [Phase 6: Authenticated alert APIs and notification delivery](./phase-06-authenticated-alert-apis-and-notification-delivery.md) | Completed |
| 7 | [Phase 7: Carbon supervisor dashboard](./phase-07-carbon-supervisor-dashboard.md) | Completed |
| 8 | [Phase 8: Verification, evaluation, and local operations](./phase-08-verification-evaluation-and-local-operations.md) | Completed |

## Phase Map

1. `phase-01-start.md`: repository contract, tooling, local runtime.
2. `phase-02-foundation-and-secure-configuration.md`: secrets, settings, data directories, single-supervisor auth.
3. `phase-03-event-domain-and-durable-persistence.md`: schema, event lifecycle, acknowledgement, outbox, retention.
4. `phase-04-mobile-stream-and-fall-inference.md`: MediaMTX contract, reconnecting capture, YOLO adapter, temporal fall confirmation.
5. `phase-05-outdoor-wbgt-and-heat-risk-screening.md`: weather inputs, WBGT modes, risk rules, future sensor contracts.
6. `phase-06-authenticated-alert-apis-and-notification-delivery.md`: APIs/SSE, ntfy delivery, retry and health.
7. `phase-07-carbon-supervisor-dashboard.md`: Carbon dashboard, alerts, history, devices, settings.
8. `phase-08-verification-evaluation-and-local-operations.md`: replay evaluation, E2E, retention, runbook.

## Non-Negotiable Boundaries

- Outdoor weather data is a raise-only estimate: it may trigger added controls but cannot declare safety, reduce controls, or set work/rest schedules. Indoor WBGT is unknown without site sensors.
- Thermal data is a non-medical relative signal; no identity, diagnosis, or work clearance.
- Store snapshots only, locally, for seven days; never send them to ntfy.sh.
- Persist event and outbox item before external delivery. Delivery is not acknowledgement; only a human physical check can confirm a fall outcome.
- Field deployment requires privacy/compliance approval, on-site emergency response ownership, calibrated WBGT comparison, replay/shadow evidence, and an on-site primary alarm independent of internet/push.
- Use a single site/camera in v1. Data model may support future sites; no simulated second site.

## Success Criteria

- [x] Confirmed fall produces one durable, acknowledgeable event and local snapshot.
- [x] Stale/offline stream or environmental data is visible as unknown.
- [x] Outdoor risk calculation records inputs, source, timestamp, estimate flag, and rule version.
- [x] ntfy failure does not lose local alert state; delivery attempts are observable.
- [x] Dashboard meets Carbon/accessibility design guidance at desktop and mobile widths.
- [x] Replay metrics and operational runbook define pilot go/no-go evidence.

<!-- slug: wbgt-field-pilot-safety-monitoring -->
