from dataclasses import dataclass
from datetime import timedelta
from hashlib import blake2s
from pathlib import Path
from typing import Protocol

from wbgt_pilot.event_store import EventStore
from wbgt_pilot.events import Event, EventState, EventType
from wbgt_pilot.source_health import SourceHealthStore, utc_now
from wbgt_worker.capture import LatestFrameCapture
from wbgt_worker.confirmation import TrackFallConfirmation
from wbgt_worker.evidence import EvidenceBuffer
from wbgt_worker.model import Detection, ModelIdentity, YoloFallModel


class FallModel(Protocol):
    identity: ModelIdentity

    def detect(self, frame): ...


class FrameCapture(Protocol):
    def start(self) -> None: ...
    def next_frame(self, after_sequence: int, timeout: float): ...
    def stop(self) -> None: ...


def spatial_track_ref(source_id: str, detection: Detection) -> str:
    """Create a non-identifying restart hint from a fall detection's image region."""
    x1, y1, x2, y2 = detection.box
    center_x = (x1 + x2) // 2 // 128
    center_y = (y1 + y2) // 2 // 128
    width = (x2 - x1) // 128
    height = (y2 - y1) // 128
    payload = f"{source_id}:{center_x}:{center_y}:{width}:{height}".encode()
    return f"region-{blake2s(payload, digest_size=8).hexdigest()}"


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    source: str
    model: Path
    data_dir: Path
    camera: str
    fall_class_id: int
    confidence: float
    evidence_count: int
    evidence_duration: timedelta
    occlusion_tolerance: timedelta
    track_expiry: timedelta
    cooldown: timedelta
    stale_after: timedelta
    evidence_buffer_frames: int
    replay: bool

    def __post_init__(self) -> None:
        if not 0 < self.confidence <= 1:
            raise ValueError("confidence must be greater than 0 and at most 1")
        if self.evidence_count < 2:
            raise ValueError("evidence_count must be at least 2")
        positive_durations = {
            "evidence_duration": self.evidence_duration,
            "occlusion_tolerance": self.occlusion_tolerance,
            "track_expiry": self.track_expiry,
            "cooldown": self.cooldown,
            "stale_after": self.stale_after,
        }
        invalid = [
            name
            for name, duration in positive_durations.items()
            if duration <= timedelta(0)
        ]
        if invalid:
            raise ValueError(f"durations must be positive: {', '.join(invalid)}")
        if self.track_expiry <= self.occlusion_tolerance:
            raise ValueError("track_expiry must exceed occlusion_tolerance")
        if self.evidence_buffer_frames < self.evidence_count:
            raise ValueError("evidence buffer must hold at least the required evidence count")


class FallWorker:
    def __init__(
        self,
        config: WorkerConfig,
        *,
        model: FallModel | None = None,
        capture: FrameCapture | None = None,
    ) -> None:
        self._config = config
        self._model = model or YoloFallModel(
            config.model, config.fall_class_id, config.confidence
        )
        self._health_store = SourceHealthStore(config.data_dir)
        self._capture = capture or LatestFrameCapture(
            source=config.source,
            source_id=config.camera,
            health_store=self._health_store,
            model_identity=self._model.identity,
            replay=config.replay,
        )
        self._confirmation = TrackFallConfirmation(
            fall_class_id=config.fall_class_id,
            evidence_count=config.evidence_count,
            evidence_duration=config.evidence_duration,
            occlusion_tolerance=config.occlusion_tolerance,
            track_expiry=config.track_expiry,
            cooldown=config.cooldown,
        )
        self._evidence = EvidenceBuffer(config.evidence_buffer_frames)
        self._events = EventStore(config.data_dir)

    def run(self) -> None:
        sequence = 0
        self._capture.start()
        try:
            while True:
                frame = self._capture.next_frame(sequence, timeout=1.0)
                if frame is None:
                    health = self._health_store.read()
                    if self._config.replay and health is not None and health.state == "stopped":
                        return
                    continue
                sequence = frame.sequence
                self._evidence.add(frame.observed_at, frame.image)
                detections = self._model.detect(frame.image)
                source_fresh = self._config.replay or (
                    utc_now() - frame.observed_at <= self._config.stale_after
                )
                confirmations = self._confirmation.observe(
                    detections, frame.observed_at, source_fresh=source_fresh
                )
                for confirmation in confirmations:
                    confirmed_detection = next(
                        detection
                        for detection in detections
                        if detection.track_id == confirmation.track_id
                        and detection.class_id == self._config.fall_class_id
                    )
                    track_ref = spatial_track_ref(
                        self._config.camera, confirmed_detection
                    )
                    previous = self._events.latest_fall_for_track(
                        self._config.camera, track_ref
                    )
                    if previous is not None and (
                        frame.observed_at - previous.observed_at < self._config.cooldown
                    ):
                        continue
                    idempotency_key = (
                        f"{self._config.camera}:fall:{track_ref}:"
                        f"{confirmation.evidence_started_at.isoformat()}"
                    )
                    event = (
                        Event.new(EventType.FALL, self._config.camera, frame.observed_at)
                        .transition(EventState.MODEL_CONFIRMED)
                        .transition(EventState.ACTIVE)
                    )
                    snapshot = self._evidence.stage_snapshot(
                        event_id=event.event_id,
                        data_dir=self._config.data_dir,
                        detections=detections,
                        track_id=confirmation.track_id,
                    )
                    event = event.with_inference_evidence(
                        snapshot_path=str(snapshot.relative_path),
                        model_version=self._model.identity.version,
                        model_checksum=self._model.identity.checksum,
                        confirmation_latency_seconds=confirmation.latency_seconds,
                        track_ref=track_ref,
                    )
                    try:
                        stored = self._events.create(event, idempotency_key=idempotency_key)
                    except Exception:
                        snapshot.discard()
                        raise
                    if stored.event_id == event.event_id:
                        snapshot.commit()
                    else:
                        snapshot.discard()
        finally:
            self._capture.stop()
            self._events.close()
