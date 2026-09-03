from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from uuid import uuid4


class EventType(StrEnum):
    FALL = "fall"
    HEAT = "heat"


class EventState(StrEnum):
    CANDIDATE = "candidate"
    MODEL_CONFIRMED = "model_confirmed"
    ACTIVE = "active"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


@dataclass(frozen=True, slots=True)
class InvalidEventTransition(ValueError):
    current: EventState
    target: EventState

    def __str__(self) -> str:
        return f"cannot transition event from {self.current} to {self.target}"


@dataclass(frozen=True, slots=True)
class Event:
    event_id: str
    event_type: EventType
    source_id: str
    observed_at: datetime
    state: EventState
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None
    snapshot_path: str | None = None
    model_version: str | None = None
    model_checksum: str | None = None
    confirmation_latency_seconds: float | None = None
    track_ref: str | None = None

    @classmethod
    def new(cls, event_type: EventType, source_id: str, observed_at: datetime) -> "Event":
        return cls(
            event_id=f"evt_{uuid4().hex}",
            event_type=event_type,
            source_id=source_id,
            observed_at=observed_at,
            state=EventState.CANDIDATE,
        )

    def transition(self, target: EventState) -> "Event":
        match self.state, target:
            case EventState.CANDIDATE, EventState.MODEL_CONFIRMED:
                return replace(self, state=target)
            case EventState.MODEL_CONFIRMED, EventState.ACTIVE:
                return replace(self, state=target)
            case EventState.ACTIVE, EventState.ACKNOWLEDGED:
                return replace(self, state=target)
            case EventState.ACKNOWLEDGED, EventState.RESOLVED:
                return replace(self, state=target)
            case _:
                raise InvalidEventTransition(current=self.state, target=target)

    def acknowledge(self, actor: str, acknowledged_at: datetime) -> "Event":
        if self.state is not EventState.ACTIVE:
            raise InvalidEventTransition(current=self.state, target=EventState.ACKNOWLEDGED)
        return replace(
            self,
            state=EventState.ACKNOWLEDGED,
            acknowledged_by=actor,
            acknowledged_at=acknowledged_at,
        )

    def with_inference_evidence(
        self,
        *,
        snapshot_path: str,
        model_version: str,
        model_checksum: str,
        confirmation_latency_seconds: float,
        track_ref: str,
    ) -> "Event":
        if self.state is not EventState.ACTIVE:
            raise ValueError("inference evidence can only be attached to an active event")
        return replace(
            self,
            snapshot_path=snapshot_path,
            model_version=model_version,
            model_checksum=model_checksum,
            confirmation_latency_seconds=confirmation_latency_seconds,
            track_ref=track_ref,
        )
