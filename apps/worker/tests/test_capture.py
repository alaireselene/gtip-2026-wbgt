import threading
import time
from collections import deque
from math import nan

import numpy as np
from wbgt_worker.capture import LatestFrameCapture
from wbgt_worker.model import ModelIdentity

from wbgt_pilot.source_health import SourceHealth, SourceHealthStore


class FakeCapture:
    def __init__(self, opened: bool, frames: list[np.ndarray]) -> None:
        self._opened = opened
        self._frames = deque(frames)
        self._position = 0

    def isOpened(self) -> bool:
        return self._opened

    def read(self):
        if self._frames:
            self._position += 1
            return True, self._frames.popleft()
        return False, np.empty((0, 0, 3), dtype=np.uint8)

    def get(self, property_id: int) -> float:
        if property_id == 5:  # cv2.CAP_PROP_FPS
            return 2.0
        if property_id == 0:  # cv2.CAP_PROP_POS_MSEC
            return (self._position - 1) * 500.0
        return 0.0

    def release(self) -> None:
        pass


class InvalidTimingCapture(FakeCapture):
    def get(self, _property_id: int) -> float:
        return nan


class BlockingCapture(FakeCapture):
    def __init__(self) -> None:
        super().__init__(True, [])
        self.released = threading.Event()

    def read(self):
        self.released.wait(timeout=2)
        return False, np.empty((0, 0, 3), dtype=np.uint8)

    def release(self) -> None:
        self.released.set()

class RecordingHealthStore:
    def __init__(self, data_dir) -> None:
        self._store = SourceHealthStore(data_dir)
        self.states: list[str] = []

    def write(self, health: SourceHealth) -> None:
        self.states.append(health.state)
        self._store.write(health)

    def read(self) -> SourceHealth | None:
        return self._store.read()


def test_source_outage_reconnects_and_emits_latest_frame(tmp_path) -> None:
    created = 0
    image = np.zeros((4, 4, 3), dtype=np.uint8)

    def factory(_: str) -> FakeCapture:
        nonlocal created
        created += 1
        return FakeCapture(False, []) if created == 1 else FakeCapture(True, [image])

    health_store = RecordingHealthStore(tmp_path)
    capture = LatestFrameCapture(
        source="rtsps://private/camera-01",
        source_id="camera-01",
        health_store=health_store,
        model_identity=ModelIdentity("fall.pt", "a" * 64, 1, "1"),
        reconnect_initial=0.01,
        reconnect_max=0.02,
        capture_factory=factory,
    )
    capture.start()
    try:
        frame = capture.next_frame(0, timeout=1)
        assert frame is not None
        assert frame.sequence >= 1
        assert created >= 2
    finally:
        capture.stop()
    time.sleep(0.01)
    assert SourceHealthStore(tmp_path).read() is not None
    assert "stale" in health_store.states
    assert "live" in health_store.states


def test_replay_mode_preserves_every_recorded_frame(tmp_path) -> None:
    frames = [np.full((2, 2, 3), value, dtype=np.uint8) for value in range(3)]
    capture = LatestFrameCapture(
        source="replay.mp4",
        source_id="camera-01",
        health_store=SourceHealthStore(tmp_path),
        model_identity=ModelIdentity("fall.pt", "a" * 64, 1, "1"),
        replay=True,
        capture_factory=lambda _: FakeCapture(True, frames),
    )
    capture.start()
    try:
        observed = []
        sequence = 0
        for _ in frames:
            frame = capture.next_frame(sequence, timeout=1)
            assert frame is not None
            sequence = frame.sequence
            observed.append(int(frame.image[0, 0, 0]))
    finally:
        capture.stop()

    assert observed == [0, 1, 2]


def test_replay_timestamps_follow_media_time_not_decode_speed(tmp_path) -> None:
    frames = [np.zeros((2, 2, 3), dtype=np.uint8) for _ in range(3)]
    capture = LatestFrameCapture(
        source="replay.mp4",
        source_id="camera-01",
        health_store=SourceHealthStore(tmp_path),
        model_identity=ModelIdentity("fall.pt", "a" * 64, 1, "1"),
        replay=True,
        capture_factory=lambda _: FakeCapture(True, frames),
    )
    capture.start()
    try:
        captured = []
        sequence = 0
        for _ in frames:
            frame = capture.next_frame(sequence, timeout=1)
            assert frame is not None
            sequence = frame.sequence
            captured.append(frame)
    finally:
        capture.stop()

    assert (captured[-1].observed_at - captured[0].observed_at).total_seconds() == 1.0


def test_live_mode_drops_backlog_and_returns_only_latest_frame(tmp_path) -> None:
    frames = [np.full((2, 2, 3), value, dtype=np.uint8) for value in range(3)]
    created = 0

    def factory(_: str) -> FakeCapture:
        nonlocal created
        created += 1
        return FakeCapture(True, frames) if created == 1 else FakeCapture(False, [])

    capture = LatestFrameCapture(
        source="rtsps://private/camera-01",
        source_id="camera-01",
        health_store=SourceHealthStore(tmp_path),
        model_identity=ModelIdentity("fall.pt", "a" * 64, 1, "1"),
        reconnect_initial=0.1,
        capture_factory=factory,
    )
    capture.start()
    try:
        time.sleep(0.05)
        frame = capture.next_frame(0, timeout=1)
        assert frame is not None
        assert int(frame.image[0, 0, 0]) == 2
    finally:
        capture.stop()


def test_replay_invalid_timing_uses_finite_fallback_and_stops_cleanly(tmp_path) -> None:
    frames = [np.zeros((2, 2, 3), dtype=np.uint8) for _ in range(2)]
    store = SourceHealthStore(tmp_path)
    capture = LatestFrameCapture(
        source="missing-replay.mp4",
        source_id="camera-01",
        health_store=store,
        model_identity=ModelIdentity("fall.pt", "a" * 64, 1, "1"),
        replay=True,
        capture_factory=lambda _: InvalidTimingCapture(True, frames),
    )
    capture.start()
    try:
        first = capture.next_frame(0, timeout=1)
        assert first is not None
        second = capture.next_frame(first.sequence, timeout=1)
        assert second is not None
        assert second.observed_at > first.observed_at
    finally:
        capture.stop()

    assert store.read().state == "stopped"


def test_replay_origin_is_stable_for_same_recording(tmp_path) -> None:
    replay = tmp_path / "recording.mp4"
    replay.write_bytes(b"recording")
    identity = ModelIdentity("fall.pt", "a" * 64, 1, "1")

    def first_timestamp() -> object:
        capture = LatestFrameCapture(
            source=str(replay),
            source_id="camera-01",
            health_store=SourceHealthStore(tmp_path),
            model_identity=identity,
            replay=True,
            capture_factory=lambda _: FakeCapture(
                True, [np.zeros((2, 2, 3), dtype=np.uint8)]
            ),
        )
        capture.start()
        try:
            frame = capture.next_frame(0, timeout=1)
            assert frame is not None
            return frame.observed_at
        finally:
            capture.stop()

    assert first_timestamp() == first_timestamp()


def test_stop_releases_blocked_capture_and_writes_terminal_health(tmp_path) -> None:
    source = BlockingCapture()
    store = SourceHealthStore(tmp_path)
    capture = LatestFrameCapture(
        source="rtsps://private/camera-01",
        source_id="camera-01",
        health_store=store,
        model_identity=ModelIdentity("fall.pt", "a" * 64, 1, "1"),
        capture_factory=lambda _: source,
    )
    capture.start()
    time.sleep(0.02)

    capture.stop()

    assert source.released.is_set()
    assert store.read().state == "stopped"
