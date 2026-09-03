from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from wbgt_pilot.app import create_app
from wbgt_pilot.settings import Settings

DEVICE_TOKEN = "device-secret-token"
DEVICE_ID = "env-sensor-01"


def env_settings(tmp_path: Path, **overrides) -> Settings:
    kwargs = dict(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
        site_environment="indoor",
        heat_emulate=False,
        env_sensor_device_id=DEVICE_ID,
        env_sensor_ingest_token=DEVICE_TOKEN,
    )
    kwargs.update(overrides)
    return Settings(**kwargs)


def login(client: TestClient) -> None:
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )


def post_telemetry(
    client: TestClient,
    *,
    token: str | None = DEVICE_TOKEN,
    temperature_c: float = 28.0,
    relative_humidity_percent: float = 60.0,
    device_id: str = DEVICE_ID,
    observed_at: datetime | None = None,
):
    payload: dict[str, object] = {
        "device_id": device_id,
        "temperature_c": temperature_c,
        "relative_humidity_percent": relative_humidity_percent,
    }
    if observed_at is not None:
        payload["observed_at"] = observed_at.isoformat()
    headers = {"X-Device-Token": token} if token is not None else {}
    return client.post("/sensors/env-telemetry", json=payload, headers=headers)


def test_ingest_rejects_missing_or_invalid_device_token(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=env_settings(tmp_path)), base_url="http://testserver")

    assert post_telemetry(client, token=None).status_code == 401
    assert post_telemetry(client, token="wrong-token").status_code == 401


def test_ingest_rejects_invalid_payload(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=env_settings(tmp_path)), base_url="http://testserver")

    assert (
        post_telemetry(client, temperature_c=95.0).status_code == 400
    )
    assert (
        post_telemetry(client, observed_at=datetime(2026, 8, 27, 1, 0)).status_code == 400
    )


def test_ingest_is_disabled_when_not_configured(tmp_path: Path) -> None:
    client = TestClient(
        create_app(
            settings=env_settings(
                tmp_path, env_sensor_device_id=None, env_sensor_ingest_token=None
            )
        ),
        base_url="http://testserver",
    )

    assert post_telemetry(client).status_code == 404


def test_heat_screening_uses_device_telemetry_instead_of_emulated_data(
    tmp_path: Path,
) -> None:
    # Given: an indoor deployment wired to the ESP32 environment sensor
    # When: the device posts fresh telemetry and the supervisor requests /heat
    # Then: the assessment is derived from the device, not emulated demo data
    client = TestClient(create_app(settings=env_settings(tmp_path)), base_url="http://testserver")

    response = post_telemetry(client, temperature_c=28.0, relative_humidity_percent=60.0)
    assert response.status_code == 200
    login(client)

    response = client.get("/heat")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "available"
    assert body["reason"] == "env_sensor_caution"
    assert body["estimate"] is True
    assert body["model_version"] == "env-sensor-stull-wetbulb-v1"
    assert body["weather"] is None
    measurement = body["measurement"]
    assert measurement["source_id"] == DEVICE_ID
    assert measurement["dry_bulb_c"] == 28.0
    assert measurement["relative_humidity_percent"] == 60.0
    assert measurement["natural_wet_bulb_c"] < measurement["dry_bulb_c"]
    assert body["estimated_wbgt_c"] < body["action_limit_c"]


def test_heat_screening_is_unknown_before_first_telemetry(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=env_settings(tmp_path)), base_url="http://testserver")
    login(client)

    body = client.get("/heat").json()

    assert body["status"] == "unknown"
    assert body["reason"] == "env_sensor_unavailable_or_stale"


def test_heat_screening_is_unknown_when_telemetry_is_stale(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=env_settings(tmp_path)), base_url="http://testserver")
    stale_at = datetime.now(UTC) - timedelta(minutes=10)

    assert post_telemetry(client, observed_at=stale_at).status_code == 200
    login(client)

    body = client.get("/heat").json()

    assert body["status"] == "unknown"
    assert body["reason"] == "env_sensor_unavailable_or_stale"


def test_heat_screening_ignores_telemetry_from_unconfigured_device(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=env_settings(tmp_path)), base_url="http://testserver")

    assert post_telemetry(client, device_id="other-sensor").status_code == 200
    login(client)

    assert client.get("/heat").json()["status"] == "unknown"


def test_latest_telemetry_endpoint_requires_session_and_reports_reading(
    tmp_path: Path,
) -> None:
    client = TestClient(create_app(settings=env_settings(tmp_path)), base_url="http://testserver")
    post_telemetry(client, temperature_c=31.2, relative_humidity_percent=74.0)

    assert client.get("/sensors/env-telemetry").status_code == 401
    login(client)

    body = client.get("/sensors/env-telemetry").json()

    assert body["device_id"] == DEVICE_ID
    assert body["temperature_c"] == 31.2
    assert body["relative_humidity_percent"] == 74.0
