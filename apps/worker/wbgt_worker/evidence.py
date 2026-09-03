import os
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from wbgt_worker.model import Detection


@dataclass(frozen=True, slots=True)
class EvidenceFrame:
    observed_at: datetime
    image: np.ndarray[Any, Any]


@dataclass(frozen=True, slots=True)
class StagedSnapshot:
    relative_path: Path
    temporary_path: Path
    target_path: Path

    def commit(self) -> None:
        try:
            os.replace(self.temporary_path, self.target_path)
        except FileNotFoundError:
            if not self.target_path.is_file():
                raise

    def discard(self) -> None:
        self.temporary_path.unlink(missing_ok=True)


class EvidenceBuffer:
    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("evidence capacity must be positive")
        self._frames: deque[EvidenceFrame] = deque(maxlen=capacity)

    def add(self, observed_at: datetime, image: np.ndarray[Any, Any]) -> None:
        self._frames.append(EvidenceFrame(observed_at, image.copy()))

    def save_snapshot(
        self,
        *,
        event_id: str,
        data_dir: Path,
        detections: list[Detection],
        track_id: int,
    ) -> Path:
        staged = self.stage_snapshot(
            event_id=event_id,
            data_dir=data_dir,
            detections=detections,
            track_id=track_id,
        )
        staged.commit()
        return staged.relative_path

    def stage_snapshot(
        self,
        *,
        event_id: str,
        data_dir: Path,
        detections: list[Detection],
        track_id: int,
    ) -> StagedSnapshot:
        if not self._frames:
            raise RuntimeError("cannot save snapshot without evidence")
        image = self._frames[-1].image.copy()
        for detection in detections:
            if detection.track_id != track_id:
                continue
            x1, y1, x2, y2 = detection.box
            cv2.rectangle(image, (x1, y1), (x2, y2), (0, 0, 255), 3)
        encoded, payload = cv2.imencode(".jpg", image)
        if not encoded:
            raise RuntimeError("snapshot encoding failed")
        snapshot_dir = data_dir / "snapshots"
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        target = snapshot_dir / f"{event_id}.jpg"
        temporary_path = snapshot_dir / f".{event_id}.tmp"
        descriptor = os.open(temporary_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as temporary_file:
                temporary_file.write(payload.tobytes())
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
        except Exception:
            temporary_path.unlink(missing_ok=True)
            raise
        return StagedSnapshot(target.relative_to(data_dir), temporary_path, target)
