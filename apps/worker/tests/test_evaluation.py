import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from wbgt_worker.evaluation import evaluate_replays, load_manifest

from wbgt_pilot.event_store import EventStore
from wbgt_pilot.events import Event, EventState, EventType


def test_replay_evaluation_uses_hashed_recording_ground_truth_and_persisted_events(
    tmp_path: Path,
) -> None:
    start = datetime(2026, 8, 7, tzinfo=UTC)
    recording = tmp_path / "fall-replay.mp4"
    recording.write_bytes(b"recorded-field-evidence")
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "scenarios": [
                    {
                        "name": "confirmed-fall",
                        "recording": str(recording),
                        "sha256": hashlib.sha256(recording.read_bytes()).hexdigest(),
                        "source_id": "camera-01",
                        "started_at": start.isoformat(),
                        "ended_at": (start + timedelta(hours=10)).isoformat(),
                        "falls": [{"onset_at": (start + timedelta(seconds=10)).isoformat()}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    event = (
        Event.new(EventType.FALL, "camera-01", start + timedelta(seconds=12))
        .transition(EventState.MODEL_CONFIRMED)
        .transition(EventState.ACTIVE)
    )
    store = EventStore(tmp_path / "events")
    store.create(event, idempotency_key="evaluated-fall")

    metrics = evaluate_replays(load_manifest(manifest_path), store)

    assert metrics.sensitivity == 1.0
    assert metrics.false_alerts_per_camera_hour == 0.0
    assert metrics.p95_confirmation_latency_seconds == 2.0
    assert metrics.decision == "pass"
    store.close()


def test_replay_evaluation_is_no_go_when_ground_truth_fall_is_missed(tmp_path: Path) -> None:
    start = datetime(2026, 8, 7, tzinfo=UTC)
    recording = tmp_path / "missed-fall.mp4"
    recording.write_bytes(b"missed-recorded-field-evidence")
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "scenarios": [
                    {
                        "name": "missed-fall",
                        "recording": str(recording),
                        "sha256": hashlib.sha256(recording.read_bytes()).hexdigest(),
                        "source_id": "camera-01",
                        "started_at": start.isoformat(),
                        "ended_at": (start + timedelta(hours=1)).isoformat(),
                        "falls": [{"onset_at": (start + timedelta(seconds=10)).isoformat()}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    store = EventStore(tmp_path / "events")

    metrics = evaluate_replays(load_manifest(manifest_path), store)

    assert metrics.false_negatives == 1
    assert metrics.decision == "no_go"
    store.close()
