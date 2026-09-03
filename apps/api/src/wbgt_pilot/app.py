import asyncio
import hmac
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.responses import Response as FastApiResponse
from pydantic import BaseModel, ValidationError

from wbgt_pilot.auth import AuthenticatedSession, AuthService, LoginThrottledError, SessionStore
from wbgt_pilot.env_sensor import (
    EnvSensorReader,
    EnvSensorStore,
    parse_telemetry,
)
from wbgt_pilot.event_store import (
    DeliveryStatus,
    EventAcknowledgementConflictError,
    EventNotFoundError,
    EventStore,
)
from wbgt_pilot.events import Event, EventState, EventType
from wbgt_pilot.heat import (
    Acclimatization,
    Clothing,
    HeatAssessment,
    HeatPolicy,
    HeatScreeningService,
    HeatStore,
    RiskLevel,
    Workload,
)
from wbgt_pilot.measured_wbgt import MeasuredWbgtFileReader
from wbgt_pilot.settings import Settings
from wbgt_pilot.source_health import SourceHealthStore
from wbgt_pilot.weather import OpenMeteoClient, WeatherObservation
from wbgt_pilot.whep import MAX_SIGNAL_BODY_BYTES, WhepProxy, WhepProxyError, WhepResponse

MAX_ENV_TELEMETRY_BODY_BYTES = 4096


class MediaMtxPath(BaseModel):
    name: str
    online: bool


class MediaMtxPaths(BaseModel):
    items: list[MediaMtxPath]


class MonitoringState(BaseModel):
    camera: str
    status: Literal["live", "offline", "unavailable"]


class LoginRequest(BaseModel):
    username: str
    password: str


class DeliveryResponse(BaseModel):
    schema_version: Literal["1"] = "1"
    state: Literal[
        "pending", "retrying", "delivered", "action_required", "healthy", "idle"
    ]
    attempt_count: int
    last_attempt_at: str | None
    delivered_at: str | None
    next_attempt_at: str | None
    last_error: str | None
    last_status_code: int | None

    @classmethod
    def from_status(cls, delivery: DeliveryStatus) -> "DeliveryResponse":
        def timestamp(value: datetime | None) -> str | None:
            return value.isoformat().replace("+00:00", "Z") if value is not None else None

        return cls(
            state=delivery.state,
            attempt_count=delivery.attempt_count,
            last_attempt_at=timestamp(delivery.last_attempt_at),
            delivered_at=timestamp(delivery.delivered_at),
            next_attempt_at=timestamp(delivery.next_attempt_at),
            last_error=delivery.last_error,
            last_status_code=delivery.last_status_code,
        )


class EventResponse(BaseModel):
    schema_version: Literal["1"] = "1"
    event_id: str
    event_type: EventType
    source_id: str
    observed_at: str
    state: EventState
    acknowledged_by: str | None
    acknowledged_at: str | None
    snapshot_available: bool
    model_version: str | None
    model_checksum: str | None
    confirmation_latency_seconds: float | None
    track_ref: str | None
    delivery: DeliveryResponse

    @classmethod
    def from_event(cls, event: Event, delivery: DeliveryStatus) -> "EventResponse":
        return cls(
            event_id=event.event_id,
            event_type=event.event_type,
            source_id=event.source_id,
            observed_at=event.observed_at.isoformat().replace("+00:00", "Z"),
            state=event.state,
            acknowledged_by=event.acknowledged_by,
            acknowledged_at=(
                event.acknowledged_at.isoformat().replace("+00:00", "Z")
                if event.acknowledged_at is not None
                else None
            ),
            snapshot_available=event.snapshot_path is not None,
            model_version=event.model_version,
            model_checksum=event.model_checksum,
            confirmation_latency_seconds=event.confirmation_latency_seconds,
            track_ref=event.track_ref,
            delivery=DeliveryResponse.from_status(delivery),
        )


class DeviceResponse(BaseModel):
    device_id: str
    kind: Literal["camera"]
    status: Literal["live", "offline", "unavailable", "connecting", "stale", "stopped"]
    last_frame_at: str | None = None
    frame_age_seconds: float | None = None
    reconnect_attempts: int = 0
    model_version: str | None = None
    model_checksum: str | None = None


class PublicSettingsResponse(BaseModel):
    site_id: str
    camera_path: str
    snapshot_retention_days: int
    heat_screening: Literal["estimated_outdoor", "sensor_required"]
    heat_workload: str
    heat_acclimatization: str
    heat_clothing: str
    notification_delivery: Literal["enabled", "disabled"]


class WeatherInputResponse(BaseModel):
    source: str
    observed_at: str
    latitude: float
    longitude: float
    temperature_c: float
    relative_humidity_percent: float
    surface_pressure_hpa: float
    wind_speed_m_s: float
    shortwave_radiation_w_m2: float
    direct_radiation_w_m2: float
    direct_normal_irradiance_w_m2: float

    @classmethod
    def from_observation(cls, observation: WeatherObservation) -> "WeatherInputResponse":
        return cls(
            source=observation.source,
            observed_at=observation.observed_at.isoformat().replace("+00:00", "Z"),
            latitude=observation.latitude,
            longitude=observation.longitude,
            temperature_c=observation.temperature_c,
            relative_humidity_percent=observation.relative_humidity_percent,
            surface_pressure_hpa=observation.surface_pressure_hpa,
            wind_speed_m_s=observation.wind_speed_m_s,
            shortwave_radiation_w_m2=observation.shortwave_radiation_w_m2,
            direct_radiation_w_m2=observation.direct_radiation_w_m2,
            direct_normal_irradiance_w_m2=observation.direct_normal_irradiance_w_m2,
        )


class MeasuredInputResponse(BaseModel):
    source_id: str
    observed_at: str
    calibrated_at: str | None
    natural_wet_bulb_c: float
    globe_temperature_c: float
    dry_bulb_c: float
    relative_humidity_percent: float | None = None


class EnvTelemetryResponse(BaseModel):
    device_id: str
    temperature_c: float
    relative_humidity_percent: float
    observed_at: str
    received_at: str


class HeatResponse(BaseModel):
    schema_version: Literal["1"] = "1"
    status: Literal["available", "unknown"]
    risk: RiskLevel
    reason: str
    evaluated_at: str
    estimated_wbgt_c: float | None
    weighted_wbgt_c: float | None
    weighting_coverage_minutes: float
    action_limit_c: float | None
    model_version: str
    rule_version: str
    estimate: bool
    uncertainty: str
    controls: str
    weather: WeatherInputResponse | None
    measurement: MeasuredInputResponse | None

    @classmethod
    def from_assessment(cls, assessment: HeatAssessment) -> "HeatResponse":
        return cls(
            status=assessment.status,
            risk=assessment.risk,
            reason=assessment.reason,
            evaluated_at=assessment.evaluated_at.isoformat().replace("+00:00", "Z"),
            estimated_wbgt_c=assessment.estimated_wbgt_c,
            weighted_wbgt_c=assessment.weighted_wbgt_c,
            weighting_coverage_minutes=assessment.weighting_coverage_minutes,
            action_limit_c=assessment.action_limit_c,
            model_version=assessment.model_version,
            rule_version=assessment.rule_version,
            estimate=assessment.estimate,
            uncertainty=assessment.uncertainty,
            controls=assessment.controls,
            weather=(
                WeatherInputResponse.from_observation(assessment.observation)
                if assessment.observation is not None
                else None
            ),
            measurement=(
                MeasuredInputResponse(
                    source_id=assessment.measurement.source_id,
                    observed_at=assessment.measurement.observed_at.isoformat().replace(
                        "+00:00", "Z"
                    ),
                    calibrated_at=(
                        assessment.measurement.calibrated_at.isoformat().replace("+00:00", "Z")
                        if assessment.measurement.calibrated_at is not None
                        else None
                    ),
                    natural_wet_bulb_c=assessment.measurement.natural_wet_bulb_c,
                    globe_temperature_c=assessment.measurement.globe_temperature_c,
                    dry_bulb_c=assessment.measurement.dry_bulb_c,
                    relative_humidity_percent=assessment.measurement.relative_humidity_percent,
                )
                if assessment.measurement is not None
                else None
            ),
        )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield


def create_app(
    mediamtx_transport: httpx.AsyncBaseTransport | None = None,
    weather_transport: httpx.AsyncBaseTransport | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    runtime_settings = settings or Settings.model_validate({})
    app = FastAPI(title="WBGT Field Pilot API", lifespan=lifespan)
    auth = AuthService(
        runtime_settings.supervisor_username,
        runtime_settings.supervisor_password.get_secret_value(),
        SessionStore(runtime_settings.data_dir),
    )
    event_store = EventStore(runtime_settings.data_dir)
    event_store.purge_before(
        datetime.now(UTC) - timedelta(days=runtime_settings.snapshot_retention_days),
        runtime_settings.data_dir,
    )
    source_health_store = SourceHealthStore(runtime_settings.data_dir)
    heat_store = HeatStore(runtime_settings.data_dir)
    env_sensor_store = EnvSensorStore()
    heat_service = HeatScreeningService(
        OpenMeteoClient(transport=weather_transport),
        heat_store,
        environment=runtime_settings.site_environment,
        latitude=runtime_settings.site_latitude,
        longitude=runtime_settings.site_longitude,
        max_age=timedelta(minutes=runtime_settings.weather_max_age_minutes),
        policy=HeatPolicy(
            Workload(runtime_settings.heat_workload),
            Acclimatization(runtime_settings.heat_acclimatization),
            Clothing(runtime_settings.heat_clothing),
        ),
        measured_reader=(
            MeasuredWbgtFileReader(
                runtime_settings.measured_wbgt_path,
                max_age=timedelta(
                    minutes=runtime_settings.measured_wbgt_max_age_minutes
                ),
                calibration_max_age=timedelta(
                    days=runtime_settings.measured_wbgt_calibration_max_age_days
                ),
            )
            if runtime_settings.measured_wbgt_path is not None
            else None
        ),
        env_reader=(
            EnvSensorReader(
                env_sensor_store,
                device_id=runtime_settings.env_sensor_device_id,
                max_age=timedelta(minutes=runtime_settings.env_sensor_max_age_minutes),
            )
            if runtime_settings.env_sensor_device_id is not None
            else None
        ),
        emulate=runtime_settings.heat_emulate,
    )
    whep_proxy = WhepProxy(
        base_url=str(runtime_settings.mediamtx_webrtc_url),
        camera_path=runtime_settings.camera_path,
        reader_user=runtime_settings.mtx_reader_user,
        reader_password=(
            runtime_settings.mtx_reader_password.get_secret_value()
            if runtime_settings.mtx_reader_password is not None
            else None
        ),
        transport=mediamtx_transport,
    )

    def event_response(event: Event) -> EventResponse:
        delivery = event_store.delivery_status(event.event_id)
        if delivery is None:
            raise RuntimeError(f"missing outbox status for event {event.event_id}")
        return EventResponse.from_event(event, delivery)

    def require_session(
        wbgt_session: str | None = Cookie(default=None),
    ) -> AuthenticatedSession:
        if wbgt_session is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="authentication required",
            )
        session = auth.session(wbgt_session)
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="authentication required",
            )
        return session

    def require_csrf(
        request: Request,
        session: AuthenticatedSession = Depends(require_session),
        csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
        origin: str | None = Header(default=None),
    ) -> AuthenticatedSession:
        if origin is not None and origin != str(request.base_url).removesuffix("/"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="invalid origin")
        if csrf_token is None or not auth.csrf_matches(session, csrf_token):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="invalid CSRF token")
        return session

    @app.get("/health", tags=["operations"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/sensors/env-telemetry", tags=["sensors"])
    async def ingest_env_telemetry(request: Request) -> dict[str, str]:
        if runtime_settings.env_sensor_ingest_token is None:
            raise HTTPException(status_code=404, detail="sensor ingestion disabled")
        supplied = request.headers.get("x-device-token")
        expected = runtime_settings.env_sensor_ingest_token.get_secret_value()
        if supplied is None or not hmac.compare_digest(supplied, expected):
            raise HTTPException(status_code=401, detail="invalid device token")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_ENV_TELEMETRY_BODY_BYTES:
                raise HTTPException(status_code=413, detail="telemetry payload too large")
        try:
            telemetry = parse_telemetry(bytes(body), datetime.now(UTC))
        except (ValidationError, ValueError, json.JSONDecodeError):
            raise HTTPException(status_code=400, detail="invalid telemetry payload") from None
        env_sensor_store.record(telemetry)
        return {
            "status": "accepted",
            "received_at": telemetry.received_at.isoformat().replace("+00:00", "Z"),
        }

    @app.get("/sensors/env-telemetry", response_model=EnvTelemetryResponse, tags=["sensors"])
    async def latest_env_telemetry(
        _: AuthenticatedSession = Depends(require_session),
    ) -> EnvTelemetryResponse:
        if runtime_settings.env_sensor_device_id is None:
            raise HTTPException(status_code=404, detail="sensor ingestion disabled")
        telemetry = env_sensor_store.latest()
        if telemetry is None:
            raise HTTPException(status_code=404, detail="no telemetry received yet")
        return EnvTelemetryResponse(
            device_id=telemetry.device_id,
            temperature_c=telemetry.temperature_c,
            relative_humidity_percent=telemetry.relative_humidity_percent,
            observed_at=telemetry.observed_at.isoformat().replace("+00:00", "Z"),
            received_at=telemetry.received_at.isoformat().replace("+00:00", "Z"),
        )

    @app.post("/auth/login", status_code=204, tags=["auth"])
    async def login(credentials: LoginRequest, request: Request, response: Response) -> None:
        client_address = request.client.host if request.client is not None else "unknown"
        try:
            session = auth.login(credentials.username, credentials.password, client_address)
        except LoginThrottledError:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="too many login attempts",
            ) from None
        if session is None:
            raise HTTPException(status_code=401, detail="invalid credentials")
        response.set_cookie(
            key="wbgt_session",
            value=session.session_token,
            max_age=8 * 60 * 60,
            secure=runtime_settings.session_cookie_secure,
            httponly=True,
            samesite="strict",
        )
        response.set_cookie(
            key="wbgt_csrf",
            value=session.csrf_token,
            max_age=8 * 60 * 60,
            secure=runtime_settings.session_cookie_secure,
            httponly=False,
            samesite="strict",
        )

    @app.get("/auth/me", tags=["auth"])
    async def current_supervisor(
        session: AuthenticatedSession = Depends(require_session),
    ) -> dict[str, str]:
        return {"username": session.username}

    @app.post("/auth/logout", status_code=204, tags=["auth"])
    async def logout(
        response: Response,
        session: AuthenticatedSession = Depends(require_csrf),
    ) -> None:
        auth.logout(session)
        response.delete_cookie(
            "wbgt_session",
            secure=runtime_settings.session_cookie_secure,
            httponly=True,
            samesite="strict",
        )
        response.delete_cookie(
            "wbgt_csrf",
            secure=runtime_settings.session_cookie_secure,
            samesite="strict",
        )

    @app.get("/monitoring", response_model=MonitoringState, tags=["operations"])
    async def monitoring(
        _: AuthenticatedSession = Depends(require_session),
    ) -> MonitoringState:
        try:
            async with httpx.AsyncClient(
                transport=mediamtx_transport,
                timeout=httpx.Timeout(2.0),
            ) as client:
                response = await client.get(str(runtime_settings.mediamtx_api_url))
                response.raise_for_status()
            paths = MediaMtxPaths.model_validate(response.json())
        except (httpx.HTTPError, ValidationError, ValueError):
            return MonitoringState(camera=runtime_settings.camera_path, status="unavailable")

        camera = next(
            (path for path in paths.items if path.name == runtime_settings.camera_path),
            None,
        )
        status: Literal["live", "offline"] = (
            "live" if camera is not None and camera.online else "offline"
        )
        return MonitoringState(camera=runtime_settings.camera_path, status=status)

    def preview_response(response: WhepResponse) -> FastApiResponse:
        return FastApiResponse(
            content=response.content,
            status_code=response.status_code,
            headers=response.headers,
        )

    def require_media_type(request: Request, expected: str) -> None:
        media_type = request.headers.get("content-type", "").partition(";")[0].lower()
        if media_type != expected:
            raise HTTPException(status_code=415, detail="unsupported preview media type")

    async def signaling_body(request: Request) -> bytes:
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > MAX_SIGNAL_BODY_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="preview signaling payload too large",
                    )
            except ValueError:
                raise HTTPException(status_code=400, detail="invalid content length") from None
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_SIGNAL_BODY_BYTES:
                raise HTTPException(status_code=413, detail="preview signaling payload too large")
        return bytes(body)

    @app.options("/preview/whep", tags=["operations"])
    async def whep_options(
        _: AuthenticatedSession = Depends(require_session),
    ) -> FastApiResponse:
        try:
            return preview_response(await whep_proxy.options())
        except WhepProxyError as error:
            raise HTTPException(error.status_code, error.detail) from None

    @app.post("/preview/whep", tags=["operations"])
    async def whep_offer(
        request: Request,
        session: AuthenticatedSession = Depends(require_session),
    ) -> FastApiResponse:
        require_media_type(request, "application/sdp")
        try:
            offer = await signaling_body(request)
            return preview_response(await whep_proxy.create(offer, session.token))
        except WhepProxyError as error:
            raise HTTPException(error.status_code, error.detail) from None

    @app.patch("/preview/whep/{session_id}", tags=["operations"])
    async def whep_candidate(
        session_id: str,
        request: Request,
        session: AuthenticatedSession = Depends(require_session),
        if_match: str | None = Header(default=None, alias="If-Match"),
    ) -> FastApiResponse:
        require_media_type(request, "application/trickle-ice-sdpfrag")
        try:
            return preview_response(
                await whep_proxy.patch(
                    session_id,
                    session.token,
                    await signaling_body(request),
                    if_match,
                )
            )
        except WhepProxyError as error:
            raise HTTPException(error.status_code, error.detail) from None

    @app.delete("/preview/whep/{session_id}", tags=["operations"])
    async def whep_delete(
        session_id: str,
        session: AuthenticatedSession = Depends(require_session),
    ) -> FastApiResponse:
        try:
            return preview_response(await whep_proxy.delete(session_id, session.token))
        except WhepProxyError as error:
            raise HTTPException(error.status_code, error.detail) from None

    @app.get("/events", response_model=list[EventResponse], tags=["events"])
    async def events(
        _: AuthenticatedSession = Depends(require_session),
    ) -> list[EventResponse]:
        return [event_response(event) for event in event_store.list_recent()]

    @app.get("/events/{event_id}", response_model=EventResponse, tags=["events"])
    async def event_detail(
        event_id: str,
        _: AuthenticatedSession = Depends(require_session),
    ) -> EventResponse:
        event = event_store.get(event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="event not found")
        return event_response(event)

    @app.get("/event-stream", tags=["events"])
    async def event_stream(
        request: Request,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
        _: AuthenticatedSession = Depends(require_session),
    ) -> StreamingResponse:
        try:
            cursor = int(last_event_id or "0")
            if cursor < 0:
                raise ValueError
        except ValueError:
            raise HTTPException(status_code=400, detail="invalid Last-Event-ID") from None

        async def changes() -> AsyncIterator[str]:
            nonlocal cursor
            heartbeat_due = datetime.now(UTC) + timedelta(seconds=15)
            while not await request.is_disconnected():
                pending = await asyncio.to_thread(event_store.changes_after, cursor)
                for change in pending:
                    event = await asyncio.to_thread(event_store.get, change.event_id)
                    if event is None:
                        cursor = change.sequence
                        continue
                    payload = {
                        "schema_version": "1",
                        "change_type": change.change_type,
                        "event": (
                            await asyncio.to_thread(event_response, event)
                        ).model_dump(mode="json"),
                    }
                    yield (
                        f"id: {change.sequence}\n"
                        f"event: event-state\n"
                        f"data: {json.dumps(payload, separators=(',', ':'))}\n\n"
                    )
                    cursor = change.sequence
                now = datetime.now(UTC)
                if now >= heartbeat_due:
                    yield ": heartbeat\n\n"
                    heartbeat_due = now + timedelta(seconds=15)
                await asyncio.sleep(0.25)

        return StreamingResponse(
            changes(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post(
        "/events/{event_id}/acknowledge",
        response_model=EventResponse,
        tags=["events"],
    )
    async def acknowledge_event(
        event_id: str,
        session: AuthenticatedSession = Depends(require_csrf),
    ) -> EventResponse:
        try:
            event = event_store.acknowledge(event_id, session.username)
        except EventNotFoundError:
            raise HTTPException(status_code=404, detail="event not found") from None
        except EventAcknowledgementConflictError:
            raise HTTPException(status_code=409, detail="event is not active") from None
        return event_response(event)

    @app.get("/delivery", response_model=DeliveryResponse, tags=["notifications"])
    async def delivery_health(
        _: AuthenticatedSession = Depends(require_session),
    ) -> DeliveryResponse:
        return DeliveryResponse.from_status(event_store.delivery_health())

    @app.get("/heat", response_model=HeatResponse, tags=["heat"])
    async def heat_screening(
        _: AuthenticatedSession = Depends(require_session),
    ) -> HeatResponse:
        assessment = await heat_service.screen()
        if assessment.risk is RiskLevel.HIGH and assessment.observation is not None:
            active_heat = next(
                (
                    event
                    for event in event_store.list_recent()
                    if event.event_type is EventType.HEAT and event.state is EventState.ACTIVE
                ),
                None,
            )
            if active_heat is None:
                event = (
                    Event.new(
                        EventType.HEAT,
                        "weather-estimate",
                        assessment.observation.observed_at,
                    )
                    .transition(EventState.MODEL_CONFIRMED)
                    .transition(EventState.ACTIVE)
                )
                event_store.create(
                    event,
                    idempotency_key=(
                        f"heat:{assessment.rule_version}:"
                        f"{assessment.observation.observed_at:%Y%m%d%H}"
                    ),
                )
        return HeatResponse.from_assessment(assessment)

    @app.post(
        "/events/{event_id}/delivery/retry",
        response_model=DeliveryResponse,
        tags=["notifications"],
    )
    async def retry_delivery(
        event_id: str,
        _: AuthenticatedSession = Depends(require_csrf),
    ) -> DeliveryResponse:
        if event_store.get(event_id) is None:
            raise HTTPException(status_code=404, detail="event not found")
        delivery = event_store.retry_delivery(event_id, datetime.now(UTC))
        return DeliveryResponse.from_status(delivery)

    @app.get("/events/{event_id}/snapshot", tags=["events"])
    async def event_snapshot(
        event_id: str,
        _: AuthenticatedSession = Depends(require_session),
    ) -> FileResponse:
        event = event_store.get(event_id)
        if event is None or event.snapshot_path is None:
            raise HTTPException(status_code=404, detail="snapshot not found")
        data_root = runtime_settings.data_dir.resolve()
        snapshot = (data_root / event.snapshot_path).resolve()
        if data_root not in snapshot.parents or not snapshot.is_file():
            raise HTTPException(status_code=404, detail="snapshot not found")
        return FileResponse(snapshot, media_type="image/jpeg")

    @app.get("/devices", response_model=list[DeviceResponse], tags=["operations"])
    async def devices(
        session: AuthenticatedSession = Depends(require_session),
    ) -> list[DeviceResponse]:
        state = await monitoring(session)
        worker_health = source_health_store.read()
        if worker_health is None or worker_health.source_id != state.camera:
            return [
                DeviceResponse(
                    device_id=state.camera,
                    kind="camera",
                    status="unavailable",
                )
            ]
        now = datetime.now(UTC)
        worker_state = worker_health.effective_state(
            now, timedelta(seconds=runtime_settings.worker_stale_after_seconds)
        )
        frame_age = (
            max(0.0, (now - worker_health.last_frame_at).total_seconds())
            if worker_health.last_frame_at is not None
            else None
        )
        return [
            DeviceResponse(
                device_id=state.camera,
                kind="camera",
                status=worker_state,
                last_frame_at=(
                    worker_health.last_frame_at.isoformat().replace("+00:00", "Z")
                    if worker_health.last_frame_at is not None
                    else None
                ),
                frame_age_seconds=frame_age,
                reconnect_attempts=worker_health.reconnect_attempts,
                model_version=worker_health.model_version,
                model_checksum=worker_health.model_checksum,
            )
        ]

    @app.get("/settings", response_model=PublicSettingsResponse, tags=["operations"])
    async def public_settings(
        _: AuthenticatedSession = Depends(require_session),
    ) -> PublicSettingsResponse:
        return PublicSettingsResponse(
            site_id=runtime_settings.site_id,
            camera_path=runtime_settings.camera_path,
            snapshot_retention_days=runtime_settings.snapshot_retention_days,
            heat_screening=(
                "estimated_outdoor"
                if runtime_settings.site_environment == "outdoor"
                else "sensor_required"
            ),
            heat_workload=runtime_settings.heat_workload,
            heat_acclimatization=runtime_settings.heat_acclimatization,
            heat_clothing=runtime_settings.heat_clothing,
            notification_delivery=(
                "enabled" if runtime_settings.ntfy_endpoint is not None else "disabled"
            ),
        )

    return app


app = create_app()
