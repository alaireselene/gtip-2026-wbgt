# Evaluation and Go/No-Go

## Current Decision

**NO-GO for field operation.** Software verification is complete, but no real recording set,
shadow shift, calibrated WBGT comparison, named responder approval, or compliance sign-off is
recorded in this repository. Passing automated tests never changes this decision.

## Required Evidence Set

Use consented, access-controlled recordings representing normal work, confirmed staged falls,
lying and kneeling, partial occlusion, multiple people, camera outage/recovery, and lighting
variation. Record SHA-256 hashes and human ground-truth timestamps in the replay manifest.
Run the worker in replay mode, retain its generated SQLite event store, then execute:

```sh
PYTHONPATH=apps/api/src:apps/worker uv run python apps/worker/evaluate_replays.py \
  --manifest /path/to/ground-truth-manifest.json \
  --data-dir /path/to/replay-output
```

The evaluator exits nonzero for NO-GO and calculates sensitivity, false negatives, false alerts
per camera-hour, and p95 confirmation latency from hashed recordings and persisted events.

## Predeclared Minimum Gates

| Evidence | Minimum gate |
|---|---|
| Fall sensitivity | At least 95% overall and zero missed staged critical falls |
| False alerts | At most 0.1 per camera-hour |
| Confirmation latency | p95 at most 3 seconds |
| Persistence latency | p95 at most 1 second from confirmation |
| Source freshness | Frame age at most 5 seconds while declared live |
| Stream availability | At least 99% during each reviewed shadow shift |
| Supervisor response | Physical check initiated within 60 seconds of the primary alarm |
| Outdoor WBGT comparison | Mean absolute error at most 1 °C and maximum error at most 2 °C against a calibrated colocated meter across the approved operating envelope |
| Retention | Expired database rows, WAL content, snapshots, backups, exports, and logs are not recoverable from active systems or third parties |

The site safety owner and privacy/compliance owner must review the dataset, exclusions, ground
truth, every threshold result, and all failures. A failed or missing gate is NO-GO; thresholds
must not be changed after results are viewed without a new predeclared evaluation.

## Shadow and Drill Sequence

1. Run offline replays and archive the evaluator output with recording hashes.
2. Compare outdoor estimates with the calibrated meter without changing work controls.
3. Run a supervised shadow shift where the existing alarm/process remains primary.
4. Drill stream loss, local-computer loss, notification loss, heat escalation, physical check,
   first aid/cooling, EMS escalation, and buddy coverage.
5. Obtain dated signatures in the runbook checklist. Only then may the safety owner record GO.
