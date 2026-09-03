import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from wbgt_pilot.event_store import EventStore
from wbgt_pilot.events import Event, EventState, EventType


def test_event_store_when_event_created_persists_event_and_outbox_item(tmp_path: Path) -> None:
    # Given: a candidate event and an empty local SQLite store
    event = Event.new(
        event_type=EventType.FALL,
        source_id="camera-01",
        observed_at=datetime(2026, 8, 1, tzinfo=UTC),
    )
    store = EventStore(tmp_path)

    # When: the event is stored under its observation idempotency key
    stored = store.create(event, idempotency_key="camera-01:fall:2026-08-01T00:00:00Z")
    store.close()
    recovered = EventStore(tmp_path)

    # Then: restart recovery exposes the immutable event and its durable delivery work
    assert recovered.get(event.event_id) == stored
    assert recovered.pending_outbox_event_ids() == [event.event_id]
    recovered.close()


def test_event_store_when_idempotency_key_repeats_returns_original_event(tmp_path: Path) -> None:
    # Given: an already persisted candidate event for an observation window
    original = Event.new(
        event_type=EventType.HEAT,
        source_id="weather-rule-v1",
        observed_at=datetime(2026, 8, 1, tzinfo=UTC),
    )
    duplicate = Event.new(
        event_type=EventType.HEAT,
        source_id="weather-rule-v1",
        observed_at=datetime(2026, 8, 1, tzinfo=UTC),
    )
    store = EventStore(tmp_path)
    store.create(original, idempotency_key="site-01:heat:v1:2026-08-01T00:00:00Z")

    # When: the same observation window is persisted again
    stored = store.create(duplicate, idempotency_key="site-01:heat:v1:2026-08-01T00:00:00Z")

    # Then: only the original event remains the active persisted record
    assert stored == original
    assert store.get_by_idempotency_key("site-01:heat:v1:2026-08-01T00:00:00Z") == original
    assert store.pending_outbox_event_ids() == [original.event_id]
    store.close()


def test_event_store_when_events_exist_lists_newest_first(tmp_path: Path) -> None:
    # Given: two persisted events with different observation times
    earlier = Event.new(EventType.FALL, "camera-01", datetime(2026, 8, 1, 10, tzinfo=UTC))
    later = Event.new(EventType.HEAT, "weather-rule-v1", datetime(2026, 8, 1, 11, tzinfo=UTC))
    store = EventStore(tmp_path)
    store.create(earlier, idempotency_key="fall:10")
    store.create(later, idempotency_key="heat:11")

    # When: the dashboard reads recent alert history
    events = store.list_recent()

    # Then: newest events appear first
    assert events == [later, earlier]
    store.close()


def test_event_store_on_restart_reconciles_orphan_and_missing_snapshots(tmp_path: Path) -> None:
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    orphan = snapshots / "orphan.jpg"
    orphan.write_bytes(b"orphan")
    event = Event.new(EventType.FALL, "camera-01", datetime(2026, 8, 1, tzinfo=UTC))
    event = event.transition(EventState.MODEL_CONFIRMED).transition(EventState.ACTIVE)
    event = event.with_inference_evidence(
        snapshot_path="snapshots/missing.jpg",
        model_version="fall.pt",
        model_checksum="a" * 64,
        confirmation_latency_seconds=1.0,
        track_ref="track-1",
    )
    store = EventStore(tmp_path)
    store.create(event, idempotency_key="fall-with-missing-snapshot")
    store.close()

    recovered = EventStore(tmp_path)

    assert not orphan.exists()
    assert recovered.get(event.event_id).snapshot_path is None
    recovered.close()


def test_event_store_on_restart_commits_referenced_staged_snapshot(tmp_path: Path) -> None:
    event = Event.new(EventType.FALL, "camera-01", datetime(2026, 8, 1, tzinfo=UTC))
    event = event.transition(EventState.MODEL_CONFIRMED).transition(EventState.ACTIVE)
    event = event.with_inference_evidence(
        snapshot_path=f"snapshots/{event.event_id}.jpg",
        model_version="fall.pt",
        model_checksum="a" * 64,
        confirmation_latency_seconds=1.0,
        track_ref="track-1",
    )
    store = EventStore(tmp_path)
    store.create(event, idempotency_key="fall-with-staged-snapshot")
    store.close()
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    staged = snapshots / f".{event.event_id}.tmp"
    staged.write_bytes(b"staged-jpeg")

    recovered = EventStore(tmp_path)

    assert not staged.exists()
    assert (snapshots / f"{event.event_id}.jpg").read_bytes() == b"staged-jpeg"
    assert recovered.get(event.event_id).snapshot_path is not None
    recovered.close()


def test_event_store_finds_latest_fall_for_same_track(tmp_path: Path) -> None:
    event = Event.new(EventType.FALL, "camera-01", datetime(2026, 8, 1, tzinfo=UTC))
    event = event.transition(EventState.MODEL_CONFIRMED).transition(EventState.ACTIVE)
    event = event.with_inference_evidence(
        snapshot_path="snapshots/event.jpg",
        model_version="fall.pt",
        model_checksum="a" * 64,
        confirmation_latency_seconds=1.0,
        track_ref="track-9",
    )
    store = EventStore(tmp_path)
    store.create(event, idempotency_key="fall-track-9")

    assert store.latest_fall_for_track("camera-01", "track-9") == event
    assert store.latest_fall_for_track("camera-01", "track-10") is None
    store.close()


def test_event_changes_recover_missed_state_in_sequence(tmp_path: Path) -> None:
    store = EventStore(tmp_path)
    event = (
        Event.new(EventType.FALL, "camera-01", datetime(2026, 8, 1, tzinfo=UTC))
        .transition(EventState.MODEL_CONFIRMED)
        .transition(EventState.ACTIVE)
    )
    store.create(event, idempotency_key="stream-event")
    store.acknowledge(event.event_id, "supervisor")

    changes = store.changes_after(0)

    assert [(change.sequence, change.change_type) for change in changes] == [
        (1, "created"),
        (2, "acknowledged"),
    ]
    assert store.changes_after(1) == [changes[1]]
    store.close()


def test_concurrent_acknowledgement_returns_the_persisted_winner(tmp_path: Path) -> None:
    event = (
        Event.new(EventType.FALL, "camera-01", datetime.now(UTC))
        .transition(EventState.MODEL_CONFIRMED)
        .transition(EventState.ACTIVE)
    )
    first = EventStore(tmp_path)
    second = EventStore(tmp_path)
    first.create(event, idempotency_key="concurrent-ack")
    barrier = threading.Barrier(2)
    results: list[Event] = []

    def acknowledge(store: EventStore, actor: str) -> None:
        barrier.wait()
        results.append(store.acknowledge(event.event_id, actor))

    threads = [
        threading.Thread(target=acknowledge, args=(first, "supervisor-a")),
        threading.Thread(target=acknowledge, args=(second, "supervisor-b")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    persisted = first.get(event.event_id)
    assert persisted is not None
    assert persisted.state is EventState.ACKNOWLEDGED
    assert [result.acknowledged_by for result in results] == [
        persisted.acknowledged_by,
        persisted.acknowledged_by,
    ]
    assert len(first.changes_after(0)) == 2
    first.close()
    second.close()


def test_retention_deletes_expired_event_outbox_audit_and_snapshot(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    expired = (
        Event.new(EventType.FALL, "camera-01", now - timedelta(days=8))
        .transition(EventState.MODEL_CONFIRMED)
        .transition(EventState.ACTIVE)
        .with_inference_evidence(
            snapshot_path="snapshots/expired.jpg",
            model_version="fall.pt",
            model_checksum="a" * 64,
            confirmation_latency_seconds=1.0,
            track_ref="region-expired",
        )
    )
    current = Event.new(EventType.HEAT, "weather-rule-v1", now - timedelta(days=1))
    store = EventStore(tmp_path)
    store.create(expired, idempotency_key="expired")
    store.create(current, idempotency_key="current")
    snapshot_dir = tmp_path / "snapshots"
    snapshot_dir.mkdir()
    snapshot = snapshot_dir / "expired.jpg"
    snapshot.write_bytes(b"expired")

    deleted = store.purge_before(now - timedelta(days=7), tmp_path)

    assert deleted == 1
    assert store.get(expired.event_id) is None
    assert store.delivery_status(expired.event_id) is None
    assert all(change.event_id != expired.event_id for change in store.changes_after(0))
    assert store.get(current.event_id) == current
    assert not snapshot.exists()
    store.close()
