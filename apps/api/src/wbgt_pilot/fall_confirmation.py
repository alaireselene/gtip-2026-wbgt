from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(slots=True)
class FallConfirmation:
    evidence_frames: int
    cooldown: timedelta
    _consecutive_frames: int = 0
    _last_confirmed_at: datetime | None = None

    def observe(self, fall_detected: bool, observed_at: datetime) -> bool:
        if fall_detected:
            self._consecutive_frames += 1
        else:
            self._consecutive_frames = 0
            return False

        if self._consecutive_frames < self.evidence_frames:
            return False
        if (
            self._last_confirmed_at is not None
            and observed_at - self._last_confirmed_at < self.cooldown
        ):
            return False

        self._last_confirmed_at = observed_at
        self._consecutive_frames = 0
        return True
