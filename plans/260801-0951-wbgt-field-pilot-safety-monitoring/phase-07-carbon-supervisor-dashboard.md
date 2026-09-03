---
title: "Phase 7: Carbon supervisor dashboard"
phase: 7
status: completed
priority: P1
dependencies: [6]
---

# Phase 7: Carbon supervisor dashboard

## Overview

Implement the approved Carbon desktop/mobile supervisor experience against real APIs.

## Requirements

- Monitor, alerts, history, devices, and settings follow `docs/design-guidelines.md`.
- Carbon semantics expose state by icon/text/tag; critical acknowledgement is keyboard and touch accessible.

## Related Code Files

- Dashboard: `apps/web/src/`, `apps/web/tests/`, `apps/web/playwright.config.ts`.
- Authenticated preview/heat contracts: `apps/api/src/wbgt_pilot/app.py`,
  `apps/api/src/wbgt_pilot/measured_wbgt.py`, `config/mediamtx.yml`.
- Reference: `docs/wireframe/monitoring-dashboard.html`.

## Implementation Steps

1. Build Carbon UI Shell with authenticated routing and responsive navigation.
2. Implement monitor status, live preview proxy, estimated/measured/unknown heat views, event table/detail, and acknowledgement.
3. Add history, device health, and settings screens with loading/error/offline states.
4. Test keyboard navigation, reduced motion, mobile layout, SSE reconnect, and critical alert persistence.

## Todo

- [x] Browser never receives camera, ntfy, weather, or database credentials.
- [x] Carbon shell, responsive navigation, monitoring, alert center, history, devices,
      public settings, event detail, and acknowledgement use real local APIs.
- [x] Connect authenticated SSE event updates with periodic authoritative REST resync.
- [x] Connect authenticated estimated/unknown WBGT states with periodic authoritative
      REST refresh.
- [x] Connect live preview and measured WBGT through authenticated contracts.
- [x] Add repeatable browser tests for keyboard navigation, reduced motion, mobile
      layout, reconnect behavior, and critical-alert persistence.

## Current Focus

Complete one visible local vertical slice before further domain work: supervisor login,
cookie-backed session, live monitoring state, and logout through the Vite dashboard.

The full authenticated dashboard slice is complete. Real media playback and measured values
remain dependent on the configured camera and approved calibrated hardware adapter; unavailable
inputs remain explicit rather than simulated.

## Success Criteria

Supervisor can monitor and acknowledge a real local event on desktop or mobile with Carbon-compliant accessible UI.

## Completion Evidence

- FastAPI proxies authenticated WHEP signaling only for the configured camera; MediaMTX
  signaling remains loopback-only and negotiated WebRTC media travels directly on the
  isolated LAN.
- A validated local sensor record produces `Measured WBGT`; stale measurement or calibration
  reports unknown and does not silently fall back to remote weather.
- Playwright: 4 standard tests passed against real local API/Vite servers, covering keyboard acknowledgement
  persistence, mobile order/touch sizing, reduced motion, SSE interruption visibility, and
  preview reconnect behavior independent from detection health. One opt-in integration test
  also established a live unmuted video track through MediaMTX v1.19.3, the authenticated WHEP
  proxy, and UDP ICE using a synthetic VP8 publisher.
- Strict TypeScript and Vite production build pass; the preview uses the matching vendored
  MediaMTX WebRTC reader without a separate playback dependency.
