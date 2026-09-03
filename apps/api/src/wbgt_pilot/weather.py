from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, ValidationError


class WeatherUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class WeatherObservation:
    source: str
    observed_at: datetime
    fetched_at: datetime
    latitude: float
    longitude: float
    temperature_c: float
    relative_humidity_percent: float
    surface_pressure_hpa: float
    wind_speed_m_s: float
    shortwave_radiation_w_m2: float
    direct_radiation_w_m2: float
    direct_normal_irradiance_w_m2: float

    @property
    def direct_fraction(self) -> float:
        if self.shortwave_radiation_w_m2 <= 0:
            return 0.0
        return min(1.0, self.direct_radiation_w_m2 / self.shortwave_radiation_w_m2)

    @property
    def cosine_solar_zenith(self) -> float:
        if self.direct_normal_irradiance_w_m2 <= 0:
            return 0.0
        return min(1.0, self.direct_radiation_w_m2 / self.direct_normal_irradiance_w_m2)


class _CurrentWeather(BaseModel):
    time: str
    temperature_2m: float
    relative_humidity_2m: float
    surface_pressure: float
    wind_speed_10m: float
    shortwave_radiation_instant: float
    direct_radiation_instant: float
    direct_normal_irradiance_instant: float


class _OpenMeteoResponse(BaseModel):
    latitude: float
    longitude: float
    current_units: dict[str, str]
    current: _CurrentWeather


class OpenMeteoClient:
    CURRENT_FIELDS = (
        "temperature_2m,relative_humidity_2m,surface_pressure,wind_speed_10m,"
        "shortwave_radiation_instant,direct_radiation_instant,"
        "direct_normal_irradiance_instant"
    )

    def __init__(
        self,
        endpoint: str = "https://api.open-meteo.com/v1/forecast",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._endpoint = endpoint
        self._transport = transport

    async def current(
        self,
        latitude: float,
        longitude: float,
        fetched_at: datetime,
    ) -> WeatherObservation:
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=5.0) as client:
                response = await client.get(
                    self._endpoint,
                    params={
                        "latitude": latitude,
                        "longitude": longitude,
                        "current": self.CURRENT_FIELDS,
                        "timezone": "UTC",
                        "wind_speed_unit": "ms",
                        "temperature_unit": "celsius",
                    },
                )
                response.raise_for_status()
            payload = _OpenMeteoResponse.model_validate(response.json())
            self._validate_units(payload.current_units)
            observation = self._observation(payload, fetched_at)
            self._validate_observation(observation, latitude, longitude, fetched_at)
            return observation
        except (httpx.HTTPError, ValidationError, ValueError) as exc:
            raise WeatherUnavailableError("weather input unavailable or invalid") from exc

    @staticmethod
    def _observation(payload: _OpenMeteoResponse, fetched_at: datetime) -> WeatherObservation:
        observed_at = datetime.fromisoformat(payload.current.time.replace("Z", "+00:00"))
        if observed_at.tzinfo is None:
            observed_at = observed_at.replace(tzinfo=UTC)
        current = payload.current
        return WeatherObservation(
            source="open-meteo",
            observed_at=observed_at.astimezone(UTC),
            fetched_at=fetched_at.astimezone(UTC),
            latitude=payload.latitude,
            longitude=payload.longitude,
            temperature_c=current.temperature_2m,
            relative_humidity_percent=current.relative_humidity_2m,
            surface_pressure_hpa=current.surface_pressure,
            wind_speed_m_s=current.wind_speed_10m,
            shortwave_radiation_w_m2=current.shortwave_radiation_instant,
            direct_radiation_w_m2=current.direct_radiation_instant,
            direct_normal_irradiance_w_m2=current.direct_normal_irradiance_instant,
        )

    @staticmethod
    def _validate_units(units: dict[str, str]) -> None:
        expected = {
            "temperature_2m": "°C",
            "relative_humidity_2m": "%",
            "surface_pressure": "hPa",
            "wind_speed_10m": "m/s",
        }
        if any(units.get(field) != unit for field, unit in expected.items()):
            raise ValueError("unexpected Open-Meteo units")
        radiation_fields = {
            "shortwave_radiation_instant",
            "direct_radiation_instant",
            "direct_normal_irradiance_instant",
        }
        if any(units.get(field) not in {"W/m²", "W/m2"} for field in radiation_fields):
            raise ValueError("unexpected Open-Meteo radiation units")

    @staticmethod
    def _validate_observation(
        observation: WeatherObservation,
        requested_latitude: float,
        requested_longitude: float,
        fetched_at: datetime,
    ) -> None:
        values_in_range = (
            -60 <= observation.temperature_c <= 60
            and 0 <= observation.relative_humidity_percent <= 100
            and 750 <= observation.surface_pressure_hpa <= 1100
            and 0 <= observation.wind_speed_m_s <= 75
            and 0 <= observation.shortwave_radiation_w_m2 <= 1500
            and 0 <= observation.direct_radiation_w_m2 <= 1500
            and 0 <= observation.direct_normal_irradiance_w_m2 <= 1500
        )
        if not values_in_range:
            raise ValueError("weather input outside supported envelope")
        if observation.direct_radiation_w_m2 > observation.shortwave_radiation_w_m2 + 1:
            raise ValueError("direct horizontal radiation exceeds global radiation")
        if abs(observation.latitude - requested_latitude) > 0.25:
            raise ValueError("weather latitude does not match configured site")
        longitude_delta = abs(observation.longitude - requested_longitude)
        if min(longitude_delta, 360 - longitude_delta) > 0.25:
            raise ValueError("weather longitude does not match configured site")
        if observation.observed_at > fetched_at.astimezone(UTC).replace(microsecond=0):
            if (observation.observed_at - fetched_at.astimezone(UTC)).total_seconds() > 300:
                raise ValueError("weather observation is too far in the future")
