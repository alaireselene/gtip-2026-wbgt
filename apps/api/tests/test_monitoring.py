from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from wbgt_pilot.app import create_app
from wbgt_pilot.settings import Settings
from wbgt_pilot.source_health import SourceHealth, SourceHealthStore
from wbgt_pilot.whep import MAX_SIGNAL_BODY_BYTES, WhepSessionStore


def authenticated_client(transport: httpx.AsyncBaseTransport, data_dir: Path) -> TestClient:
    client = TestClient(
        create_app(
            mediamtx_transport=transport,
            settings=Settings(
                data_dir=data_dir,
                supervisor_username="supervisor",
                supervisor_password="correct horse battery staple",
            ),
        ),
        base_url="https://testserver",
    )
    response = client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )
    assert response.status_code == 204
    return client


def test_monitoring_when_camera_is_online_returns_live(tmp_path: Path) -> None:
    # Given: MediaMTX reports the configured camera path as online
    def list_paths(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "itemCount": 1,
                "pageCount": 1,
                "items": [{"name": "camera-01", "online": True}],
            },
        )

    transport = httpx.MockTransport(list_paths)

    # When: the dashboard monitoring endpoint is requested
    with authenticated_client(transport, tmp_path) as client:
        response = client.get("/monitoring")

    # Then: the dashboard receives a live ingest state
    assert response.status_code == 200
    assert response.json() == {"camera": "camera-01", "status": "live"}


def test_monitoring_when_camera_is_offline_returns_offline(tmp_path: Path) -> None:
    # Given: MediaMTX reports the configured camera path as offline
    def list_paths(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "itemCount": 1,
                "pageCount": 1,
                "items": [{"name": "camera-01", "online": False}],
            },
        )

    transport = httpx.MockTransport(list_paths)

    # When: the dashboard monitoring endpoint is requested
    with authenticated_client(transport, tmp_path) as client:
        response = client.get("/monitoring")

    # Then: the dashboard receives an offline ingest state
    assert response.status_code == 200
    assert response.json() == {"camera": "camera-01", "status": "offline"}


def test_whep_preview_requires_authentication_and_proxies_session_lifecycle(
    tmp_path: Path,
) -> None:
    requested: list[tuple[str, str]] = []

    def media(request: httpx.Request) -> httpx.Response:
        requested.append((request.method, str(request.url)))
        assert request.headers["authorization"].startswith("Basic ")
        if request.method == "OPTIONS":
            return httpx.Response(204, headers={"link": '<stun:stun.example>; rel="ice-server"'})
        if request.method == "POST":
            assert request.headers["content-type"] == "application/sdp"
            return httpx.Response(
                201,
                content=b"v=0\r\nanswer",
                headers={
                    "content-type": "application/sdp",
                    "location": "/camera-01/whep/upstream-session",
                },
            )
        if request.method == "PATCH":
            assert request.headers["content-type"] == "application/trickle-ice-sdpfrag"
            assert request.headers["if-match"] == "*"
            return httpx.Response(204)
        assert request.method == "DELETE"
        return httpx.Response(204)

    app = create_app(
        mediamtx_transport=httpx.MockTransport(media),
        settings=Settings(
            data_dir=tmp_path,
            supervisor_username="supervisor",
            supervisor_password="correct horse battery staple",
            mtx_reader_user="reader",
            mtx_reader_password="reader-password-for-tests",
        ),
    )
    with TestClient(app, base_url="https://testserver") as client:
        assert client.options("/preview/whep").status_code == 401
        assert client.post(
            "/preview/whep",
            content=b"v=0\r\noffer",
            headers={"Content-Type": "application/sdp"},
        ).status_code == 401
        assert client.post(
            "/auth/login",
            json={"username": "supervisor", "password": "correct horse battery staple"},
        ).status_code == 204

        options = client.options("/preview/whep")
        offer = client.post(
            "/preview/whep",
            content=b"v=0\r\noffer",
            headers={"Content-Type": "application/sdp"},
        )
        session_path = f"/preview/{offer.headers['location']}"
        candidate = client.patch(
            session_path,
            content=b"a=ice-ufrag:test\r\n",
            headers={
                "Content-Type": "application/trickle-ice-sdpfrag",
                "If-Match": "*",
            },
        )
        deleted = client.delete(session_path)

    assert options.status_code == 204
    assert options.headers["link"] == '<stun:stun.example>; rel="ice-server"'
    assert offer.status_code == 201
    assert offer.content == b"v=0\r\nanswer"
    assert offer.headers["location"].startswith("whep/")
    assert offer.headers["cache-control"] == "no-store"
    assert candidate.status_code == 204
    assert deleted.status_code == 204
    assert requested == [
        ("OPTIONS", "http://127.0.0.1:8889/camera-01/whep"),
        ("POST", "http://127.0.0.1:8889/camera-01/whep"),
        ("PATCH", "http://127.0.0.1:8889/camera-01/whep/upstream-session"),
        ("DELETE", "http://127.0.0.1:8889/camera-01/whep/upstream-session"),
    ]


def test_whep_preview_rejects_untrusted_upstream_session_location(tmp_path: Path) -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            201,
            content=b"v=0\r\nanswer",
            headers={"location": "http://attacker.example/session"},
        )
    )
    with authenticated_client(transport, tmp_path) as client:
        response = client.post(
            "/preview/whep",
            content=b"v=0\r\noffer",
            headers={"Content-Type": "application/sdp"},
        )

    assert response.status_code == 503
    assert response.json() == {"detail": "preview unavailable"}


def test_whep_preview_rejects_oversized_offer_before_forwarding(tmp_path: Path) -> None:
    forwarded = False

    def media(_: httpx.Request) -> httpx.Response:
        nonlocal forwarded
        forwarded = True
        return httpx.Response(500)

    with authenticated_client(httpx.MockTransport(media), tmp_path) as client:
        response = client.post(
            "/preview/whep",
            content=b"x" * (MAX_SIGNAL_BODY_BYTES + 1),
            headers={"Content-Type": "application/sdp"},
        )

    assert response.status_code == 413
    assert forwarded is False


def test_whep_session_is_bound_to_the_authenticated_session() -> None:
    sessions = WhepSessionStore()
    session_id = sessions.create(
        "http://127.0.0.1:8889/camera-01/whep/upstream-session",
        "first-supervisor-session",
    )

    assert sessions.resolve(session_id, "different-supervisor-session") is None
    assert sessions.remove(session_id, "different-supervisor-session") is None
    assert sessions.resolve(session_id, "first-supervisor-session") is not None


def test_devices_when_worker_heartbeat_expires_reports_stale(tmp_path: Path) -> None:
    old_frame = datetime.now(UTC) - timedelta(seconds=10)
    SourceHealthStore(tmp_path).write(
        SourceHealth(
            source_id="camera-01",
            state="live",
            updated_at=old_frame,
            last_frame_at=old_frame,
            reconnect_attempts=2,
            model_version="fall.pt",
            model_checksum="a" * 64,
        )
    )
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200, json={"items": [{"name": "camera-01", "online": True}]}
        )
    )

    with authenticated_client(transport, tmp_path) as client:
        response = client.get("/devices")

    assert response.status_code == 200
    assert response.json()[0]["status"] == "stale"
    assert response.json()[0]["frame_age_seconds"] >= 10
    assert response.json()[0]["model_checksum"] == "a" * 64


def test_devices_when_ingest_is_live_but_worker_never_started_reports_unavailable(
    tmp_path: Path,
) -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200, json={"items": [{"name": "camera-01", "online": True}]}
        )
    )

    with authenticated_client(transport, tmp_path) as client:
        response = client.get("/devices")

    assert response.status_code == 200
    assert response.json()[0]["status"] == "unavailable"
    assert response.json()[0]["model_version"] is None
