from datetime import UTC, datetime

import cv2
import numpy as np
from wbgt_worker.evidence import EvidenceBuffer
from wbgt_worker.model import Detection


def test_evidence_saves_only_confirmed_event_snapshot_atomically(tmp_path) -> None:
    buffer = EvidenceBuffer(capacity=2)
    buffer.add(datetime(2026, 8, 5, tzinfo=UTC), np.zeros((20, 20, 3), dtype=np.uint8))
    buffer.add(datetime(2026, 8, 5, tzinfo=UTC), np.full((20, 20, 3), 10, dtype=np.uint8))

    relative_path = buffer.save_snapshot(
        event_id="evt_test",
        data_dir=tmp_path,
        detections=[Detection(4, 1, 0.9, (2, 2, 10, 10))],
        track_id=4,
    )

    snapshot = tmp_path / relative_path
    assert relative_path.as_posix() == "snapshots/evt_test.jpg"
    assert cv2.imread(str(snapshot)) is not None
    assert list((tmp_path / "snapshots").iterdir()) == [snapshot]


def test_staged_snapshot_commit_is_idempotent_after_reconciliation(tmp_path) -> None:
    buffer = EvidenceBuffer(capacity=1)
    buffer.add(datetime(2026, 8, 5, tzinfo=UTC), np.zeros((10, 10, 3), dtype=np.uint8))
    staged = buffer.stage_snapshot(
        event_id="evt_race",
        data_dir=tmp_path,
        detections=[Detection(1, 1, 0.9, (1, 1, 5, 5))],
        track_id=1,
    )
    staged.temporary_path.replace(staged.target_path)

    staged.commit()

    assert staged.target_path.is_file()
