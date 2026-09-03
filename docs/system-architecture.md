# System Architecture

## Runtime Flow

1. A dedicated phone publishes authenticated RTSP on the isolated pilot LAN to MediaMTX.
   A future CCTV adapter uses the same camera path.
2. The local worker reads loopback RTSP, performs fall inference, and writes source health,
   confirmed event evidence, and one snapshot per event.
3. FastAPI owns sessions, event state, acknowledgement, retention, heat screening, the
   durable notification outbox, and authenticated dashboard contracts.
4. MediaMTX serves WHEP signaling on loopback. FastAPI authenticates and proxies signaling
   for the configured camera; negotiated WebRTC media travels directly to the browser over
   the isolated LAN.
5. React consumes authenticated REST/SSE, displays raw WebRTC video and confirmed alerts,
   and labels heat input as estimated, measured, or unavailable. It never receives MediaMTX,
   notification, database, or weather credentials.

## Authority Boundaries

- SQLite and local snapshots are the authoritative event record. Push delivery is advisory.
- A human physical check is the only acknowledgement authority.
- Remote weather is raise-only. A current calibrated colocated meter can provide measured
  WBGT; stale measurement or calibration is unknown.
- Thermal-visible interfaces are relative non-medical signals and are not implemented as a
  worker-clearance mechanism.
- Internet, dashboard, and push notifications are not the primary on-site alarm.

## Failure Behavior

- Camera, worker, weather, sensor, delivery, or preview outages are visible as unavailable or
  stale rather than normal.
- Events and delivery work persist before external notification.
- Startup reconciles snapshot files and applies bounded local retention.
- The dashboard combines SSE latency with periodic REST recovery.
- The WebRTC preview reconnects with bounded backoff and remains visibly unavailable during
  ingest or signaling failure; detection health is reported independently from playback.
