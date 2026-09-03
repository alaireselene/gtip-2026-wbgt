from datetime import UTC, datetime, timedelta

from wbgt_pilot.source_health import SourceHealth, SourceHealthStore


def test_source_health_round_trip_and_stale_derivation(tmp_path) -> None:
    observed_at = datetime(2026, 8, 5, tzinfo=UTC)
    health = SourceHealth(
        source_id="camera-01",
        state="live",
        updated_at=observed_at,
        last_frame_at=observed_at,
        reconnect_attempts=0,
        model_version="fall.pt",
        model_checksum="a" * 64,
    )
    store = SourceHealthStore(tmp_path)

    store.write(health)
    recovered = store.read()

    assert recovered == health
    assert (
        recovered.effective_state(
            observed_at + timedelta(seconds=6), timedelta(seconds=5)
        )
        == "stale"
    )


def test_corrupt_health_file_fails_closed_as_unknown(tmp_path) -> None:
    (tmp_path / "source-health.json").write_text("not-json", encoding="utf-8")

    assert SourceHealthStore(tmp_path).read() is None
