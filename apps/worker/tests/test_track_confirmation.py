from datetime import UTC, datetime, timedelta

from wbgt_worker.confirmation import TrackFallConfirmation
from wbgt_worker.model import Detection


def detection(track_id: int | None, class_id: int = 1) -> Detection:
    return Detection(track_id=track_id, class_id=class_id, confidence=0.9, box=(0, 0, 10, 10))


def confirmation() -> TrackFallConfirmation:
    return TrackFallConfirmation(
        fall_class_id=1,
        evidence_count=3,
        evidence_duration=timedelta(seconds=1),
        occlusion_tolerance=timedelta(milliseconds=500),
        track_expiry=timedelta(seconds=3),
        cooldown=timedelta(seconds=10),
    )


def test_track_requires_count_and_elapsed_duration_before_confirmation() -> None:
    tracker = confirmation()
    start = datetime(2026, 8, 5, tzinfo=UTC)

    outcomes = [
        tracker.observe([detection(7)], start, source_fresh=True),
        tracker.observe([detection(7)], start + timedelta(milliseconds=400), source_fresh=True),
        tracker.observe([detection(7)], start + timedelta(seconds=1), source_fresh=True),
    ]

    assert outcomes[0] == []
    assert outcomes[1] == []
    assert outcomes[2][0].track_id == 7
    assert outcomes[2][0].latency_seconds == 1.0


def test_untracked_or_stale_source_never_confirms() -> None:
    tracker = confirmation()
    start = datetime(2026, 8, 5, tzinfo=UTC)

    tracker.observe([detection(None)], start, source_fresh=True)
    tracker.observe([detection(3)], start + timedelta(milliseconds=500), source_fresh=True)
    result = tracker.observe([detection(3)], start + timedelta(seconds=1), source_fresh=False)

    assert result == []


def test_occlusion_beyond_tolerance_resets_track_evidence() -> None:
    tracker = confirmation()
    start = datetime(2026, 8, 5, tzinfo=UTC)
    tracker.observe([detection(2)], start, source_fresh=True)
    tracker.observe([], start + timedelta(seconds=1), source_fresh=True)

    outcomes = [
        tracker.observe([detection(2)], start + timedelta(seconds=2), source_fresh=True),
        tracker.observe([detection(2)], start + timedelta(seconds=3), source_fresh=True),
    ]

    assert outcomes == [[], []]


def test_multiple_people_keep_independent_evidence() -> None:
    tracker = confirmation()
    start = datetime(2026, 8, 5, tzinfo=UTC)
    tracker.observe([detection(1), detection(2)], start, source_fresh=True)
    tracker.observe(
        [detection(1), detection(2)],
        start + timedelta(milliseconds=500),
        source_fresh=True,
    )
    result = tracker.observe(
        [detection(1), detection(2)],
        start + timedelta(seconds=1),
        source_fresh=True,
    )

    assert [confirmed.track_id for confirmed in result] == [1, 2]


def test_cooldown_applies_to_same_track_without_suppressing_other_track() -> None:
    tracker = confirmation()
    start = datetime(2026, 8, 5, tzinfo=UTC)
    for offset in (0, 0.5):
        tracker.observe(
            [detection(1)], start + timedelta(seconds=offset), source_fresh=True
        )
    first = tracker.observe(
        [detection(1)], start + timedelta(seconds=1), source_fresh=True
    )
    for offset in (2, 2.5, 3):
        same_track = tracker.observe(
            [detection(1)], start + timedelta(seconds=offset), source_fresh=True
        )
    for offset in (3, 3.5):
        tracker.observe(
            [detection(2)], start + timedelta(seconds=offset), source_fresh=True
        )
    other_track = tracker.observe(
        [detection(2)], start + timedelta(seconds=4), source_fresh=True
    )

    assert [event.track_id for event in first] == [1]
    assert same_track == []
    assert [event.track_id for event in other_track] == [2]


def test_expired_track_reentry_starts_new_evidence_window() -> None:
    tracker = confirmation()
    start = datetime(2026, 8, 5, tzinfo=UTC)
    tracker.observe([detection(1)], start, source_fresh=True)
    tracker.observe([], start + timedelta(seconds=4), source_fresh=True)

    outcomes = [
        tracker.observe([detection(1)], start + timedelta(seconds=5), source_fresh=True),
        tracker.observe([detection(1)], start + timedelta(seconds=5.5), source_fresh=True),
        tracker.observe([detection(1)], start + timedelta(seconds=6), source_fresh=True),
    ]

    assert outcomes[0] == []
    assert outcomes[1] == []
    assert [event.track_id for event in outcomes[2]] == [1]
