import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from wbgt_pilot.measured_wbgt import (
    MeasuredWbgtFileReader,
    MeasuredWbgtUnavailableError,
)

NOW = datetime(2026, 8, 7, 8, tzinfo=UTC)


def write_measurement(path: Path, *, observed_at: datetime, calibrated_at: datetime) -> None:
    path.write_text(
        json.dumps(
            {
                "source_id": "wbgt-meter-01",
                "observed_at": observed_at.isoformat(),
                "calibrated_at": calibrated_at.isoformat(),
                "natural_wet_bulb_c": 25.0,
                "globe_temperature_c": 30.0,
                "dry_bulb_c": 32.0,
            }
        ),
        encoding="utf-8",
    )


def test_measured_reader_accepts_fresh_calibrated_observation(tmp_path: Path) -> None:
    path = tmp_path / "measured.json"
    write_measurement(
        path,
        observed_at=NOW - timedelta(minutes=1),
        calibrated_at=NOW - timedelta(days=30),
    )

    observation = MeasuredWbgtFileReader(
        path, max_age=timedelta(minutes=5), calibration_max_age=timedelta(days=365)
    ).current(NOW)

    assert observation.source_id == "wbgt-meter-01"
    assert observation.wbgt_c == pytest.approx(26.7)


def test_measured_reader_rejects_stale_measurement_or_calibration(tmp_path: Path) -> None:
    path = tmp_path / "measured.json"
    write_measurement(
        path,
        observed_at=NOW - timedelta(minutes=6),
        calibrated_at=NOW - timedelta(days=366),
    )
    reader = MeasuredWbgtFileReader(
        path, max_age=timedelta(minutes=5), calibration_max_age=timedelta(days=365)
    )

    with pytest.raises(MeasuredWbgtUnavailableError):
        reader.current(NOW)
