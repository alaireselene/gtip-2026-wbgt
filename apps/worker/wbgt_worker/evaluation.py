from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from wbgt_pilot.event_store import EventStore
from wbgt_pilot.events import EventType


class GroundTruthFall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    onset_at: datetime


class ReplayScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    recording: Path
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_id: str = Field(min_length=1, max_length=128)
    started_at: datetime
    ended_at: datetime
    falls: list[GroundTruthFall]

    @model_validator(mode="after")
    def validate_window(self) -> ReplayScenario:
        timestamps = [self.started_at, self.ended_at, *(fall.onset_at for fall in self.falls)]
        if any(value.tzinfo is None for value in timestamps):
            raise ValueError("replay timestamps must include a timezone")
        if self.ended_at <= self.started_at:
            raise ValueError("replay end must follow start")
        if any(not self.started_at <= fall.onset_at <= self.ended_at for fall in self.falls):
            raise ValueError("fall ground truth must be inside the replay window")
        return self


class ReplayManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenarios: list[ReplayScenario] = Field(min_length=1)


@dataclass(frozen=True, slots=True)
class ReplayMetrics:
    recording_count: int
    camera_hours: float
    true_falls: int
    detected_falls: int
    false_negatives: int
    false_alerts: int
    sensitivity: float | None
    false_alerts_per_camera_hour: float
    p95_confirmation_latency_seconds: float | None
    decision: str


def load_manifest(path: Path) -> ReplayManifest:
    try:
        manifest = ReplayManifest.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as exc:
        raise ValueError("invalid replay ground-truth manifest") from exc
    for scenario in manifest.scenarios:
        digest = hashlib.sha256(scenario.recording.read_bytes()).hexdigest()
        if digest != scenario.sha256:
            raise ValueError(f"recording hash mismatch: {scenario.name}")
    return manifest


def evaluate_replays(
    manifest: ReplayManifest,
    event_store: EventStore,
    *,
    matching_window: timedelta = timedelta(seconds=10),
) -> ReplayMetrics:
    events = [event for event in event_store.list_recent() if event.event_type is EventType.FALL]
    camera_seconds = 0.0
    truth_count = 0
    detected = 0
    false_alerts = 0
    latencies: list[float] = []
    for scenario in manifest.scenarios:
        start = scenario.started_at.astimezone(UTC)
        end = scenario.ended_at.astimezone(UTC)
        camera_seconds += (end - start).total_seconds()
        scenario_events = [
            event
            for event in events
            if event.source_id == scenario.source_id and start <= event.observed_at <= end
        ]
        unmatched = set(event.event_id for event in scenario_events)
        for fall in sorted(scenario.falls, key=lambda item: item.onset_at):
            truth_count += 1
            onset = fall.onset_at.astimezone(UTC)
            candidates = [
                event
                for event in scenario_events
                if event.event_id in unmatched
                and onset <= event.observed_at <= onset + matching_window
            ]
            if not candidates:
                continue
            match = min(candidates, key=lambda event: event.observed_at)
            unmatched.remove(match.event_id)
            detected += 1
            latencies.append((match.observed_at - onset).total_seconds())
        false_alerts += len(unmatched)
    camera_hours = camera_seconds / 3600
    sensitivity = detected / truth_count if truth_count else None
    false_rate = false_alerts / camera_hours if camera_hours else math.inf
    p95 = _nearest_rank(latencies, 0.95)
    passes = (
        sensitivity is not None
        and sensitivity >= 0.95
        and false_rate <= 0.1
        and p95 is not None
        and p95 <= 3.0
        and detected == truth_count
    )
    return ReplayMetrics(
        recording_count=len(manifest.scenarios),
        camera_hours=camera_hours,
        true_falls=truth_count,
        detected_falls=detected,
        false_negatives=truth_count - detected,
        false_alerts=false_alerts,
        sensitivity=sensitivity,
        false_alerts_per_camera_hour=false_rate,
        p95_confirmation_latency_seconds=p95,
        decision="pass" if passes else "no_go",
    )


def _nearest_rank(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[index]
