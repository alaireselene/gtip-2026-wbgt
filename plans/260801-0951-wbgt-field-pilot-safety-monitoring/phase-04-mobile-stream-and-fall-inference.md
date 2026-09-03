---
title: "Phase 4: Mobile stream and fall inference"
phase: 4
status: completed
priority: P1
dependencies: [3]
---

# Phase 4: Mobile stream and fall inference

## Overview

Connect mobile video through MediaMTX, reuse the YOLO weights behind a typed inference adapter, and create confirmed fall observations.

## Requirements

- Capture worker owns one source, emits latest frames, and reconnects without blocking API/UI.
- Fall confirmation uses configured evidence duration/count and cooldown, not sampled single frames.

## Related Code Files
- Import/reference: `/Users/sonnt/Downloads/source_code/weights/`, `detect_fall.py`.
- Implemented: `apps/worker/wbgt_worker/`, `apps/worker/tests/`, `apps/api/src/wbgt_pilot/source_health.py`, `config/mediamtx.yml`.

## Implementation Steps

1. Define RTSP source health, frame timestamp, stale threshold, and exponential reconnect policy.
2. Wrap Ultralytics model loading/inference; validate weight class-label contract and record model version/checksum.
3. Associate detections with timestamp-based per-person state, track expiry/re-entry, occlusion/drop tolerance, camera-health gating, and restart idempotency; submit candidate/model-confirmed observations.
4. Maintain bounded evidence ring buffer; capture only event snapshots locally and test replay/video-file paths across lighting, PPE, posture, occlusion, and multiple-person cases.

## Todo

- [x] Source outage reports stale health and later recovers automatically.

## Success Criteria

Confirmed fall event latency, false-alert behavior, model version, and source health are measurable from replay and live streams.

## Completion Evidence

- Latest-frame live capture, ordered replay capture, bounded reconnect, and stale-to-live recovery are covered by automated tests.
- Temporal confirmation covers multiple tracks, cooldown, expiry/re-entry, occlusion, stale-source gating, and restart idempotency.
- Confirmed events persist model identity, checksum, latency, a bounded local snapshot, and a protected snapshot route.
- The supplied YOLO checkpoint was loaded and exercised against the supplied still-image samples. Representative replay metrics across lighting, PPE, posture, occlusion, and camera-hours remain the Phase 8 evaluation gate.
- Final validation: `uv run ruff check .`, `uv run pytest -q`, `pnpm run check`, and `pnpm run build`.
