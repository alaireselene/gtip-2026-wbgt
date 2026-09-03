import json
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

HealthState = Literal["connecting", "live", "stale", "stopped"]


@dataclass(frozen=True, slots=True)
class SourceHealth:
    source_id: str
    state: HealthState
    updated_at: datetime
    last_frame_at: datetime | None
    reconnect_attempts: int
    model_version: str
    model_checksum: str
    last_error: str | None = None

    def effective_state(self, now: datetime, stale_after: timedelta) -> HealthState:
        if self.state == "live" and (
            self.last_frame_at is None or now - self.last_frame_at > stale_after
        ):
            return "stale"
        return self.state


class SourceHealthStore:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self._path = data_dir / "source-health.json"

    def write(self, health: SourceHealth) -> None:
        payload = asdict(health)
        payload["updated_at"] = health.updated_at.isoformat()
        payload["last_frame_at"] = (
            health.last_frame_at.isoformat() if health.last_frame_at is not None else None
        )
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=".source-health-", suffix=".tmp", dir=self._path.parent
        )
        try:
            with os.fdopen(file_descriptor, "w", encoding="utf-8") as temporary_file:
                json.dump(payload, temporary_file, separators=(",", ":"))
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_name, self._path)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)

    def read(self) -> SourceHealth | None:
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
            return SourceHealth(
                source_id=payload["source_id"],
                state=payload["state"],
                updated_at=datetime.fromisoformat(payload["updated_at"]),
                last_frame_at=(
                    datetime.fromisoformat(payload["last_frame_at"])
                    if payload["last_frame_at"] is not None
                    else None
                ),
                reconnect_attempts=int(payload["reconnect_attempts"]),
                model_version=payload["model_version"],
                model_checksum=payload["model_checksum"],
                last_error=payload.get("last_error"),
            )
        except (FileNotFoundError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            return None


def utc_now() -> datetime:
    return datetime.now(UTC)
