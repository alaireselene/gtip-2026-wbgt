# Pilot Runbook

## Deployment Record

Complete every field before a field session. Blank fields mean NO-GO.

| Required owner/evidence | Recorded value |
|---|---|
| Site and jurisdiction | |
| Data controller/privacy owner | |
| Primary on-site responder | |
| Backup on-site responder | |
| Safety owner approving thresholds | |
| Compliance approval record and date | |
| Camera placement/privacy approval | |
| Calibrated WBGT meter ID, calibration date, and placement | |
| Primary independent alarm | |
| Evaluation report and recording-manifest hash | |
| Shadow shift and drill date | |
| Final decision, approver, and date | **NO-GO — not reviewed** |

## Before Start

1. Confirm the named primary and backup responders are physically present and understand that
   push delivery and dashboard acknowledgement do not replace a physical check.
2. Confirm worker notice/consultation, DPIA, vendor/cross-border review, camera placement, and
   the configured local fall worker.
3. Verify the isolated LAN and router firewall, path-scoped MediaMTX credentials, disk space,
   system time, seven-day retention, and the independent primary alarm. Confirm RTSP port 8554
   and WebRTC UDP port 8189 are not exposed beyond the pilot LAN.
4. Verify camera/worker freshness, authenticated preview, local alert persistence, delivery
   health, and unknown behavior during deliberate input disconnection.
5. Place the calibrated meter at the approved representative work location and compare it with
   outdoor estimates. Never use the remote estimate to lower controls.

## Alert Response

1. Primary alarm activates; the supervisor begins a physical check within 60 seconds.
2. Maintain buddy coverage. Do not send a lone responder into an unsafe area.
3. For a possible fall, assess scene safety, call the approved emergency number when required,
   avoid moving the person unless immediate danger requires it, and follow trained first-aid
   procedure.
4. For heat concerns, stop exposure under the approved site plan, move to cooling, provide
   trained first aid, and escalate to EMS for emergency signs. Software does not diagnose.
5. Acknowledge the local event only after the physical check begins; record outcome through the
   approved incident process outside this pilot.

## Degraded Operation

Camera/worker stale state, preview failure, disk pressure, sensor/weather unknown, local-computer
failure, or notification failure triggers the approved fallback. The independent alarm and
human process remain primary. Stop the pilot if fallback ownership or visibility is uncertain.

## End and Retention

Stop worker, API, dashboard, and MediaMTX cleanly. Verify no orphan processes remain. Review
events and delivery failures, then apply the retention check across SQLite/WAL, snapshots,
encrypted backups, exports, logs, browser artifacts, and notification providers. Any system
that can restore expired records blocks the next session.

## Go/No-Go Checklist

- [ ] Every deployment-record field is complete and signed.
- [ ] Replay and shadow evidence meets every predeclared threshold.
- [ ] Calibrated WBGT comparison meets its error bounds.
- [ ] Privacy/compliance approval and worker notice remain current.
- [ ] Primary/backup response, cooling/first aid/EMS, buddy, and outage drills pass.
- [ ] Retention and third-party deletion verification pass.
- [ ] Safety owner explicitly records GO. Until then, the decision remains NO-GO.
