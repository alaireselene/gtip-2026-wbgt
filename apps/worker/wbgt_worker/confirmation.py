from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from wbgt_worker.model import Detection


@dataclass(slots=True)
class TrackEvidence:
    positive_times: deque[datetime] = field(default_factory=deque)
    last_seen_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ConfirmedFall:
    track_id: int
    evidence_started_at: datetime
    confirmed_at: datetime
    evidence_count: int

    @property
    def latency_seconds(self) -> float:
        return (self.confirmed_at - self.evidence_started_at).total_seconds()


class TrackFallConfirmation:
    def __init__(
        self,
        *,
        fall_class_id: int,
        evidence_count: int,
        evidence_duration: timedelta,
        occlusion_tolerance: timedelta,
        track_expiry: timedelta,
        cooldown: timedelta,
    ) -> None:
        if evidence_count < 2:
            raise ValueError("evidence_count must be at least 2")
        if evidence_duration <= timedelta(0):
            raise ValueError("evidence_duration must be positive")
        self._fall_class_id = fall_class_id
        self._evidence_count = evidence_count
        self._evidence_duration = evidence_duration
        self._occlusion_tolerance = occlusion_tolerance
        self._track_expiry = track_expiry
        self._cooldown = cooldown
        self._tracks: dict[int, TrackEvidence] = {}
        self._last_confirmation_at: dict[int, datetime] = {}

    def observe(
        self,
        detections: list[Detection],
        observed_at: datetime,
        *,
        source_fresh: bool,
    ) -> list[ConfirmedFall]:
        self._expire_tracks(observed_at)
        if not source_fresh:
            self._tracks.clear()
            return []

        seen_tracks: set[int] = set()
        confirmations: list[ConfirmedFall] = []
        for detection in detections:
            if detection.track_id is None:
                continue
            seen_tracks.add(detection.track_id)
            evidence = self._tracks.setdefault(detection.track_id, TrackEvidence())
            evidence.last_seen_at = observed_at
            if detection.class_id != self._fall_class_id:
                evidence.positive_times.clear()
                continue
            evidence.positive_times.append(observed_at)
            while (
                evidence.positive_times
                and observed_at - evidence.positive_times[0] > self._evidence_duration * 2
            ):
                evidence.positive_times.popleft()
            if self._qualifies(detection.track_id, evidence, observed_at):
                confirmations.append(
                    ConfirmedFall(
                        track_id=detection.track_id,
                        evidence_started_at=evidence.positive_times[0],
                        confirmed_at=observed_at,
                        evidence_count=len(evidence.positive_times),
                    )
                )
                self._last_confirmation_at[detection.track_id] = observed_at
                evidence.positive_times.clear()

        for track_id, evidence in self._tracks.items():
            if (
                track_id not in seen_tracks
                and evidence.last_seen_at is not None
                and observed_at - evidence.last_seen_at > self._occlusion_tolerance
            ):
                evidence.positive_times.clear()
        return confirmations

    def _qualifies(
        self, track_id: int, evidence: TrackEvidence, observed_at: datetime
    ) -> bool:
        if len(evidence.positive_times) < self._evidence_count:
            return False
        if observed_at - evidence.positive_times[0] < self._evidence_duration:
            return False
        last_confirmation = self._last_confirmation_at.get(track_id)
        return last_confirmation is None or observed_at - last_confirmation >= self._cooldown

    def _expire_tracks(self, observed_at: datetime) -> None:
        expired = [
            track_id
            for track_id, evidence in self._tracks.items()
            if evidence.last_seen_at is not None
            and observed_at - evidence.last_seen_at > self._track_expiry
        ]
        for track_id in expired:
            del self._tracks[track_id]
            self._last_confirmation_at.pop(track_id, None)
