# Field Pilot Tech Stack

## Decision

Use a Python modular monolith with a React/Vite dashboard. Deploy all application
components on one local computer. Run MediaMTX alongside the application as the
mobile-camera media router.

## Components

| Concern | Technology | Reason |
| --- | --- | --- |
| API and real-time updates | FastAPI | Python-native boundary for UI, inference, and device adapters. |
| Domain and validation | Pydantic v2 | Typed parsing at HTTP, device, and configuration boundaries. |
| Database | SQLite via Python `sqlite3` | One-computer durable events, alerts, sessions, health, and outbox with WAL and bounded lock waits. |
| Schema evolution | Idempotent startup migrations | Small local schema evolves by creating tables and adding missing columns before use. |
| Inference | Python, Ultralytics YOLO, OpenCV | Reuse existing fall weights and NumPy-frame inference. |
| Video routing | MediaMTX | Mobile WebRTC/WHIP or RTSP ingest, loopback RTSP for inference, WebRTC preview. |
| Dashboard | React, TypeScript, Vite | Responsive live monitoring, alert workflow, and configuration UI. |
| Browser data | REST plus Server-Sent Events | Simple local dashboard state and real-time alert/device updates. |
| Notifications | ntfy HTTP adapter | Hosted private-topic pilot alerts; replaceable self-hosted future adapter. |
| Weather source | Open-Meteo adapter | Outdoor weather inputs for explicitly labelled estimated WBGT only. |
| WBGT model | ECMWF thermofeel Liljegren | Physically based outdoor estimate; never treated as a colocated measurement. |
| Secrets | macOS Keychain in development; environment/service secrets in deployment | No credentials in source, database, or UI. |
| Tests | pytest plus Vitest | Domain/API replay coverage and dashboard unit coverage. |
| Python tooling | uv, Ruff, pytest | Reproducible environment, linting, and domain/API/worker tests. |
| Frontend tooling | pnpm, TypeScript, Vite | Locked dependencies, strict compilation, and production builds. |

## Runtime Boundaries

1. MediaMTX accepts an authenticated phone publisher on the isolated pilot LAN, exposes
   loopback RTSP to inference, and serves direct WebRTC media to the same-LAN dashboard after
   authenticated WHEP signaling.
2. The inference worker owns capture/reconnect and emits typed observations only.
3. FastAPI owns event state, persistence, alert outbox, WBGT/risk calculation, retention, and UI APIs.
4. React receives authenticated state through REST/SSE and raw WebRTC media; WHEP reader
   credentials remain server-side and no browser-side inference is performed.
5. ntfy is an outbound delivery adapter. Local event persistence succeeds before delivery is attempted.

## Data Policy

- Store only event snapshots, alert history, settings, device health, and anonymized track references.
- Delete event snapshots and alert records after seven days.
- Keep all fall/video inference local.
- Do not send images or health-like data to hosted ntfy.sh.
- Outdoor weather may produce an estimated WBGT. Indoor WBGT remains unknown until on-site sensors arrive.

## Heat-Screening Authority

- Open-Meteo supplies current temperature, humidity, surface pressure, wind, and
  instantaneous global/direct radiation in explicit SI units. See the
  [Open-Meteo forecast API](https://open-meteo.com/en/docs).
- Outdoor WBGT uses `thermofeel.calculate_wbgt_liljegren`, following the physically based
  method used by the [OSHA outdoor WBGT calculator](https://www.osha.gov/heat-exposure/wbgt-calculator).
- Workload thresholds and clothing adjustments follow
  [OSHA heat hazard recognition](https://www.osha.gov/heat-exposure/hazards).
- Remote estimates can raise controls but cannot declare safety or clear an existing raised
  state. Stale, missing, indoor, or out-of-envelope inputs are unknown.

## Deferred

- Multi-site deployment and central cloud tenancy.
- Medical diagnosis, worker identity, facial recognition, wearable biometrics, and personnel profiling.
- PTZ control, continuous video recording, ML heat-shock prediction, and self-hosted ntfy.
- Measured sensor hardware integration and thermal-visible calibration implementation.
- Direct integration and field validation against pre-installed CCTV hardware, including
  codec/profile qualification or adapter-side transcoding; the MediaMTX camera-path contract
  is retained for that future source.
