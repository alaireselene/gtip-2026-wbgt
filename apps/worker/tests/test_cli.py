import sys

import pytest
from run_fall_worker import parse_arguments


def test_worker_cli_requires_explicit_fall_class(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        ["run_fall_worker.py", "--stream-url", "replay.mp4", "--model", "fall.pt"],
    )

    with pytest.raises(SystemExit):
        parse_arguments()


def test_worker_cli_accepts_validated_fall_class(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_fall_worker.py",
            "--stream-url",
            "replay.mp4",
            "--model",
            "fall.pt",
            "--fall-class-id",
            "0",
        ],
    )

    arguments = parse_arguments()

    assert arguments.fall_class_id == 0
