# WBGT Field Pilot

Local field-pilot foundation for fall alerting and outdoor heat-risk screening.

## Development

Configure the local environment file, then start the complete local stack with one supervised
command:

```sh
./scripts/run-dev.sh
```

The launcher starts MediaMTX, FastAPI, Vite, and the fall worker on their fixed ports. It refuses
to create duplicate API or web processes. Press `Ctrl+C` to stop the processes it started; a
MediaMTX container that was already running is left running.

## Supervisor Dashboard

The authenticated Carbon dashboard is implemented under `apps/web/src/`; its protected
API contracts are owned by `apps/api/src/wbgt_pilot/app.py`. Acknowledgement records the
supervisor and time after a physical check; notification delivery never counts as
acknowledgement. Indoor heat, delivery, or preview inputs that are not configured remain visibly
unavailable instead of being replaced with simulated values.

The dashboard uses authenticated REST for authoritative state and an authenticated
server-sent event stream for prompt event updates. Reconnects resume from `Last-Event-ID`;
the periodic REST refresh remains the recovery path after a missed or invalid stream.

## Notification Delivery

After approving a private authenticated ntfy topic, set `NTFY_ENDPOINT` and
`NTFY_TOKEN`, then run the durable outbox dispatcher in a second process. An access token
is optional only for a loopback self-hosted endpoint:

```sh
set -a; source .env; set +a
PYTHONPATH=apps/api/src uv run python apps/api/run_notification_dispatcher.py
```

The dispatcher leases persisted outbox work, honors `Retry-After`, retries transient
failures with bounded backoff, and exposes exhausted/permanent failures for manual retry
in the local dashboard. ntfy receives only a generic text wake-up; event identifiers,
site/camera details, snapshots, people data, stream credentials, and dashboard links stay
local. Event persistence and acknowledgement do not depend on notification availability.

## Outdoor Heat Screening

The default `SITE_ENVIRONMENT=indoor` reports WBGT unknown until a colocated sensor exists.
For an approved outdoor site, configure server-side coordinates and the conservative profile:

```sh
SITE_ENVIRONMENT=outdoor
SITE_LATITUDE=10.82
SITE_LONGITUDE=106.63
HEAT_WORKLOAD=moderate
HEAT_ACCLIMATIZATION=unacclimatized
HEAT_CLOTHING=work_clothes
```

The API validates Open-Meteo location, age, units, and physical ranges, then uses ECMWF
thermofeel's Liljegren model. Results are labelled `Estimated WBGT`, retain raw provenance,
and cannot automatically lower a previously raised heat state. Missing, stale, or invalid
inputs return unknown with maximum predefined controls or manual measurement. This remote
estimate is not a substitute for a calibrated colocated WBGT meter.

To use a hardware adapter that writes a current calibrated measurement atomically, configure
`MEASURED_WBGT_PATH` to its local JSON output. The record must contain `source_id`, timezone-aware
`observed_at` and `calibrated_at`, plus `natural_wet_bulb_c`, `globe_temperature_c`, and
`dry_bulb_c`. Stale input or calibration reports unknown; it never falls back silently to remote
weather.

## Fall Worker

Start the worker after MediaMTX has a camera publisher. The fall class must be supplied
explicitly because class numbers are checkpoint-specific; validation of the currently
evaluated checkpoint identified class `0` as the fall class. Pass the private reader URL
directly so credentials are not stored in code:

```sh
set -a; source .env; set +a
PYTHONPATH=apps/api/src:apps/worker uv run python apps/worker/run_fall_worker.py \
  --model /Users/sonnt/Downloads/source_code/weights/fall_detection_best.pt \
  --fall-class-id 0 \
  --stream-url "rtsp://${MTX_READER_USER}:${MTX_READER_PASSWORD}@127.0.0.1:8554/camera-01"
```

Use `--replay --stream-url /path/to/recording.mp4` for a finite recorded run. The
worker keeps weights and stream credentials outside the repository; its executable
contracts and replay-focused tests live under `apps/worker/wbgt_worker/` and
`apps/worker/tests/`. Source health and event snapshots are written under the configured
local data directory and exposed only through authenticated API routes.

## Media Runtime

1. Copy `.env.example` to `.env` and replace both MediaMTX passwords.
2. Set `LAN_IP` to the pilot Mac's Wi-Fi address on the isolated pilot LAN. On macOS,
   `ipconfig getifaddr en0` usually prints it.
3. Start `docker compose up -d mediamtx`.

Publish to
`rtsp://<publisher-credentials>@LAN_IP:8554/camera-01`. Plain RTSP exposes credentials and
video to interception, so use it only on a trusted private Wi-Fi network and never expose
port 8554 through the router. The management API and WHEP signaling endpoint remain
loopback-only. The authenticated FastAPI route proxies WebRTC signaling, while browser media
travels directly over UDP port 8189 on the trusted LAN. Keep that UDP port firewalled to the
pilot LAN.

The dashboard intentionally shows the raw WebRTC preview plus worker health and confirmed
fall alerts. It does not draw browser-side candidate boxes. This phone-camera pilot keeps
the MediaMTX boundary so a future pre-installed CCTV source can replace the publisher without
changing the dashboard or fall-event contracts. That CCTV adapter must supply a
browser-compatible stream (H.264 baseline/main without B-frames is the safest pilot profile)
or transcode at the adapter boundary; camera codec qualification remains part of field testing.

## Safety Boundary

This software is not a medical device and does not determine worker fitness,
work authorization, or emergency response. A human safety process remains required.

The current field decision is **NO-GO** until the evidence and signatures in the
[evaluation gates](docs/evaluation-and-go-no-go.md) and [pilot runbook](docs/pilot-runbook.md)
are complete. See [system architecture](docs/system-architecture.md) for runtime authority and
failure boundaries.
