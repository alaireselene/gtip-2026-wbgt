import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wbgt_pilot.heat import MeasuredWbgtObservation, estimate_wet_bulb_c


class EnvSensorUnavailableError(RuntimeError):
    pass


class _TelemetryPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(min_length=1, max_length=64)
    temperature_c: float = Field(ge=-40, le=60)
    relative_humidity_percent: float = Field(ge=0, le=100)
    observed_at: datetime | None = None

    @model_validator(mode="after")
    def require_timezone(self) -> "_TelemetryPayload":
        if self.observed_at is not None and self.observed_at.tzinfo is None:
            raise ValueError("observed_at must include a timezone")
        return self


@dataclass(frozen=True, slots=True)
class EnvTelemetry:
    device_id: str
    temperature_c: float
    relative_humidity_percent: float
    observed_at: datetime
    received_at: datetime


def parse_telemetry(body: bytes, received_at: datetime) -> EnvTelemetry:
    payload = _TelemetryPayload.model_validate_json(body)
    observed_at = (
        payload.observed_at.astimezone(UTC) if payload.observed_at is not None else received_at
    )
    return EnvTelemetry(
        device_id=payload.device_id,
        temperature_c=payload.temperature_c,
        relative_humidity_percent=payload.relative_humidity_percent,
        observed_at=observed_at,
        received_at=received_at.astimezone(UTC),
    )


class EnvSensorStore:
    """Keeps the most recent telemetry sample from the environment sensor."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: EnvTelemetry | None = None

    def record(self, telemetry: EnvTelemetry) -> None:
        with self._lock:
            self._latest = telemetry

    def latest(self) -> EnvTelemetry | None:
        with self._lock:
            return self._latest


class EnvSensorReader:
    """Adapts fresh ESP32 temperature/humidity telemetry into a WBGT observation.

    The device reports only dry-bulb temperature and relative humidity, so the
    natural wet-bulb temperature is estimated (Stull) and the globe temperature
    is assumed to equal air temperature (indoor deployment without radiant load).
    """

    def __init__(
        self,
        store: EnvSensorStore,
        *,
        device_id: str,
        max_age: timedelta,
    ) -> None:
        self._store = store
        self._device_id = device_id
        self._max_age = max_age

    def current(self, now: datetime) -> MeasuredWbgtObservation:
        telemetry = self._store.latest()
        if telemetry is None or telemetry.device_id != self._device_id:
            raise EnvSensorUnavailableError("environment sensor telemetry missing")
        evaluated_at = now.astimezone(UTC)
        if not timedelta(0) <= evaluated_at - telemetry.observed_at <= self._max_age:
            raise EnvSensorUnavailableError("environment sensor telemetry is stale")
        wet_bulb_c = estimate_wet_bulb_c(
            telemetry.temperature_c, telemetry.relative_humidity_percent
        )
        return MeasuredWbgtObservation(
            observed_at=telemetry.observed_at,
            natural_wet_bulb_c=wet_bulb_c,
            globe_temperature_c=telemetry.temperature_c,
            dry_bulb_c=telemetry.temperature_c,
            source_id=telemetry.device_id,
            relative_humidity_percent=telemetry.relative_humidity_percent,
        )
