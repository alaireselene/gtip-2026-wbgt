from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np
from ultralytics import YOLO


@dataclass(frozen=True, slots=True)
class Detection:
    track_id: int | None
    class_id: int
    confidence: float
    box: tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class ModelIdentity:
    version: str
    checksum: str
    fall_class_id: int
    fall_class_label: str


class YoloFallModel:
    def __init__(self, weights: Path, fall_class_id: int, confidence: float) -> None:
        if not weights.is_file():
            raise FileNotFoundError(f"model weights not found: {weights}")
        self._model = YOLO(weights)
        names = {int(key): str(value) for key, value in self._model.names.items()}
        if fall_class_id not in names:
            raise ValueError(f"fall class {fall_class_id} is not present in model labels")
        fall_class_label = names[fall_class_id].strip().lower()
        accepted_labels = {"0", "fall", "fallen", "falling"}
        if fall_class_label not in accepted_labels:
            raise ValueError(
                f"class {fall_class_id} label {names[fall_class_id]!r} "
                "is not an accepted fall label"
            )
        self.identity = ModelIdentity(
            version=weights.name,
            checksum=self._checksum(weights),
            fall_class_id=fall_class_id,
            fall_class_label=names[fall_class_id],
        )
        self._confidence = confidence

    def detect(self, frame: np.ndarray[Any, Any]) -> list[Detection]:
        result = self._model.track(frame, conf=self._confidence, persist=True, verbose=False)[0]
        if result.boxes is None:
            return []
        track_ids = result.boxes.id
        detections: list[Detection] = []
        for index, box in enumerate(result.boxes):
            track_id = None if track_ids is None else int(track_ids[index].item())
            detections.append(
                Detection(
                    track_id=track_id,
                    class_id=int(box.cls[0]),
                    confidence=float(box.conf[0]),
                    box=tuple(int(value) for value in box.xyxy[0]),
                )
            )
        return detections

    @staticmethod
    def _checksum(weights: Path) -> str:
        digest = sha256()
        with weights.open("rb") as model_file:
            while chunk := model_file.read(1024 * 1024):
                digest.update(chunk)
        return digest.hexdigest()
