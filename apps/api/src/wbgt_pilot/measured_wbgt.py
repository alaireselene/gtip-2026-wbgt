import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from wbgt_pilot.heat import MeasuredWbgtObservation


class MeasuredWbgtUnavailableError(RuntimeError):
    pass


class _MeasuredPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=128)
    observed_at: datetime
    calibrated_at: datetime
    natural_wet_bulb_c: float = Field(ge=-30, le=60)
    globe_temperature_c: float = Field(ge=-30, le=100)
    dry_bulb_c: float = Field(ge=-60, le=70)

    @model_validator(mode="after")
    def require_timezone(self) -> "_MeasuredPayload":
        if self.observed_at.tzinfo is None or self.calibrated_at.tzinfo is None:
            raise ValueError("measurement timestamps must include a timezone")
        return self


class MeasuredWbgtFileReader:
    def __init__(
        self,
        path: Path,
        *,
        max_age: timedelta,
        calibration_max_age: timedelta,
    ) -> None:
        self._path = path
        self._max_age = max_age
        self._calibration_max_age = calibration_max_age

    def current(self, now: datetime) -> MeasuredWbgtObservation:
        evaluated_at = now.astimezone(UTC)
        try:
            payload = _MeasuredPayload.model_validate_json(
                self._path.read_text(encoding="utf-8")
            )
        except (OSError, ValidationError, json.JSONDecodeError) as exc:
            raise MeasuredWbgtUnavailableError("measured WBGT input unavailable") from exc
        observed_at = payload.observed_at.astimezone(UTC)
        calibrated_at = payload.calibrated_at.astimezone(UTC)
        if not timedelta(0) <= evaluated_at - observed_at <= self._max_age:
            raise MeasuredWbgtUnavailableError("measured WBGT input is stale")
        if not timedelta(0) <= evaluated_at - calibrated_at <= self._calibration_max_age:
            raise MeasuredWbgtUnavailableError("measured WBGT calibration is stale")
        return MeasuredWbgtObservation(
            observed_at=observed_at,
            natural_wet_bulb_c=payload.natural_wet_bulb_c,
            globe_temperature_c=payload.globe_temperature_c,
            dry_bulb_c=payload.dry_bulb_c,
            source_id=payload.source_id,
            calibrated_at=calibrated_at,
        )
