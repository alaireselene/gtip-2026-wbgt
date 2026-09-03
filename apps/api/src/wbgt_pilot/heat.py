import math
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

import numpy as np
import thermofeel

from wbgt_pilot.weather import OpenMeteoClient, WeatherObservation, WeatherUnavailableError

MODEL_VERSION = "liljegren-thermofeel-2.2.0"
RULE_VERSION = "osha-simplified-2026-raise-only-v1"


class Workload(StrEnum):
    LIGHT = "light"
    MODERATE = "moderate"
    HEAVY = "heavy"
    VERY_HEAVY = "very_heavy"


class Acclimatization(StrEnum):
    ACCLIMATIZED = "acclimatized"
    UNACCLIMATIZED = "unacclimatized"


class Clothing(StrEnum):
    WORK_CLOTHES = "work_clothes"
    SMS_COVERALLS = "sms_coveralls"
    POLYOLEFIN_COVERALLS = "polyolefin_coveralls"
    DOUBLE_LAYER_CLOTH = "double_layer_cloth"
    VAPOR_BARRIER_COVERALLS = "vapor_barrier_coveralls"


class RiskLevel(StrEnum):
    UNKNOWN = "unknown"
    CAUTION = "caution"
    HIGH = "high"


@dataclass(frozen=True, slots=True)
class HeatPolicy:
    workload: Workload
    acclimatization: Acclimatization
    clothing: Clothing

    @property
    def action_limit_c(self) -> float:
        thresholds = {
            Acclimatization.UNACCLIMATIZED: {
                Workload.LIGHT: 28.0,
                Workload.MODERATE: 25.0,
                Workload.HEAVY: 23.0,
                Workload.VERY_HEAVY: 21.0,
            },
            Acclimatization.ACCLIMATIZED: {
                Workload.LIGHT: 30.0,
                Workload.MODERATE: 28.0,
                Workload.HEAVY: 26.0,
                Workload.VERY_HEAVY: 25.0,
            },
        }
        clothing_adjustment = {
            Clothing.WORK_CLOTHES: 0.0,
            Clothing.SMS_COVERALLS: 0.5,
            Clothing.POLYOLEFIN_COVERALLS: 1.0,
            Clothing.DOUBLE_LAYER_CLOTH: 3.0,
            Clothing.VAPOR_BARRIER_COVERALLS: 11.0,
        }[self.clothing]
        return thresholds[self.acclimatization][self.workload] - clothing_adjustment


@dataclass(frozen=True, slots=True)
class HeatSample:
    observation: WeatherObservation
    estimated_wbgt_c: float


@dataclass(frozen=True, slots=True)
class HeatAssessment:
    status: str
    risk: RiskLevel
    reason: str
    evaluated_at: datetime
    observation: WeatherObservation | None = None
    measurement: "MeasuredWbgtObservation | None" = None
    estimated_wbgt_c: float | None = None
    weighted_wbgt_c: float | None = None
    weighting_coverage_minutes: float = 0.0
    action_limit_c: float | None = None
    model_version: str = MODEL_VERSION
    rule_version: str = RULE_VERSION
    estimate: bool = True
    uncertainty: str = "remote_weather_not_colocated_or_calibrated"
    controls: str = "maximum_predefined_controls_or_manual_measurement"


@dataclass(frozen=True, slots=True)
class MeasuredWbgtObservation:
    observed_at: datetime
    natural_wet_bulb_c: float
    globe_temperature_c: float
    dry_bulb_c: float
    source_id: str = "colocated-sensor"
    calibrated_at: datetime | None = None
    relative_humidity_percent: float | None = None

    @property
    def wbgt_c(self) -> float:
        return (
            0.7 * self.natural_wet_bulb_c
            + 0.2 * self.globe_temperature_c
            + 0.1 * self.dry_bulb_c
        )


@dataclass(frozen=True, slots=True)
class ThermalVisibleObservation:
    observed_at: datetime
    thermal_source_id: str
    visible_source_id: str
    relative_signal: float


class HeatStore:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(
            data_dir / "heat.sqlite3", check_same_thread=False
        )
        self._lock = threading.Lock()
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA busy_timeout=5000")
        with self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS heat_samples (
                    observed_at TEXT PRIMARY KEY,
                    fetched_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    temperature_c REAL NOT NULL,
                    relative_humidity_percent REAL NOT NULL,
                    surface_pressure_hpa REAL NOT NULL,
                    wind_speed_m_s REAL NOT NULL,
                    shortwave_radiation_w_m2 REAL NOT NULL,
                    direct_radiation_w_m2 REAL NOT NULL,
                    direct_normal_irradiance_w_m2 REAL NOT NULL,
                    estimated_wbgt_c REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS heat_state (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    risk TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def save(self, sample: HeatSample) -> None:
        observation = sample.observation
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM heat_samples WHERE observed_at < ?",
                ((observation.fetched_at - timedelta(days=7)).isoformat(),),
            )
            self._connection.execute(
                """
                INSERT OR REPLACE INTO heat_samples VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    observation.observed_at.isoformat(),
                    observation.fetched_at.isoformat(),
                    observation.source,
                    observation.latitude,
                    observation.longitude,
                    observation.temperature_c,
                    observation.relative_humidity_percent,
                    observation.surface_pressure_hpa,
                    observation.wind_speed_m_s,
                    observation.shortwave_radiation_w_m2,
                    observation.direct_radiation_w_m2,
                    observation.direct_normal_irradiance_w_m2,
                    sample.estimated_wbgt_c,
                ),
            )

    def recent(self, since: datetime) -> list[HeatSample]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM heat_samples WHERE observed_at >= ? ORDER BY observed_at",
                (since.isoformat(),),
            ).fetchall()
        return [self._sample_from_row(row) for row in rows]

    def latest(self) -> HeatSample | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM heat_samples ORDER BY observed_at DESC LIMIT 1"
            ).fetchone()
        return self._sample_from_row(row) if row is not None else None

    def risk(self) -> RiskLevel | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT risk FROM heat_state WHERE singleton = 1"
            ).fetchone()
        return RiskLevel(row[0]) if row is not None else None

    def set_risk(self, risk: RiskLevel, updated_at: datetime) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO heat_state (singleton, risk, updated_at) VALUES (1, ?, ?)
                ON CONFLICT(singleton) DO UPDATE SET risk = excluded.risk,
                    updated_at = excluded.updated_at
                """,
                (risk, updated_at.isoformat()),
            )

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    @staticmethod
    def _sample_from_row(row: tuple) -> HeatSample:
        observation = WeatherObservation(
            source=row[2],
            observed_at=datetime.fromisoformat(row[0]),
            fetched_at=datetime.fromisoformat(row[1]),
            latitude=row[3],
            longitude=row[4],
            temperature_c=row[5],
            relative_humidity_percent=row[6],
            surface_pressure_hpa=row[7],
            wind_speed_m_s=row[8],
            shortwave_radiation_w_m2=row[9],
            direct_radiation_w_m2=row[10],
            direct_normal_irradiance_w_m2=row[11],
        )
        return HeatSample(observation=observation, estimated_wbgt_c=row[12])


class HeatScreeningService:
    def __init__(
        self,
        weather: OpenMeteoClient,
        store: HeatStore,
        *,
        environment: str,
        latitude: float | None,
        longitude: float | None,
        max_age: timedelta,
        policy: HeatPolicy,
        measured_reader=None,
        env_reader=None,
        emulate: bool = False,
    ) -> None:
        self._weather = weather
        self._store = store
        self._environment = environment
        self._latitude = latitude
        self._longitude = longitude
        self._max_age = max_age
        self._policy = policy
        self._measured_reader = measured_reader
        self._env_reader = env_reader
        self._emulate = emulate

    async def screen(self, now: datetime | None = None) -> HeatAssessment:
        evaluated_at = (now or datetime.now(UTC)).astimezone(UTC)
        if self._emulate:
            assessment = emulated_assessment(self._policy, evaluated_at)
            self._store.set_risk(assessment.risk, evaluated_at)
            return assessment
        if self._measured_reader is not None:
            try:
                measurement = self._measured_reader.current(evaluated_at)
            except RuntimeError:
                return unknown_assessment("measured_wbgt_unavailable_or_stale", evaluated_at)
            assessment = assess_measured(measurement, self._policy, self._store.risk())
            self._store.set_risk(assessment.risk, evaluated_at)
            return assessment
        if self._env_reader is not None:
            try:
                measurement = self._env_reader.current(evaluated_at)
            except ValueError:
                return unknown_assessment("env_sensor_outside_model_envelope", evaluated_at)
            except RuntimeError:
                return unknown_assessment("env_sensor_unavailable_or_stale", evaluated_at)
            assessment = assess_env_sensor(measurement, self._policy, self._store.risk())
            self._store.set_risk(assessment.risk, evaluated_at)
            return assessment
        if self._environment != "outdoor":
            return unknown_assessment("indoor_sensor_required", evaluated_at)
        if self._latitude is None or self._longitude is None:
            return unknown_assessment("site_coordinates_required", evaluated_at)
        cached = self._store.latest()
        if cached is not None and evaluated_at - cached.observation.fetched_at < timedelta(
            minutes=5
        ):
            sample = cached
            observation = sample.observation
        else:
            try:
                observation = await self._weather.current(
                    self._latitude, self._longitude, evaluated_at
                )
            except WeatherUnavailableError:
                return unknown_assessment("weather_unavailable", evaluated_at)
            try:
                sample = HeatSample(observation, estimate_wbgt(observation))
            except ValueError:
                return unknown_assessment("weather_outside_model_envelope", evaluated_at)
            self._store.save(sample)
        age = evaluated_at - observation.observed_at
        if age < timedelta(minutes=-5) or age > self._max_age:
            return unknown_assessment("weather_stale", evaluated_at)
        samples = self._store.recent(evaluated_at - timedelta(minutes=60))
        assessment = assess_estimate(
            sample, samples, self._policy, self._store.risk(), evaluated_at
        )
        self._store.set_risk(assessment.risk, evaluated_at)
        return assessment


def estimate_wet_bulb_c(temperature_c: float, relative_humidity_percent: float) -> float:
    # Stull (2011) empirical fit of natural wet-bulb temperature from air
    # temperature and relative humidity; valid for -20..50 C and 5..99 % RH.
    if not (-20.0 <= temperature_c <= 50.0):
        raise ValueError("temperature outside wet-bulb model envelope")
    if not (5.0 <= relative_humidity_percent <= 99.0):
        raise ValueError("relative humidity outside wet-bulb model envelope")
    rh = relative_humidity_percent
    return (
        temperature_c * math.atan(0.151977 * math.sqrt(rh + 8.313659))
        + math.atan(temperature_c + rh)
        - math.atan(rh - 1.676331)
        + 0.00391838 * rh**1.5 * math.atan(0.023101 * rh)
        - 4.686035
    )


def estimate_wbgt(observation: WeatherObservation) -> float:
    value_kelvin = thermofeel.calculate_wbgt_liljegren(
        observation.temperature_c + 273.15,
        observation.relative_humidity_percent,
        observation.surface_pressure_hpa,
        observation.wind_speed_m_s,
        observation.shortwave_radiation_w_m2,
        observation.direct_fraction,
        observation.cosine_solar_zenith,
    )
    value_celsius = float(np.asarray(value_kelvin)) - 273.15
    if not np.isfinite(value_celsius):
        raise ValueError("WBGT model did not converge")
    return value_celsius


def weighted_average(samples: list[HeatSample], window_start: datetime, now: datetime) -> float:
    ordered = sorted(
        (sample for sample in samples if window_start <= sample.observation.observed_at <= now),
        key=lambda sample: sample.observation.observed_at,
    )
    if not ordered:
        raise ValueError("no samples in weighting window")
    if len(ordered) == 1:
        return ordered[0].estimated_wbgt_c
    weighted_sum = 0.0
    total_seconds = 0.0
    for index, sample in enumerate(ordered):
        end = ordered[index + 1].observation.observed_at if index + 1 < len(ordered) else now
        seconds = max(0.0, (end - sample.observation.observed_at).total_seconds())
        weighted_sum += sample.estimated_wbgt_c * seconds
        total_seconds += seconds
    if total_seconds == 0:
        return ordered[-1].estimated_wbgt_c
    return weighted_sum / total_seconds


def assess_estimate(
    sample: HeatSample,
    samples: list[HeatSample],
    policy: HeatPolicy,
    previous_risk: RiskLevel | None,
    now: datetime,
) -> HeatAssessment:
    average = weighted_average(samples, now - timedelta(minutes=60), now)
    earliest = min(item.observation.observed_at for item in samples)
    coverage_minutes = min(60.0, max(0.0, (now - earliest).total_seconds() / 60))
    effective = max(sample.estimated_wbgt_c, average)
    calculated_risk = (
        RiskLevel.HIGH if effective >= policy.action_limit_c else RiskLevel.CAUTION
    )
    risk = RiskLevel.HIGH if previous_risk is RiskLevel.HIGH else calculated_risk
    reason = (
        "estimated_action_limit_reached"
        if risk is RiskLevel.HIGH
        else "estimated_below_action_limit"
    )
    return HeatAssessment(
        status="available",
        risk=risk,
        reason=reason,
        evaluated_at=now.astimezone(UTC),
        observation=sample.observation,
        estimated_wbgt_c=sample.estimated_wbgt_c,
        weighted_wbgt_c=average,
        weighting_coverage_minutes=coverage_minutes,
        action_limit_c=policy.action_limit_c,
    )


def unknown_assessment(reason: str, now: datetime) -> HeatAssessment:
    return HeatAssessment(
        status="unknown",
        risk=RiskLevel.UNKNOWN,
        reason=reason,
        evaluated_at=now.astimezone(UTC),
    )


def emulated_assessment(policy: HeatPolicy, now: datetime) -> HeatAssessment:
    # Demo-only synthetic WBGT: slow drift that always stays below the action
    # limit, so emulation can never raise a heat alert.
    phase = now.timestamp() / 300.0
    wave = math.sin(phase)
    value = round(policy.action_limit_c - 2.0 + wave, 1)
    observation = WeatherObservation(
        source="emulated",
        observed_at=now,
        fetched_at=now,
        latitude=0.0,
        longitude=0.0,
        temperature_c=round(30.0 + 1.5 * wave, 1),
        relative_humidity_percent=round(62.0 + 6.0 * math.cos(phase), 1),
        surface_pressure_hpa=round(1011.0 + 0.5 * math.sin(phase * 0.5), 1),
        wind_speed_m_s=round(1.5 + 0.8 * math.sin(phase * 1.7), 1),
        shortwave_radiation_w_m2=600.0,
        direct_radiation_w_m2=420.0,
        direct_normal_irradiance_w_m2=800.0,
    )
    return HeatAssessment(
        status="available",
        risk=RiskLevel.CAUTION,
        reason="emulated_demo_data",
        evaluated_at=now.astimezone(UTC),
        observation=observation,
        estimated_wbgt_c=value,
        weighted_wbgt_c=value,
        weighting_coverage_minutes=60.0,
        action_limit_c=policy.action_limit_c,
        uncertainty="emulated_demo_data_not_colocated_or_calibrated",
    )


def assess_env_sensor(
    observation: MeasuredWbgtObservation,
    policy: HeatPolicy,
    previous_risk: RiskLevel | None,
    *,
    hysteresis_c: float = 1.0,
) -> HeatAssessment:
    value = observation.wbgt_c
    if previous_risk is RiskLevel.HIGH:
        risk = (
            RiskLevel.CAUTION
            if value < policy.action_limit_c - hysteresis_c
            else RiskLevel.HIGH
        )
    else:
        risk = RiskLevel.HIGH if value >= policy.action_limit_c else RiskLevel.CAUTION
    return HeatAssessment(
        status="available",
        risk=risk,
        reason=(
            "env_sensor_action_limit_reached"
            if risk is RiskLevel.HIGH
            else "env_sensor_caution"
        ),
        evaluated_at=observation.observed_at.astimezone(UTC),
        measurement=observation,
        estimated_wbgt_c=value,
        weighted_wbgt_c=value,
        weighting_coverage_minutes=60.0,
        action_limit_c=policy.action_limit_c,
        estimate=True,
        model_version="env-sensor-stull-wetbulb-v1",
        uncertainty="wet_bulb_estimated_from_temperature_humidity_globe_assumed_air_temperature",
        controls="follow_approved_site_heat_plan",
    )


def assess_measured(
    observation: MeasuredWbgtObservation,
    policy: HeatPolicy,
    previous_risk: RiskLevel | None,
    *,
    hysteresis_c: float = 1.0,
) -> HeatAssessment:
    value = observation.wbgt_c
    if previous_risk is RiskLevel.HIGH:
        risk = (
            RiskLevel.CAUTION
            if value < policy.action_limit_c - hysteresis_c
            else RiskLevel.HIGH
        )
    else:
        risk = RiskLevel.HIGH if value >= policy.action_limit_c else RiskLevel.CAUTION
    return HeatAssessment(
        status="available",
        risk=risk,
        reason="measured_action_limit_reached" if risk is RiskLevel.HIGH else "measured_caution",
        evaluated_at=observation.observed_at.astimezone(UTC),
        measurement=observation,
        estimated_wbgt_c=value,
        weighted_wbgt_c=value,
        weighting_coverage_minutes=60.0,
        action_limit_c=policy.action_limit_c,
        estimate=False,
        model_version="colocated-wbgt-sensor-v1",
        uncertainty="colocated_sensor_measurement_with_recorded_calibration",
        controls="follow_approved_site_heat_plan",
    )
