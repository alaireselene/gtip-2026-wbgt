from collections import deque
from datetime import UTC, datetime, timedelta

import numpy as np
from wbgt_worker.capture import CapturedFrame
from wbgt_worker.model import Detection, ModelIdentity
from wbgt_worker.runner import FallWorker, WorkerConfig, spatial_track_ref

from wbgt_pilot.event_store import EventStore
from wbgt_pilot.source_health import SourceHealth, SourceHealthStore


class FakeModel:
    identity = ModelIdentity("fall.pt", "a" * 64, 1, "1")

    def detect(self, _frame):
        return [Detection(5, 1, 0.9, (1, 1, 4, 4))]


class ReplayCapture:
    def __init__(self, frames) -> None:
        self._frames = deque(frames)

    def start(self) -> None:
        pass

    def next_frame(self, _after_sequence: int, timeout: float):
        del timeout
        return self._frames.popleft() if self._frames else None

    def stop(self) -> None:
        pass


def config(tmp_path) -> WorkerConfig:
    return WorkerConfig(
        source="replay.mp4",
        model=tmp_path / "fall.pt",
        data_dir=tmp_path,
        camera="camera-01",
        fall_class_id=1,
        confidence=0.7,
        evidence_count=3,
        evidence_duration=timedelta(seconds=1),
        occlusion_tolerance=timedelta(seconds=0.5),
        track_expiry=timedelta(seconds=5),
        cooldown=timedelta(seconds=30),
        stale_after=timedelta(seconds=5),
        evidence_buffer_frames=3,
        replay=True,
    )


def replay_frames():
    start = datetime(2026, 8, 5, tzinfo=UTC)
    return [
        CapturedFrame(
            index + 1,
            start + timedelta(seconds=index / 2),
            np.zeros((8, 8, 3), dtype=np.uint8),
        )
        for index in range(3)
    ]


def run_once(tmp_path) -> None:
    SourceHealthStore(tmp_path).write(
        SourceHealth(
            source_id="camera-01",
            state="stopped",
            updated_at=datetime.now(UTC),
            last_frame_at=None,
            reconnect_attempts=0,
            model_version="fall.pt",
            model_checksum="a" * 64,
        )
    )
    FallWorker(
        config(tmp_path), model=FakeModel(), capture=ReplayCapture(replay_frames())
    ).run()


def test_replay_runner_persists_one_evidenced_event_and_is_restart_idempotent(tmp_path) -> None:
    run_once(tmp_path)
    run_once(tmp_path)

    store = EventStore(tmp_path)
    events = store.list_recent()
    assert len(events) == 1
    assert events[0].model_checksum == "a" * 64
    assert events[0].confirmation_latency_seconds == 1.0
    assert events[0].track_ref.startswith("region-")
    assert events[0].snapshot_path is not None
    assert (tmp_path / events[0].snapshot_path).is_file()
    store.close()


def test_spatial_track_ref_survives_tracker_id_change_without_exposing_identity() -> None:
    first = Detection(5, 1, 0.9, (10, 20, 80, 120))
    after_restart = Detection(1, 1, 0.9, (12, 22, 82, 122))
    different_region = Detection(5, 1, 0.9, (300, 20, 380, 120))

    assert spatial_track_ref("camera-01", first) == spatial_track_ref(
        "camera-01", after_restart
    )
    assert spatial_track_ref("camera-01", first) != spatial_track_ref(
        "camera-01", different_region
    )
    assert "track" not in spatial_track_ref("camera-01", first)
