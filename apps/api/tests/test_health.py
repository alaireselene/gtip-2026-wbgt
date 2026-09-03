from fastapi.testclient import TestClient

from wbgt_pilot.app import create_app


def test_health_when_api_starts_returns_ok() -> None:
    # Given: a newly created local API
    # When: its operational health endpoint is requested
    with TestClient(create_app()) as client:
        response = client.get("/health")

    # Then: startup health is observable without authentication
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
