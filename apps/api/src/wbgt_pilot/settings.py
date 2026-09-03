from pathlib import Path
from typing import Annotated, Literal

from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

CameraPath = Annotated[str, Field(min_length=1, max_length=128)]
RetentionDays = Annotated[int, Field(ge=1, le=7)]
SiteId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")]
SupervisorPassword = Annotated[SecretStr, Field(min_length=16)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", frozen=True)

    data_dir: Path = Path("./var")
    mediamtx_api_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:9997/v3/paths/list")
    site_id: SiteId = "site-01"
    camera_path: CameraPath = "camera-01"
    snapshot_retention_days: RetentionDays = 7
    worker_stale_after_seconds: Annotated[float, Field(gt=0, le=300)] = 5.0
    site_environment: Literal["indoor", "outdoor"] = "indoor"
    site_latitude: Annotated[float, Field(ge=-90, le=90)] | None = None
    site_longitude: Annotated[float, Field(ge=-180, le=180)] | None = None
    weather_max_age_minutes: Annotated[int, Field(ge=5, le=120)] = 30
    measured_wbgt_path: Path | None = None
    measured_wbgt_max_age_minutes: Annotated[int, Field(ge=1, le=30)] = 5
    measured_wbgt_calibration_max_age_days: Annotated[int, Field(ge=1, le=730)] = 365
    heat_emulate: bool = False
    env_sensor_device_id: SiteId | None = None
    env_sensor_ingest_token: SecretStr | None = None
    env_sensor_max_age_minutes: Annotated[int, Field(ge=1, le=30)] = 5
    mediamtx_webrtc_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:8889")
    mtx_reader_user: CameraPath | None = None
    mtx_reader_password: SecretStr | None = None
    heat_workload: Literal["light", "moderate", "heavy", "very_heavy"] = "moderate"
    heat_acclimatization: Literal["acclimatized", "unacclimatized"] = "unacclimatized"
    heat_clothing: Literal[
        "work_clothes",
        "sms_coveralls",
        "polyolefin_coveralls",
        "double_layer_cloth",
        "vapor_barrier_coveralls",
    ] = "work_clothes"
    ntfy_endpoint: AnyHttpUrl | None = None
    ntfy_token: SecretStr | None = None
    notification_poll_seconds: Annotated[float, Field(gt=0, le=60)] = 1.0
    session_cookie_secure: bool = False
    supervisor_username: CameraPath
    supervisor_password: SupervisorPassword

    @model_validator(mode="after")
    def validate_notification_provider(self) -> "Settings":
        if self.mediamtx_webrtc_url.host not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("MediaMTX WebRTC endpoint must be loopback-only")
        if (self.mtx_reader_user is None) != (self.mtx_reader_password is None):
            raise ValueError("MediaMTX reader username and password must be configured together")
        if (self.env_sensor_device_id is None) != (self.env_sensor_ingest_token is None):
            raise ValueError("environment sensor device id and ingest token must be set together")
        if self.heat_emulate and self.env_sensor_device_id is not None:
            raise ValueError("heat emulation cannot be combined with a live environment sensor")
        if self.site_environment == "outdoor":
            if self.site_latitude is None or self.site_longitude is None:
                raise ValueError("outdoor site requires latitude and longitude")
        if self.ntfy_endpoint is None:
            return self
        loopback_hosts = {"localhost", "127.0.0.1", "::1"}
        is_loopback = self.ntfy_endpoint.host in loopback_hosts
        if not is_loopback and self.ntfy_endpoint.scheme != "https":
            raise ValueError("remote ntfy endpoint must use HTTPS")
        if not is_loopback and self.ntfy_token is None:
            raise ValueError("remote ntfy endpoint requires an access token")
        return self
