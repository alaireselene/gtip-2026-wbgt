import asyncio
from datetime import UTC, datetime

import httpx
import pytest

from wbgt_pilot.weather import OpenMeteoClient, WeatherUnavailableError

NOW = datetime(2026, 8, 7, 7, tzinfo=UTC)


def response_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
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
            "time": "2026-08-07T07:00",
            "temperature_2m": 35.0,
            "relative_humidity_2m": 60.0,
            "surface_pressure": 1000.0,
            "wind_speed_10m": 2.0,
            "shortwave_radiation_instant": 800.0,
            "direct_radiation_instant": 600.0,
            "direct_normal_irradiance_instant": 750.0,
        },
    }
    payload.update(overrides)
    return payload


def test_open_meteo_fetches_typed_current_inputs_with_explicit_units() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = request.url.query.decode()
        return httpx.Response(200, json=response_payload())

    observation = asyncio.run(
        OpenMeteoClient(transport=httpx.MockTransport(handler)).current(
            10.82, 106.63, NOW
        )
    )

    assert observation.observed_at == NOW
    assert observation.direct_fraction == 0.75
    assert observation.cosine_solar_zenith == 0.8
    assert "wind_speed_unit=ms" in captured["query"]
    assert "shortwave_radiation_instant" in captured["query"]


def test_open_meteo_rejects_response_for_wrong_location() -> None:
    client = OpenMeteoClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json=response_payload(latitude=12.0))
        )
    )

    with pytest.raises(WeatherUnavailableError):
        asyncio.run(client.current(10.82, 106.63, NOW))


def test_open_meteo_rejects_unexpected_units() -> None:
    payload = response_payload()
    units = dict(payload["current_units"])
    units["wind_speed_10m"] = "km/h"
    payload["current_units"] = units
    client = OpenMeteoClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    )

    with pytest.raises(WeatherUnavailableError):
        asyncio.run(client.current(10.82, 106.63, NOW))
