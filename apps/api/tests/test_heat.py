import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from wbgt_pilot.heat import (
    Acclimatization,
    Clothing,
    HeatPolicy,
    HeatSample,
    HeatScreeningService,
    HeatStore,
    MeasuredWbgtObservation,
    RiskLevel,
    Workload,
    assess_estimate,
    assess_measured,
    estimate_wbgt,
    weighted_average,
)
from wbgt_pilot.weather import OpenMeteoClient, WeatherObservation

NOW = datetime(2026, 8, 7, 7, tzinfo=UTC)


def observation(observed_at: datetime = NOW, temperature_c: float = 35.0) -> WeatherObservation:
    return WeatherObservation(
        source="open-meteo",
        observed_at=observed_at,
        fetched_at=NOW,
        latitude=10.82,
        longitude=106.63,
        temperature_c=temperature_c,
        relative_humidity_percent=60.0,
        surface_pressure_hpa=1000.0,
        wind_speed_m_s=2.0,
        shortwave_radiation_w_m2=800.0,
        direct_radiation_w_m2=600.0,
        direct_normal_irradiance_w_m2=750.0,
    )


def weather_payload(observed_at: datetime) -> dict[str, object]:
    return {
        "latitude": 10.82,
        "longitude": 106.63,
        "current_units": {
            "temperature_2m": "°C",
            "relative_humidity_2m": "%",
            "surface_pressure": "hPa",
            "wind_speed_10m": "m/s",
            "shortwave_radiation_instant": "W/m²",
            "direct_radiation_instant": "W/m²",
            "direct_normal_irradiance_instant": "W/m²",
        },
        "current": {
            "time": observed_at.isoformat().replace("+00:00", "Z"),
            "temperature_2m": 35.0,
            "relative_humidity_2m": 60.0,
            "surface_pressure": 1000.0,
            "wind_speed_10m": 2.0,
            "shortwave_radiation_instant": 800.0,
            "direct_radiation_instant": 600.0,
            "direct_normal_irradiance_instant": 750.0,
        },
    }


def test_liljegren_formula_matches_reference_library_result() -> None:
    assert estimate_wbgt(observation()) == pytest.approx(34.7952, abs=0.001)


def test_sixty_minute_weighting_uses_sample_duration() -> None:
    samples = [
        HeatSample(observation(NOW - timedelta(minutes=60)), 20.0),
        HeatSample(observation(NOW - timedelta(minutes=30)), 30.0),
    ]

    assert weighted_average(samples, NOW - timedelta(minutes=60), NOW) == 25.0


def test_threshold_boundary_and_clothing_adjustment_are_conservative() -> None:
    baseline = HeatPolicy(
        Workload.MODERATE, Acclimatization.UNACCLIMATIZED, Clothing.WORK_CLOTHES
    )
    protected = HeatPolicy(
        Workload.MODERATE,
        Acclimatization.UNACCLIMATIZED,
        Clothing.DOUBLE_LAYER_CLOTH,
    )

    at_limit = HeatSample(observation(), baseline.action_limit_c)
    assessment = assess_estimate(at_limit, [at_limit], baseline, None, NOW)

    assert baseline.action_limit_c == 25.0
    assert protected.action_limit_c == 22.0
    assert assessment.risk is RiskLevel.HIGH


def test_remote_estimate_cannot_lower_previously_raised_risk() -> None:
    policy = HeatPolicy(
        Workload.MODERATE, Acclimatization.UNACCLIMATIZED, Clothing.WORK_CLOTHES
    )
    lower = HeatSample(observation(), 20.0)

    assessment = assess_estimate(lower, [lower], policy, RiskLevel.HIGH, NOW)

    assert assessment.risk is RiskLevel.HIGH


def test_weighting_reports_partial_window_coverage() -> None:
    policy = HeatPolicy(
        Workload.MODERATE, Acclimatization.UNACCLIMATIZED, Clothing.WORK_CLOTHES
    )
    recent = HeatSample(observation(NOW - timedelta(minutes=15)), 24.0)

    assessment = assess_estimate(recent, [recent], policy, None, NOW)

    assert assessment.weighting_coverage_minutes == 15.0


def test_measured_input_uses_hysteresis_before_lowering_high_state() -> None:
    policy = HeatPolicy(
        Workload.MODERATE, Acclimatization.UNACCLIMATIZED, Clothing.WORK_CLOTHES
    )
    within_band = MeasuredWbgtObservation(NOW, 24.0, 25.0, 25.0)
    below_band = MeasuredWbgtObservation(NOW, 22.0, 23.0, 23.0)

    held = assess_measured(within_band, policy, RiskLevel.HIGH)
    cleared = assess_measured(below_band, policy, RiskLevel.HIGH)

    assert held.risk is RiskLevel.HIGH
    assert cleared.risk is RiskLevel.CAUTION


def test_indoor_without_sensor_is_unknown(tmp_path: Path) -> None:
    store = HeatStore(tmp_path)
    service = HeatScreeningService(
        OpenMeteoClient(),
        store,
        environment="indoor",
        latitude=None,
        longitude=None,
        max_age=timedelta(minutes=30),
        policy=HeatPolicy(
            Workload.MODERATE,
            Acclimatization.UNACCLIMATIZED,
            Clothing.WORK_CLOTHES,
        ),
    )

    assessment = asyncio.run(service.screen(NOW))

    assert assessment.risk is RiskLevel.UNKNOWN
    assert assessment.reason == "indoor_sensor_required"
    store.close()


def test_stale_weather_is_unknown_and_requires_manual_controls(tmp_path: Path) -> None:
    payload = weather_payload(NOW - timedelta(minutes=31))
    service = HeatScreeningService(
        OpenMeteoClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
        ),
        HeatStore(tmp_path),
        environment="outdoor",
        latitude=10.82,
        longitude=106.63,
        max_age=timedelta(minutes=30),
        policy=HeatPolicy(
            Workload.MODERATE,
            Acclimatization.UNACCLIMATIZED,
            Clothing.WORK_CLOTHES,
        ),
    )

    assessment = asyncio.run(service.screen(NOW))

    assert assessment.risk is RiskLevel.UNKNOWN
    assert assessment.reason == "weather_stale"
    assert assessment.controls == "maximum_predefined_controls_or_manual_measurement"


def test_recent_weather_is_reused_without_repeated_provider_calls(tmp_path: Path) -> None:
    calls = 0
    payload = weather_payload(NOW)

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=payload)

    store = HeatStore(tmp_path)
    service = HeatScreeningService(
        OpenMeteoClient(transport=httpx.MockTransport(handler)),
        store,
        environment="outdoor",
        latitude=10.82,
        longitude=106.63,
        max_age=timedelta(minutes=30),
        policy=HeatPolicy(
            Workload.MODERATE,
            Acclimatization.UNACCLIMATIZED,
            Clothing.WORK_CLOTHES,
        ),
    )

    asyncio.run(service.screen(NOW))
    asyncio.run(service.screen(NOW + timedelta(minutes=4)))

    assert calls == 1
    store.close()
