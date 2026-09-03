from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from wbgt_pilot.event_store import EventStore
from wbgt_pilot.events import Event, EventType
from wbgt_pilot.notifications import NotificationDispatcher, NtfyNotifier

NOW = datetime(2026, 8, 5, 12, tzinfo=UTC)


def stored_event(store: EventStore) -> Event:
    event = Event.new(EventType.FALL, "camera-01", NOW)
    store.create(event, idempotency_key="fall-notification")
    return event


def test_ntfy_request_contains_only_generic_text_and_authentication() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content.decode()
        captured["headers"] = dict(request.headers)
        return httpx.Response(200)

    notifier = NtfyNotifier(
        "https://notify.example/private-topic",
        token="secret-token",
        transport=httpx.MockTransport(handler),
    )

    result = notifier.send(NOW)

    assert result.delivered is True
    assert captured["body"] == "Open the local supervisor dashboard: an alert requires review."
    headers = captured["headers"]
    assert isinstance(headers, dict)
    assert headers["authorization"] == "Bearer secret-token"
    assert "camera" not in str(captured).lower()
    assert "worker" not in str(captured).lower()
    assert "fall" not in str(captured).lower()


def test_dispatcher_when_provider_is_offline_keeps_local_event_and_schedules_retry(
    tmp_path: Path,
) -> None:
    def offline(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    store = EventStore(tmp_path)
    event = stored_event(store)
    notifier = NtfyNotifier(
        "https://notify.example/private-topic",
        transport=httpx.MockTransport(offline),
    )
    dispatcher = NotificationDispatcher(store, notifier)

    assert dispatcher.run_once(NOW) is True

    assert store.get(event.event_id) == event
    delivery = store.delivery_status(event.event_id)
    assert delivery is not None
    assert delivery.state == "retrying"
    assert delivery.attempt_count == 1
    assert delivery.next_attempt_at == NOW + timedelta(seconds=5)
    store.close()


def test_dispatcher_honors_retry_after_then_recovers_without_duplicate_success(
    tmp_path: Path,
) -> None:
    responses = iter([httpx.Response(429, headers={"Retry-After": "30"}), httpx.Response(204)])
    store = EventStore(tmp_path)
    event = stored_event(store)
    dispatcher = NotificationDispatcher(
        store,
        NtfyNotifier(
            "https://notify.example/private-topic",
            transport=httpx.MockTransport(lambda _: next(responses)),
        ),
    )

    assert dispatcher.run_once(NOW) is True
    assert dispatcher.run_once(NOW + timedelta(seconds=29)) is False
    assert dispatcher.run_once(NOW + timedelta(seconds=30)) is True
    assert dispatcher.run_once(NOW + timedelta(seconds=31)) is False

    delivery = store.delivery_status(event.event_id)
    assert delivery is not None
    assert delivery.state == "delivered"
    assert delivery.attempt_count == 2
    store.close()


def test_expired_lease_is_reclaimed_after_dispatcher_restart(tmp_path: Path) -> None:
    store = EventStore(tmp_path)
    event = stored_event(store)
    abandoned = store.claim_next_delivery(NOW, timedelta(seconds=30))
    assert abandoned is not None
    store.close()

    recovered = EventStore(tmp_path)
    dispatcher = NotificationDispatcher(
        recovered,
        NtfyNotifier(
            "https://notify.example/private-topic",
            transport=httpx.MockTransport(lambda _: httpx.Response(204)),
        ),
    )

    assert dispatcher.run_once(NOW + timedelta(seconds=29)) is False
    assert dispatcher.run_once(NOW + timedelta(seconds=30)) is True
    delivery = recovered.delivery_status(event.event_id)
    assert delivery is not None
    assert delivery.state == "delivered"
    assert delivery.attempt_count == 2
    recovered.close()


def test_active_lease_prevents_a_second_dispatcher_from_claiming_same_event(
    tmp_path: Path,
) -> None:
    first_store = EventStore(tmp_path)
    stored_event(first_store)
    second_store = EventStore(tmp_path)

    first = first_store.claim_next_delivery(NOW, timedelta(seconds=30))
    second = second_store.claim_next_delivery(NOW, timedelta(seconds=30))

    assert first is not None
    assert second is None
    first_store.close()
    second_store.close()


def test_permanent_failure_requires_manual_retry(tmp_path: Path) -> None:
    store = EventStore(tmp_path)
    event = stored_event(store)
    dispatcher = NotificationDispatcher(
        store,
        NtfyNotifier(
            "https://notify.example/private-topic",
            transport=httpx.MockTransport(lambda _: httpx.Response(403)),
        ),
    )

    dispatcher.run_once(NOW)
    failed = store.delivery_status(event.event_id)
    assert failed is not None
    assert failed.state == "action_required"
    assert dispatcher.run_once(NOW + timedelta(days=1)) is False

    retried = store.retry_delivery(event.event_id, NOW + timedelta(days=1))
    assert retried.state == "retrying"
    store.close()
