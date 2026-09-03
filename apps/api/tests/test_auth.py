import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from wbgt_pilot.app import create_app
from wbgt_pilot.auth import SessionStore
from wbgt_pilot.settings import Settings


def create_test_settings(data_dir: Path, *, session_cookie_secure: bool = True) -> Settings:
    return Settings(
        data_dir=data_dir,
        supervisor_username="supervisor",
        supervisor_password="correct horse battery staple",
        session_cookie_secure=session_cookie_secure,
    )


def test_monitoring_when_session_is_missing_returns_unauthorized(tmp_path: Path) -> None:
    # Given: a protected local API without a supervisor session
    client = TestClient(create_app(settings=create_test_settings(tmp_path)))

    # When: monitoring is requested
    response = client.get("/monitoring")

    # Then: monitoring data is not exposed
    assert response.status_code == 401


def test_login_when_credentials_are_valid_issues_opaque_session(tmp_path: Path) -> None:
    # Given: a local API configured with supervisor credentials
    client = TestClient(create_app(settings=create_test_settings(tmp_path)))

    # When: the supervisor logs in
    response = client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    # Then: the browser receives secure session and CSRF cookies
    assert response.status_code == 204
    assert response.cookies["wbgt_session"] != "correct horse battery staple"
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "Secure" in response.headers["set-cookie"]
    assert response.cookies["wbgt_csrf"]


def test_login_when_local_cookie_mode_is_enabled_omits_secure_attribute(tmp_path: Path) -> None:
    # Given: the local HTTP dashboard configuration
    client = TestClient(
        create_app(settings=create_test_settings(tmp_path, session_cookie_secure=False))
    )

    # When: the configured supervisor logs in
    response = client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    # Then: Vite's local HTTP origin can retain the session cookie
    assert response.status_code == 204
    assert "Secure" not in response.headers["set-cookie"]


def test_logout_when_csrf_token_is_missing_preserves_session(tmp_path: Path) -> None:
    # Given: a logged-in supervisor
    client = TestClient(create_app(settings=create_test_settings(tmp_path)), base_url="https://testserver")
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    # When: logout omits the CSRF header
    response = client.post("/auth/logout")

    # Then: the request is rejected and the active session remains usable
    assert response.status_code == 403
    assert client.get("/auth/me").status_code == 200


def test_logout_when_origin_is_cross_site_preserves_session(tmp_path: Path) -> None:
    # Given: a logged-in supervisor and a matching CSRF token
    client = TestClient(create_app(settings=create_test_settings(tmp_path)), base_url="https://testserver")
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )

    # When: a cross-site origin attempts logout
    response = client.post(
        "/auth/logout",
        headers={"Origin": "https://attacker.example", "X-CSRF-Token": client.cookies["wbgt_csrf"]},
    )

    # Then: the session remains active
    assert response.status_code == 403
    assert client.get("/auth/me").status_code == 200


def test_logout_when_csrf_token_matches_revokes_session(tmp_path: Path) -> None:
    # Given: a logged-in supervisor and its opaque session token
    app = create_app(settings=create_test_settings(tmp_path))
    client = TestClient(app, base_url="https://testserver")
    client.post(
        "/auth/login",
        json={"username": "supervisor", "password": "correct horse battery staple"},
    )
    session_token = client.cookies["wbgt_session"]

    # When: logout carries the matching CSRF token
    response = client.post("/auth/logout", headers={"X-CSRF-Token": client.cookies["wbgt_csrf"]})
    replay_client = TestClient(app, base_url="https://testserver")
    replay_client.cookies.set("wbgt_session", session_token)

    # Then: the session cannot be replayed
    assert response.status_code == 204
    assert replay_client.get("/auth/me").status_code == 401


def test_login_when_failures_exceed_limit_returns_too_many_requests(tmp_path: Path) -> None:
    # Given: a local API and repeated incorrect credentials from one client
    client = TestClient(create_app(settings=create_test_settings(tmp_path)))
    credentials = {"username": "supervisor", "password": "incorrect"}

    # When: the allowed failures are exhausted
    responses = [client.post("/auth/login", json=credentials) for _ in range(6)]

    # Then: the next attempt is throttled
    assert [response.status_code for response in responses] == [401, 401, 401, 401, 401, 429]


def test_session_store_when_previous_schema_exists_migrates_local_database(tmp_path: Path) -> None:
    # Given: a sessions table written before idle expiry was introduced
    connection = sqlite3.connect(tmp_path / "auth.sqlite3")
    connection.execute(
        """
        CREATE TABLE sessions (
            token_hash TEXT PRIMARY KEY,
            csrf_hash TEXT NOT NULL,
            username TEXT NOT NULL,
            expires_at INTEGER NOT NULL
        )
        """
    )
    connection.close()

    # When: the current session store opens the existing local database
    store = SessionStore(tmp_path)
    issued = store.issue("supervisor")

    # Then: a new session can be created and read through the migrated schema
    assert store.get(issued.session_token) is not None
