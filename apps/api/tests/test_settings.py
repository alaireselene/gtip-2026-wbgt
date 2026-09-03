import pytest
from pydantic import ValidationError

from wbgt_pilot.settings import Settings


def test_settings_when_retention_exceeds_policy_limit_rejects_configuration() -> None:
    # Given: a deployment configured beyond the seven-day retention policy
    # When: settings are constructed at the process boundary
    # Then: startup configuration is rejected
    with pytest.raises(ValidationError):
        Settings(snapshot_retention_days=8)


def test_settings_when_camera_path_is_empty_rejects_configuration() -> None:
    # Given: a deployment without a camera path
    # When: settings are constructed at the process boundary
    # Then: startup configuration is rejected
    with pytest.raises(ValidationError):
        Settings(camera_path="")


def test_settings_when_site_id_is_empty_rejects_configuration() -> None:
    # Given: a deployment without its one configured pilot site
    # When: settings are constructed at the process boundary
    # Then: startup configuration is rejected
    with pytest.raises(ValidationError):
        Settings(site_id="")


def test_settings_when_supervisor_password_is_short_rejects_configuration() -> None:
    with pytest.raises(ValidationError):
        Settings(supervisor_username="supervisor", supervisor_password="too-short")


def test_settings_when_remote_ntfy_is_unauthenticated_rejects_configuration() -> None:
    with pytest.raises(ValidationError, match="requires an access token"):
        Settings(
            ntfy_endpoint="https://notify.example/private-topic",
            supervisor_username="supervisor",
            supervisor_password="correct horse battery staple",
        )


def test_settings_when_remote_ntfy_uses_plain_http_rejects_configuration() -> None:
    with pytest.raises(ValidationError, match="must use HTTPS"):
        Settings(
            ntfy_endpoint="http://notify.example/private-topic",
            ntfy_token="private-access-token",
            supervisor_username="supervisor",
            supervisor_password="correct horse battery staple",
        )


def test_settings_when_loopback_ntfy_is_self_hosted_allows_no_token() -> None:
    settings = Settings(
        ntfy_endpoint="http://127.0.0.1:8080/private-topic",
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
    )

    assert settings.ntfy_token is None


def test_settings_when_only_one_mediamtx_reader_credential_exists_rejects_config() -> None:
    with pytest.raises(ValidationError, match="must be configured together"):
        Settings(
            supervisor_username="supervisor",
            supervisor_password="correct horse battery staple",
            mtx_reader_user="reader",
            mtx_reader_password=None,
        )


def test_settings_when_mediamtx_webrtc_endpoint_is_remote_rejects_config() -> None:
    with pytest.raises(ValidationError, match="WebRTC endpoint must be loopback-only"):
        Settings(
            mediamtx_webrtc_url="http://192.0.2.1:8889",
            supervisor_username="supervisor",
            supervisor_password="correct horse battery staple",
        )


def test_settings_when_outdoor_coordinates_are_missing_rejects_configuration() -> None:
    with pytest.raises(ValidationError, match="requires latitude and longitude"):
        Settings(
            site_environment="outdoor",
            supervisor_username="supervisor",
            supervisor_password="correct horse battery staple",
        )


def test_settings_when_outdoor_coordinates_exist_accepts_conservative_defaults() -> None:
    settings = Settings(
        site_environment="outdoor",
        site_latitude=10.82,
        site_longitude=106.63,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
    )

    assert settings.heat_workload == "moderate"
    assert settings.heat_acclimatization == "unacclimatized"


def test_settings_when_env_sensor_token_missing_rejects_configuration() -> None:
    with pytest.raises(ValidationError, match="must be set together"):
        Settings(
            env_sensor_device_id="env-sensor-01",
            env_sensor_ingest_token=None,
            supervisor_username="supervisor",
            supervisor_password="correct horse battery staple",
        )


def test_settings_when_heat_emulation_conflicts_with_env_sensor_rejects_config() -> None:
    with pytest.raises(ValidationError, match="cannot be combined"):
        Settings(
            heat_emulate=True,
            env_sensor_device_id="env-sensor-01",
            env_sensor_ingest_token="device-secret-token",
            supervisor_username="supervisor",
            supervisor_password="correct horse battery staple",
        )
