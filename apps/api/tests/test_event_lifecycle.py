from datetime import UTC, datetime

import pytest

from wbgt_pilot.events import Event, EventState, EventType, InvalidEventTransition


def test_event_when_progressed_through_lifecycle_preserves_opaque_id() -> None:
    # Given: a candidate fall observation from the configured camera
    event = Event.new(
        event_type=EventType.FALL,
        source_id="camera-01",
        observed_at=datetime(2026, 8, 1, tzinfo=UTC),
    )

    # When: it advances through each permitted lifecycle state
    active = event.transition(EventState.MODEL_CONFIRMED).transition(EventState.ACTIVE)

    # Then: state advances without replacing its stable opaque identity
    assert active.event_id == event.event_id
    assert active.state is EventState.ACTIVE
    assert active.event_id.startswith("evt_")


def test_event_when_transition_skips_required_state_rejects_change() -> None:
    # Given: a newly observed candidate event
    event = Event.new(
        event_type=EventType.HEAT,
        source_id="weather-rule-v1",
        observed_at=datetime(2026, 8, 1, tzinfo=UTC),
    )

    # When: it attempts to become active before model confirmation
    with pytest.raises(InvalidEventTransition):
        event.transition(EventState.ACTIVE)

    # Then: the candidate event remains unchanged
    assert event.state is EventState.CANDIDATE
