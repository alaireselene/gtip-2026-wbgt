from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from wbgt_pilot.app import create_app
from wbgt_pilot.event_store import EventStore
from wbgt_pilot.events import Event, EventState, EventType
from wbgt_pilot.settings import Settings


def test_events_when_supervisor_is_authenticated_returns_persisted_history(tmp_path: Path) -> None:
    # Given: a persisted local alert and authenticated supervisor
    observed_at = datetime.now(UTC).replace(microsecond=0)
    event = Event.new(EventType.FALL, "camera-01", observed_at)
    store = EventStore(tmp_path)
    store.create(event, idempotency_key="camera-01:fall:2026-08-01T00:00:00Z")
    settings = Settings(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
    )
    client = TestClient(create_app(settings=settings), base_url="http://testserver")
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    # When: the dashboard requests alert history
    response = client.get("/events")

    # Then: it receives the durable event state
    assert response.status_code == 200
    assert response.json() == [
        {
            "schema_version": "1",
            "event_id": event.event_id,
            "event_type": "fall",
            "source_id": "camera-01",
            "observed_at": observed_at.isoformat().replace("+00:00", "Z"),
            "state": "candidate",
            "acknowledged_by": None,
            "acknowledged_at": None,
            "snapshot_available": False,
            "model_version": None,
            "model_checksum": None,
            "confirmation_latency_seconds": None,
            "track_ref": None,
            "delivery": {
                "schema_version": "1",
                "state": "pending",
                "attempt_count": 0,
                "last_attempt_at": None,
                "delivered_at": None,
                "next_attempt_at": None,
                "last_error": None,
                "last_status_code": None,
            },
        }
    ]


def test_active_event_when_supervisor_acknowledges_records_actor_and_time(tmp_path: Path) -> None:
    event = (
        Event.new(EventType.FALL, "camera-01", datetime.now(UTC))
        .transition(EventState.MODEL_CONFIRMED)
        .transition(EventState.ACTIVE)
    )
    store = EventStore(tmp_path)
    store.create(event, idempotency_key="active-fall")
    store.close()
    settings = Settings(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
    )
    client = TestClient(create_app(settings=settings), base_url="http://testserver")
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    response = client.post(
        f"/events/{event.event_id}/acknowledge",
        headers={"X-CSRF-Token": client.cookies["wbgt_csrf"]},
    )

    assert response.status_code == 200
    assert response.json()["state"] == "acknowledged"
    assert response.json()["acknowledged_by"] == "supervisor"
    assert response.json()["acknowledged_at"] is not None


def test_candidate_event_when_acknowledged_returns_conflict(tmp_path: Path) -> None:
    event = Event.new(EventType.FALL, "camera-01", datetime.now(UTC))
    store = EventStore(tmp_path)
    store.create(event, idempotency_key="candidate-fall")
    store.close()
    settings = Settings(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
    )
    client = TestClient(create_app(settings=settings), base_url="http://testserver")
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    response = client.post(
        f"/events/{event.event_id}/acknowledge",
        headers={"X-CSRF-Token": client.cookies["wbgt_csrf"]},
    )

    assert response.status_code == 409


def test_dashboard_support_routes_return_only_public_configuration(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
    )
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200,
            json={"items": [{"name": "camera-01", "online": True}]},
        )
    )
    client = TestClient(
        create_app(settings=settings, mediamtx_transport=transport),
        base_url="http://testserver",
    )
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    devices = client.get("/devices")
    public_settings = client.get("/settings")

    assert devices.json() == [
        {
            "device_id": "camera-01",
            "kind": "camera",
            "status": "unavailable",
            "last_frame_at": None,
            "frame_age_seconds": None,
            "reconnect_attempts": 0,
            "model_version": None,
            "model_checksum": None,
        }
    ]
    assert public_settings.json() == {
        "site_id": "site-01",
        "camera_path": "camera-01",
        "snapshot_retention_days": 7,
        "heat_screening": "sensor_required",
        "heat_workload": "moderate",
        "heat_acclimatization": "unacclimatized",
        "heat_clothing": "work_clothes",
        "notification_delivery": "disabled",
    }
    assert "password" not in public_settings.text


def test_event_snapshot_requires_session_and_serves_only_stored_evidence(tmp_path: Path) -> None:
    event = (
        Event.new(EventType.FALL, "camera-01", datetime.now(UTC))
        .transition(EventState.MODEL_CONFIRMED)
        .transition(EventState.ACTIVE)
        .with_inference_evidence(
            snapshot_path="snapshots/evt_snapshot.jpg",
            model_version="fall.pt",
            model_checksum="a" * 64,
            confirmation_latency_seconds=1.2,
            track_ref="track-7",
        )
    )
    store = EventStore(tmp_path)
    store.create(event, idempotency_key="snapshot-event")
    store.close()
    snapshot_dir = tmp_path / "snapshots"
    snapshot_dir.mkdir()
    (snapshot_dir / "evt_snapshot.jpg").write_bytes(b"jpeg-evidence")
    settings = Settings(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
    )
    client = TestClient(create_app(settings=settings), base_url="http://testserver")

    unauthorized = client.get(f"/events/{event.event_id}/snapshot")
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )
    authorized = client.get(f"/events/{event.event_id}/snapshot")

    assert unauthorized.status_code == 401
    assert authorized.status_code == 200
    assert authorized.content == b"jpeg-evidence"
    assert authorized.headers["content-type"] == "image/jpeg"


def test_event_snapshot_rejects_path_outside_local_data_directory(tmp_path: Path) -> None:
    event = (
        Event.new(EventType.FALL, "camera-01", datetime.now(UTC))
        .transition(EventState.MODEL_CONFIRMED)
        .transition(EventState.ACTIVE)
        .with_inference_evidence(
            snapshot_path="/etc/hosts",
            model_version="fall.pt",
            model_checksum="a" * 64,
            confirmation_latency_seconds=1.2,
            track_ref="track-7",
        )
    )
    store = EventStore(tmp_path)
    store.create(event, idempotency_key="outside-snapshot")
    store.close()
    settings = Settings(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
    )
    client = TestClient(create_app(settings=settings), base_url="http://testserver")
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    response = client.get(f"/events/{event.event_id}/snapshot")

    assert response.status_code == 404


def test_delivery_routes_require_authentication_and_csrf(tmp_path: Path) -> None:
    observed_at = datetime.now(UTC)
    event = Event.new(EventType.FALL, "camera-01", observed_at)
    store = EventStore(tmp_path)
    store.create(event, idempotency_key="delivery-route-event")
    delivery = store.claim_next_delivery(observed_at, timedelta(seconds=30))
    assert delivery is not None
    store.mark_delivery_failed(
        delivery,
        retry_at=None,
        terminal=True,
        error="provider rejected request",
        status_code=403,
    )
    store.close()
    settings = Settings(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
    )
    client = TestClient(create_app(settings=settings), base_url="http://testserver")

    assert client.get("/delivery").status_code == 401
    assert client.get("/event-stream").status_code == 401
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )
    assert client.post(f"/events/{event.event_id}/delivery/retry").status_code == 403

    response = client.post(
        f"/events/{event.event_id}/delivery/retry",
        headers={"X-CSRF-Token": client.cookies["wbgt_csrf"]},
    )

    assert response.status_code == 200
    assert response.json()["state"] == "retrying"
    assert client.get("/delivery").json()["state"] == "retrying"


def test_event_stream_rejects_invalid_recovery_cursor(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
    )
    client = TestClient(create_app(settings=settings), base_url="http://testserver")
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    response = client.get("/event-stream", headers={"Last-Event-ID": "not-a-sequence"})

    assert response.status_code == 400


def test_public_settings_reports_delivery_without_exposing_ntfy_secret(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=False,
        ntfy_endpoint="https://notify.example/private-topic",
        ntfy_token="private-access-token",
    )
    client = TestClient(create_app(settings=settings), base_url="http://testserver")
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    response = client.get("/settings")

    assert response.json()["notification_delivery"] == "enabled"
    assert "private-topic" not in response.text
    assert "private-access-token" not in response.text
