# Local Operations

## Startup Order

1. Copy the supplied environment template to the ignored local environment file and replace
   every placeholder.
2. Set `LAN_IP` to the pilot Mac's Wi-Fi address on the isolated pilot LAN.
3. Start MediaMTX with `docker compose up -d mediamtx` and verify
   `docker compose ps mediamtx` reports it running.
4. Start the API with `uv run uvicorn wbgt_pilot.app:app --app-dir apps/api/src` and
   verify `curl --fail http://127.0.0.1:8000/health`.
5. Start the fall worker with the command in the root README, then start the dashboard.

Authenticated RTSP is bound to the configured Wi-Fi `LAN_IP` on port 8554; it is not encrypted,
so never expose that port through the router or use it on an untrusted network. The local worker
reads the loopback RTSP address.
WHEP signaling and the management API remain loopback-only; FastAPI proxies signaling after
dashboard authentication. WebRTC media uses UDP port 8189 directly between MediaMTX and the
browser, so allow it only inside the isolated pilot LAN. Never increment ports when one is
busy; identify and stop the stale process that owns the configured port.

Start the worker with the explicitly validated `--fall-class-id` shown in the root README.
Changing the model checkpoint requires re-validating that class mapping before capture.
Before a pilot session, verify the phone/CCTV profile is browser-compatible, the dashboard
plays live motion over UDP 8189, disconnecting and reconnecting the publisher recovers the
preview, and worker health remains unavailable whenever inference is stopped. Until this is
confirmed on the actual same-LAN device and browser, live-preview recovery is unvalidated.

## Storage and Retention

The API data directory must be accessible only to the service account. API startup applies
the configured retention window transactionally to events, outbox records, audit changes, and
referenced snapshots. Check free space before each field session with `df -h ./var`; stop
capture if space is insufficient for the planned session.

For a local backup, stop the API and worker, then copy the entire data directory to encrypted
storage. Restore only while services are stopped, replace the whole directory, preserve file
permissions, and start the API first so snapshot reconciliation runs before monitoring.

## Outage and Emergency Boundary

An offline/stale camera, unavailable environmental input, or failed notification channel is
an alarm condition, not a safe state. The on-site supervisor owns the physical check and uses
the approved primary alarm and emergency process independently of this software. If local
monitoring is degraded, stop relying on the dashboard until health is restored.
