from types import SimpleNamespace

import numpy as np
import pytest
from wbgt_worker import model as model_module
from wbgt_worker.model import YoloFallModel


class Scalar:
    def __init__(self, value) -> None:
        self._value = value

    def __getitem__(self, _: int):
        return self._value

    def item(self):
        return self._value


class FakeBox:
    cls = Scalar(0)
    conf = Scalar(0.91)
    xyxy = [np.array([1, 2, 10, 12])]


class FakeBoxes:
    id = [Scalar(8)]

    def __iter__(self):
        return iter([FakeBox()])


class FakeYolo:
    names = {0: "0", 1: "1"}

    def __init__(self, _) -> None:
        pass

    def track(self, *_args, **_kwargs):
        return [SimpleNamespace(boxes=FakeBoxes())]


def test_model_adapter_records_identity_and_typed_detection(tmp_path, monkeypatch) -> None:
    weights = tmp_path / "fall.pt"
    weights.write_bytes(b"model-contents")
    monkeypatch.setattr(model_module, "YOLO", FakeYolo)

    model = YoloFallModel(weights, fall_class_id=0, confidence=0.7)
    detections = model.detect(np.zeros((20, 20, 3), dtype=np.uint8))

    assert model.identity.version == "fall.pt"
    assert len(model.identity.checksum) == 64
    assert detections[0].track_id == 8
    assert detections[0].class_id == 0
    assert detections[0].box == (1, 2, 10, 12)


def test_model_adapter_rejects_non_fall_label(tmp_path, monkeypatch) -> None:
    weights = tmp_path / "fall.pt"
    weights.write_bytes(b"model-contents")

    class WrongLabelYolo(FakeYolo):
        names = {0: "fall", 1: "standing"}

    monkeypatch.setattr(model_module, "YOLO", WrongLabelYolo)

    with pytest.raises(ValueError, match="not an accepted fall label"):
        YoloFallModel(weights, fall_class_id=1, confidence=0.7)


def test_model_adapter_accepts_named_fall_class_at_any_id(tmp_path, monkeypatch) -> None:
    weights = tmp_path / "fall.pt"
    weights.write_bytes(b"model-contents")

    class NamedFallYolo(FakeYolo):
        names = {0: "standing", 1: "falling"}

    monkeypatch.setattr(model_module, "YOLO", NamedFallYolo)

    model = YoloFallModel(weights, fall_class_id=1, confidence=0.7)

    assert model.identity.fall_class_id == 1
    assert model.identity.fall_class_label == "falling"


def test_model_adapter_rejects_numeric_non_fall_class(tmp_path, monkeypatch) -> None:
    weights = tmp_path / "fall.pt"
    weights.write_bytes(b"model-contents")
    monkeypatch.setattr(model_module, "YOLO", FakeYolo)

    with pytest.raises(ValueError, match="not an accepted fall label"):
        YoloFallModel(weights, fall_class_id=1, confidence=0.7)
