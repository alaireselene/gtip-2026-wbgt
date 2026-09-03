---
title: "Phase 5: Outdoor WBGT and heat-risk screening"
phase: 5
status: completed
priority: P1
dependencies: [3]
---

# Phase 5: Outdoor WBGT and heat-risk screening

## Overview

Calculate explicit outdoor estimated WBGT and conservative non-medical heat-risk states; define future real-sensor and thermal contracts.

## Requirements

- Weather estimate contains source, observed time, coordinates, raw inputs, model version, and uncertainty flag.
- Indoor without an on-site sensor and any stale/missing input yield unknown.

## Related Code Files

- API: `apps/api/src/wbgt_pilot/heat.py`, `apps/api/src/wbgt_pilot/weather.py`,
  `apps/api/src/wbgt_pilot/app.py`, `apps/api/src/wbgt_pilot/settings.py`.
- Tests: `apps/api/tests/test_heat.py`, `apps/api/tests/test_heat_api.py`,
  `apps/api/tests/test_weather.py`, `apps/api/tests/test_settings.py`.
- Dashboard: `apps/web/src/api.ts`, `apps/web/src/main.tsx`,
  `apps/web/src/supervisor-dashboard.tsx`.

## Implementation Steps

1. Fetch Open-Meteo required outdoor inputs and enforce input timestamp/location validation.
2. Implement validated outdoor WBGT model and rule table versioned by workload, acclimatization, clothing, 60-minute weighting, and hysteresis.
3. Make estimated risk raise-only; stale/unavailable/out-of-envelope data expires prior estimates and requires maximum predefined controls or manual measurement. Never infer indoor safety from outdoor weather.
4. Define interfaces for measured `Tnwb`/`Tg`/`Tdb` and aligned thermal-visible observations without hardware implementation.

## Todo

- [x] Formula, time-weighted average, stale data, and threshold boundary tests pass.

## Success Criteria

Dashboard/API can distinguish estimate from measurement, cannot label absent indoor data safe, and cannot use remote weather to lower a control.

## Completion Evidence

- `uv run ruff check .`: passed.
- `uv run pytest -q`: 81 passed; one upstream Starlette/httpx deprecation warning.
- `pnpm run check && pnpm run build`: passed; Vite production build completed.
- Authenticated API tests verify provenance, unknown-on-outage behavior, durable heat
  event creation, and outbox persistence.
- Browser CLI verification was unavailable because `agent-browser` is not installed;
  repeatable browser accessibility/responsive coverage remains tracked in Phase 7.
