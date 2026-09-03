import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from wbgt_pilot.app import create_app
from wbgt_pilot.event_store import EventStore
from wbgt_pilot.events import EventState, EventType
from wbgt_pilot.settings import Settings


def current_payload(observed_at: datetime) -> dict[str, object]:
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


def outdoor_settings(tmp_path: Path, **overrides) -> Settings:
    kwargs = dict(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
        site_environment="outdoor",
        site_latitude=10.82,
        site_longitude=106.63,
        heat_emulate=False,
        env_sensor_device_id=None,
        env_sensor_ingest_token=None,
    )
    kwargs.update(overrides)
    return Settings(**kwargs)


def login(client: TestClient) -> None:
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )


def test_heat_route_requires_authentication_and_exposes_high_estimate(tmp_path: Path) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    client = TestClient(
        create_app(
            settings=outdoor_settings(tmp_path),
            weather_transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json=current_payload(now))
            ),
        ),
        base_url="http://testserver",
    )

    assert client.get("/heat").status_code == 401
    login(client)
    response = client.get("/heat")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "available"
    assert body["risk"] == "high"
    assert body["estimate"] is True
    assert body["estimated_wbgt_c"] > body["action_limit_c"]
    assert body["model_version"] == "liljegren-thermofeel-2.2.0"
    assert body["weather"]["source"] == "open-meteo"
    assert body["weather"]["latitude"] == 10.82

    store = EventStore(tmp_path)
    heat_events = [event for event in store.list_recent() if event.event_type is EventType.HEAT]
    assert len(heat_events) == 1
    assert heat_events[0].state is EventState.ACTIVE
    assert store.pending_outbox_event_ids() == [heat_events[0].event_id]
    store.close()


def test_weather_outage_returns_unknown_without_losing_active_heat_event(tmp_path: Path) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    working = TestClient(
        create_app(
            settings=outdoor_settings(tmp_path),
            weather_transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json=current_payload(now))
            ),
        ),
        base_url="http://testserver",
    )
    login(working)
    assert working.get("/heat").json()["risk"] == "high"
    with sqlite3.connect(tmp_path / "heat.sqlite3") as connection:
        connection.execute(
            "UPDATE heat_samples SET fetched_at = ?",
            ((now - timedelta(minutes=6)).isoformat(),),
        )

    unavailable = TestClient(
        create_app(
            settings=outdoor_settings(tmp_path),
            weather_transport=httpx.MockTransport(lambda _: httpx.Response(503)),
        ),
        base_url="http://testserver",
    )
    login(unavailable)
    response = unavailable.get("/heat")

    assert response.json()["risk"] == "unknown"
    assert response.json()["controls"] == "maximum_predefined_controls_or_manual_measurement"
    store = EventStore(tmp_path)
    assert any(
        event.event_type is EventType.HEAT and event.state is EventState.ACTIVE
        for event in store.list_recent()
    )
    store.close()


def test_heat_route_exposes_fresh_calibrated_measurement_for_indoor_site(
    tmp_path: Path,
) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    measured_path = tmp_path / "measured-wbgt.json"
    measured_path.write_text(
        json.dumps(
            {
                "source_id": "wbgt-meter-01",
                "observed_at": now.isoformat(),
                "calibrated_at": (now - timedelta(days=30)).isoformat(),
                "natural_wet_bulb_c": 23.0,
                "globe_temperature_c": 25.0,
                "dry_bulb_c": 26.0,
            }
        ),
        encoding="utf-8",
    )
    settings = Settings(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        site_environment="indoor",
        measured_wbgt_path=measured_path,
        heat_emulate=False,
        env_sensor_device_id=None,
        env_sensor_ingest_token=None,
    )
    client = TestClient(create_app(settings=settings), base_url="http://testserver")
    login(client)

    response = client.get("/heat")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "available"
    assert body["estimate"] is False
    assert body["model_version"] == "colocated-wbgt-sensor-v1"
    assert body["weather"] is None
    assert body["measurement"]["source_id"] == "wbgt-meter-01"
    assert body["estimated_wbgt_c"] == 23.7


def test_heat_emulation_serves_synthetic_caution_data_without_weather(tmp_path: Path) -> None:
    # Given: a demo deployment with heat emulation enabled
    # When: the supervisor requests heat screening (no weather transport at all)
    # Then: emulated values are available and never reach the action limit
    client = TestClient(
        create_app(settings=outdoor_settings(tmp_path, heat_emulate=True)),
        base_url="http://testserver",
    )
    login(client)

    response = client.get("/heat")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "available"
    assert body["risk"] == "caution"
    assert body["reason"] == "emulated_demo_data"
    assert body["estimated_wbgt_c"] < body["action_limit_c"]
    assert body["weather"] is not None
    assert body["weather"]["source"] == "emulated"
