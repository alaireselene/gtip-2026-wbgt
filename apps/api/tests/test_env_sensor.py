from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from wbgt_pilot.env_sensor import (
    EnvSensorReader,
    EnvSensorStore,
    EnvSensorUnavailableError,
    EnvTelemetry,
    parse_telemetry,
)
from wbgt_pilot.heat import estimate_wet_bulb_c

NOW = datetime(2026, 8, 27, 2, 0, tzinfo=UTC)


def test_estimate_wet_bulb_tracks_reference_value() -> None:
    # Given: warm humid air inside the Stull fit envelope
    # When: wet-bulb temperature is estimated from temperature and humidity
    # Then: the estimate is cooler than dry bulb and matches published values
    wet_bulb = estimate_wet_bulb_c(30.0, 62.0)

    assert wet_bulb == pytest.approx(24.3, abs=0.15)
    assert wet_bulb < 30.0


def test_estimate_wet_bulb_rejects_conditions_outside_envelope() -> None:
    with pytest.raises(ValueError):
        estimate_wet_bulb_c(55.0, 50.0)
    with pytest.raises(ValueError):
        estimate_wet_bulb_c(30.0, 3.0)


def test_parse_telemetry_stamps_server_time_when_device_clock_missing() -> None:
    body = (
        b'{"device_id": "env-sensor-01", "temperature_c": 28.0,'
        b' "relative_humidity_percent": 60.0}'
    )

    telemetry = parse_telemetry(body, NOW)

    assert telemetry.observed_at == NOW
    assert telemetry.received_at == NOW


def test_parse_telemetry_keeps_device_timestamp_when_timezone_aware() -> None:
    observed = NOW - timedelta(seconds=10)
    body = (
        b'{"device_id": "env-sensor-01", "temperature_c": 28.0,'
        b' "relative_humidity_percent": 60.0,'
        b' "observed_at": "2026-08-27T01:59:50Z"}'
    )

    telemetry = parse_telemetry(body, NOW)

    assert telemetry.observed_at == observed


def test_parse_telemetry_rejects_naive_device_timestamp() -> None:
    body = (
        b'{"device_id": "env-sensor-01", "temperature_c": 28.0,'
        b' "relative_humidity_percent": 60.0,'
        b' "observed_at": "2026-08-27T01:59:50"}'
    )

    with pytest.raises(ValidationError):
        parse_telemetry(body, NOW)


def test_parse_telemetry_rejects_values_outside_sensor_range() -> None:
    body = (
        b'{"device_id": "env-sensor-01", "temperature_c": 70.0,'
        b' "relative_humidity_percent": 60.0}'
    )

    with pytest.raises(ValidationError):
        parse_telemetry(body, NOW)


def reader(max_age: timedelta = timedelta(minutes=5)) -> EnvSensorReader:
    return EnvSensorReader(
        EnvSensorStore(), device_id="env-sensor-01", max_age=max_age
    )


def telemetry(**overrides) -> EnvTelemetry:
    values = dict(
        device_id="env-sensor-01",
        temperature_c=28.0,
        relative_humidity_percent=60.0,
        observed_at=NOW - timedelta(seconds=20),
        received_at=NOW - timedelta(seconds=19),
    )
    values.update(overrides)
    return EnvTelemetry(**values)


def test_reader_without_telemetry_reports_unavailable() -> None:
    with pytest.raises(EnvSensorUnavailableError):
        reader().current(NOW)


def test_reader_rejects_telemetry_from_other_device() -> None:
    store = EnvSensorStore()
    store.record(telemetry(device_id="rogue-sensor"))

    with pytest.raises(EnvSensorUnavailableError):
        EnvSensorReader(store, device_id="env-sensor-01", max_age=timedelta(minutes=5)).current(
            NOW
        )


def test_reader_rejects_stale_telemetry() -> None:
    store = EnvSensorStore()
    store.record(telemetry(observed_at=NOW - timedelta(minutes=6)))

    with pytest.raises(EnvSensorUnavailableError):
        EnvSensorReader(store, device_id="env-sensor-01", max_age=timedelta(minutes=5)).current(
            NOW
        )


def test_reader_rejects_future_telemetry() -> None:
    store = EnvSensorStore()
    store.record(telemetry(observed_at=NOW + timedelta(minutes=2)))

    with pytest.raises(EnvSensorUnavailableError):
        EnvSensorReader(store, device_id="env-sensor-01", max_age=timedelta(minutes=5)).current(
            NOW
        )


def test_reader_derives_indoor_wbgt_inputs_from_temperature_and_humidity() -> None:
    store = EnvSensorStore()
    store.record(telemetry())

    observation = EnvSensorReader(
        store, device_id="env-sensor-01", max_age=timedelta(minutes=5)
    ).current(NOW)

    assert observation.source_id == "env-sensor-01"
    assert observation.dry_bulb_c == 28.0
    assert observation.globe_temperature_c == 28.0
    assert observation.relative_humidity_percent == 60.0
    assert observation.natural_wet_bulb_c == pytest.approx(
        estimate_wet_bulb_c(28.0, 60.0), abs=1e-9
    )
    # Indoor WBGT: 0.7 wet bulb + 0.2 globe + 0.1 dry bulb (globe == air temp).
    assert observation.wbgt_c == pytest.approx(
        0.7 * observation.natural_wet_bulb_c + 0.3 * 28.0, abs=1e-9
    )
