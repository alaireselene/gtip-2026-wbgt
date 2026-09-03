# WBGT Field Pilot Software Plan Completion

## Status

| Item | Result |
|---|---|
| Phases | 8/8 completed |
| Python | Ruff pass; 100 tests pass |
| Frontend | TypeScript pass; Vite production build pass |
| Browser | Playwright 4/4 standard pass; opt-in MediaMTX WHEP integration pass |
| Runtime config | Docker Compose validation pass |
| Field decision | **NO-GO — human/field evidence outstanding** |

## Final Capabilities

- Authenticated Carbon dashboard with durable acknowledgement, REST/SSE recovery,
  authenticated WHEP signaling and direct WebRTC preview, estimated/measured/unknown WBGT,
  delivery health, history, devices, and settings.
- Validated measured-WBGT file adapter with freshness/calibration gates.
- Hashed-recording replay evaluator using human ground truth and persisted event output.
- Predeclared accuracy/latency/availability/calibration/retention gates and operational runbook.

## Review Findings

- WHEP proxy restricts authentication, configured camera, loopback upstream, signaling body
  size, session ownership, and upstream session origin.
- Remote weather remains raise-only; measured data requires current calibration.
- Browser test database seeding runs before API startup, avoiding stale SQLite handles.
- The official MediaMTX v1.19.3 WebRTC reader is vendored to keep the browser protocol
  implementation aligned with the pinned media server version.
- A temporary MediaMTX v1.19.3 plus synthetic VP8 publisher smoke test established WHEP,
  loopback-authenticated signaling, UDP ICE on port 8189, and a live unmuted browser video
  track. Real phone/H.264 playback and physical disconnect/reconnect remain field gates.

## Field Blockers

- No consented hashed recording corpus or reviewed human ground truth.
- No shadow-shift metric report or calibrated colocated WBGT comparison.
- No named responders, drill record, compliance sign-off, or safety-owner GO signature.
- No verified third-party/backup deletion evidence for expired records.

## Delivery

- Commit, push, PR, and merge skipped: not authorized and repository has no committed baseline.

## Unresolved Questions

- Who are the named safety, privacy, primary-response, and backup-response owners for the field
  review? This does not block software-plan completion; it keeps field operation NO-GO.
