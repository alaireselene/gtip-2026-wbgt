from datetime import UTC, datetime, timedelta

from wbgt_pilot.fall_confirmation import FallConfirmation


def test_confirmation_when_evidence_threshold_is_met_emits_once() -> None:
    # Given: confirmation requires three successive fall detections
    confirmation = FallConfirmation(evidence_frames=3, cooldown=timedelta(seconds=30))
    start = datetime(2026, 8, 4, tzinfo=UTC)

    # When: three frames contain the configured fall class
    outcomes = [
        confirmation.observe(True, start),
        confirmation.observe(True, start + timedelta(seconds=1)),
        confirmation.observe(True, start + timedelta(seconds=2)),
    ]

    # Then: only the threshold frame confirms an event
    assert outcomes == [False, False, True]


def test_confirmation_when_detection_breaks_resets_evidence() -> None:
    # Given: two positive frames followed by a frame without a fall detection
    confirmation = FallConfirmation(evidence_frames=3, cooldown=timedelta(seconds=30))
    start = datetime(2026, 8, 4, tzinfo=UTC)
    confirmation.observe(True, start)
    confirmation.observe(True, start + timedelta(seconds=1))
    confirmation.observe(False, start + timedelta(seconds=2))

    # When: another two positive frames arrive
    outcomes = [
        confirmation.observe(True, start + timedelta(seconds=3)),
        confirmation.observe(True, start + timedelta(seconds=4)),
    ]

    # Then: evidence was reset and no event is confirmed
    assert outcomes == [False, False]
