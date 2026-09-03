import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from wbgt_pilot.events import Event, EventState, EventType


class EventNotFoundError(LookupError):
    pass


class EventAcknowledgementConflictError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class OutboxDelivery:
    event_id: str
    lease_token: str
    attempt_count: int


@dataclass(frozen=True, slots=True)
class DeliveryStatus:
    state: str
    attempt_count: int
    last_attempt_at: datetime | None
    delivered_at: datetime | None
    next_attempt_at: datetime | None
    last_error: str | None
    last_status_code: int | None


@dataclass(frozen=True, slots=True)
class EventChange:
    sequence: int
    event_id: str
    change_type: str
    changed_at: datetime


class EventStore:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(data_dir / "events.sqlite3", check_same_thread=False)
        self._lock = threading.Lock()
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA busy_timeout=5000")
        with self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    state TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    acknowledged_by TEXT,
                    acknowledged_at TEXT,
                    snapshot_path TEXT,
                    model_version TEXT,
                    model_checksum TEXT,
                    confirmation_latency_seconds REAL,
                    track_ref TEXT
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    event_id TEXT PRIMARY KEY REFERENCES events(event_id),
                    delivered_at TEXT,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    last_attempt_at TEXT,
                    next_attempt_at TEXT,
                    lease_until TEXT,
                    lease_token TEXT,
                    terminal INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    last_status_code INTEGER
                );
                CREATE TABLE IF NOT EXISTS event_changes (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL REFERENCES events(event_id),
                    change_type TEXT NOT NULL,
                    changed_at TEXT NOT NULL
                );
                """
            )
        self._add_column_if_missing("events", "acknowledged_by", "TEXT")
        self._add_column_if_missing("events", "acknowledged_at", "TEXT")
        self._add_column_if_missing("events", "snapshot_path", "TEXT")
        self._add_column_if_missing("events", "model_version", "TEXT")
        self._add_column_if_missing("events", "model_checksum", "TEXT")
        self._add_column_if_missing("events", "confirmation_latency_seconds", "REAL")
        self._add_column_if_missing("events", "track_ref", "TEXT")
        self._add_column_if_missing("outbox", "attempt_count", "INTEGER NOT NULL DEFAULT 0")
        self._add_column_if_missing("outbox", "last_attempt_at", "TEXT")
        self._add_column_if_missing("outbox", "next_attempt_at", "TEXT")
        self._add_column_if_missing("outbox", "lease_until", "TEXT")
        self._add_column_if_missing("outbox", "lease_token", "TEXT")
        self._add_column_if_missing("outbox", "terminal", "INTEGER NOT NULL DEFAULT 0")
        self._add_column_if_missing("outbox", "last_error", "TEXT")
        self._add_column_if_missing("outbox", "last_status_code", "INTEGER")
        self._reconcile_snapshots(data_dir)

    def create(self, event: Event, idempotency_key: str) -> Event:
        with self._lock, self._connection:
            existing = self._connection.execute(
                """
                SELECT event_id, event_type, source_id, observed_at, state,
                       acknowledged_by, acknowledged_at, snapshot_path, model_version,
                       model_checksum, confirmation_latency_seconds, track_ref
                FROM events WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return self._event_from_row(existing)

            self._connection.execute(
                """
                INSERT INTO events (
                    event_id, event_type, source_id, observed_at, state, idempotency_key,
                    snapshot_path, model_version, model_checksum,
                    confirmation_latency_seconds, track_ref
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.event_type,
                    event.source_id,
                    event.observed_at.isoformat(),
                    event.state,
                    idempotency_key,
                    event.snapshot_path,
                    event.model_version,
                    event.model_checksum,
                    event.confirmation_latency_seconds,
                    event.track_ref,
                ),
            )
            self._connection.execute("INSERT INTO outbox (event_id) VALUES (?)", (event.event_id,))
            self._record_change(event.event_id, "created", event.observed_at)
        return event

    def get(self, event_id: str) -> Event | None:
        with self._lock:
            return self._get(event_id)

    def get_by_idempotency_key(self, idempotency_key: str) -> Event | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT event_id, event_type, source_id, observed_at, state,
                       acknowledged_by, acknowledged_at, snapshot_path, model_version,
                       model_checksum, confirmation_latency_seconds, track_ref
                FROM events WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()
        return self._event_from_row(row) if row is not None else None

    def latest_fall_for_track(self, source_id: str, track_ref: str) -> Event | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT event_id, event_type, source_id, observed_at, state,
                       acknowledged_by, acknowledged_at, snapshot_path, model_version,
                       model_checksum, confirmation_latency_seconds, track_ref
                FROM events
                WHERE event_type = ? AND source_id = ? AND track_ref = ?
                ORDER BY observed_at DESC LIMIT 1
                """,
                (EventType.FALL, source_id, track_ref),
            ).fetchone()
        return self._event_from_row(row) if row is not None else None

    def pending_outbox_event_ids(self) -> list[str]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT event_id FROM outbox WHERE delivered_at IS NULL ORDER BY rowid"
            ).fetchall()
        return [row[0] for row in rows]

    def claim_next_delivery(
        self,
        now: datetime,
        lease_duration: timedelta,
    ) -> OutboxDelivery | None:
        lease_token = uuid4().hex
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    """
                    SELECT event_id, attempt_count FROM outbox
                    WHERE delivered_at IS NULL AND terminal = 0
                      AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
                      AND (lease_until IS NULL OR lease_until <= ?)
                    ORDER BY rowid LIMIT 1
                    """,
                    (now.isoformat(), now.isoformat()),
                ).fetchone()
                if row is None:
                    self._connection.commit()
                    return None
                attempt_count = int(row[1]) + 1
                self._connection.execute(
                    """
                    UPDATE outbox
                    SET attempt_count = ?, last_attempt_at = ?, lease_until = ?, lease_token = ?
                    WHERE event_id = ?
                    """,
                    (
                        attempt_count,
                        now.isoformat(),
                        (now + lease_duration).isoformat(),
                        lease_token,
                        row[0],
                    ),
                )
                self._connection.commit()
            except BaseException:
                self._connection.rollback()
                raise
        return OutboxDelivery(row[0], lease_token, attempt_count)

    def mark_delivery_succeeded(
        self, delivery: OutboxDelivery, delivered_at: datetime
    ) -> bool:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                UPDATE outbox
                SET delivered_at = ?, lease_until = NULL, lease_token = NULL,
                    next_attempt_at = NULL, last_error = NULL, last_status_code = NULL
                WHERE event_id = ? AND lease_token = ? AND delivered_at IS NULL
                """,
                (delivered_at.isoformat(), delivery.event_id, delivery.lease_token),
            )
        return cursor.rowcount == 1

    def mark_delivery_failed(
        self,
        delivery: OutboxDelivery,
        *,
        retry_at: datetime | None,
        terminal: bool,
        error: str,
        status_code: int | None,
    ) -> bool:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                UPDATE outbox
                SET next_attempt_at = ?, terminal = ?, last_error = ?, last_status_code = ?,
                    lease_until = NULL, lease_token = NULL
                WHERE event_id = ? AND lease_token = ? AND delivered_at IS NULL
                """,
                (
                    retry_at.isoformat() if retry_at is not None else None,
                    int(terminal),
                    error[:500],
                    status_code,
                    delivery.event_id,
                    delivery.lease_token,
                ),
            )
        return cursor.rowcount == 1

    def retry_delivery(self, event_id: str, now: datetime) -> DeliveryStatus:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                UPDATE outbox
                SET terminal = 0, next_attempt_at = ?, lease_until = NULL,
                    lease_token = NULL, last_error = NULL
                WHERE event_id = ? AND delivered_at IS NULL
                """,
                (now.isoformat(), event_id),
            )
            if cursor.rowcount == 0:
                exists = self._connection.execute(
                    "SELECT 1 FROM outbox WHERE event_id = ?", (event_id,)
                ).fetchone()
                if exists is None:
                    raise EventNotFoundError(event_id)
            status = self._delivery_status(event_id)
        assert status is not None
        return status

    def delivery_status(self, event_id: str) -> DeliveryStatus | None:
        with self._lock:
            return self._delivery_status(event_id)

    def delivery_health(self) -> DeliveryStatus:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT
                    CASE
                        WHEN SUM(
                            CASE WHEN terminal = 1 AND delivered_at IS NULL THEN 1 ELSE 0 END
                        ) > 0
                            THEN 'action_required'
                        WHEN SUM(
                            CASE WHEN delivered_at IS NULL AND attempt_count > 0 THEN 1 ELSE 0 END
                        ) > 0
                            THEN 'retrying'
                        WHEN SUM(CASE WHEN delivered_at IS NULL THEN 1 ELSE 0 END) > 0
                            THEN 'pending'
                        WHEN SUM(CASE WHEN delivered_at IS NOT NULL THEN 1 ELSE 0 END) > 0
                            THEN 'healthy'
                        ELSE 'idle'
                    END,
                    COALESCE(SUM(attempt_count), 0),
                    MAX(last_attempt_at), MAX(delivered_at), MIN(next_attempt_at),
                    MAX(CASE WHEN terminal = 1 THEN last_error END),
                    MAX(CASE WHEN terminal = 1 THEN last_status_code END)
                FROM outbox
                """
            ).fetchone()
        return self._status_from_row(row)

    def changes_after(self, sequence: int, limit: int = 100) -> list[EventChange]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT sequence, event_id, change_type, changed_at
                FROM event_changes WHERE sequence > ? ORDER BY sequence LIMIT ?
                """,
                (sequence, limit),
            ).fetchall()
        return [EventChange(row[0], row[1], row[2], datetime.fromisoformat(row[3])) for row in rows]

    def list_recent(self) -> list[Event]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT event_id, event_type, source_id, observed_at, state,
                       acknowledged_by, acknowledged_at, snapshot_path, model_version,
                       model_checksum, confirmation_latency_seconds, track_ref
                FROM events ORDER BY observed_at DESC
                """
            ).fetchall()
        return [self._event_from_row(row) for row in rows]

    def acknowledge(self, event_id: str, actor: str) -> Event:
        with self._lock, self._connection:
            event = self._get(event_id)
            if event is None:
                raise EventNotFoundError(event_id)
            if event.state is EventState.ACKNOWLEDGED:
                return event
            if event.state is not EventState.ACTIVE:
                raise EventAcknowledgementConflictError(event.state)
            acknowledged = event.acknowledge(actor, datetime.now(UTC))
            cursor = self._connection.execute(
                """
                UPDATE events
                SET state = ?, acknowledged_by = ?, acknowledged_at = ?
                WHERE event_id = ? AND state = ?
                """,
                (
                    acknowledged.state,
                    acknowledged.acknowledged_by,
                    acknowledged.acknowledged_at.isoformat(),
                    event_id,
                    EventState.ACTIVE,
                ),
            )
            if cursor.rowcount != 1:
                winner = self._get(event_id)
                if winner is not None and winner.state is EventState.ACKNOWLEDGED:
                    return winner
                raise EventAcknowledgementConflictError(event.state)
            self._record_change(event_id, "acknowledged", acknowledged.acknowledged_at)
        return acknowledged

    def purge_before(self, cutoff: datetime, data_dir: Path) -> int:
        """Delete expired event audit data and its local snapshots as one retention unit."""
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                rows = self._connection.execute(
                    "SELECT event_id, snapshot_path FROM events WHERE observed_at < ?",
                    (cutoff.isoformat(),),
                ).fetchall()
                event_ids = [row[0] for row in rows]
                if event_ids:
                    placeholders = ",".join("?" for _ in event_ids)
                    self._connection.execute(
                        f"DELETE FROM event_changes WHERE event_id IN ({placeholders})",
                        event_ids,
                    )
                    self._connection.execute(
                        f"DELETE FROM outbox WHERE event_id IN ({placeholders})",
                        event_ids,
                    )
                    self._connection.execute(
                        f"DELETE FROM events WHERE event_id IN ({placeholders})",
                        event_ids,
                    )
                self._connection.commit()
            except BaseException:
                self._connection.rollback()
                raise

        data_root = data_dir.resolve()
        snapshot_root = (data_root / "snapshots").resolve()
        for _, snapshot_path in rows:
            if snapshot_path is None:
                continue
            resolved = (data_root / snapshot_path).resolve()
            if resolved.parent == snapshot_root and resolved.suffix.lower() == ".jpg":
                resolved.unlink(missing_ok=True)
        return len(event_ids)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def _get(self, event_id: str) -> Event | None:
        row = self._connection.execute(
            """
            SELECT event_id, event_type, source_id, observed_at, state,
                   acknowledged_by, acknowledged_at, snapshot_path, model_version,
                   model_checksum, confirmation_latency_seconds, track_ref
            FROM events WHERE event_id = ?
            """,
            (event_id,),
        ).fetchone()
        if row is None:
            return None
        return self._event_from_row(row)

    def _delivery_status(self, event_id: str) -> DeliveryStatus | None:
        row = self._connection.execute(
            """
            SELECT
                CASE
                    WHEN delivered_at IS NOT NULL THEN 'delivered'
                    WHEN terminal = 1 THEN 'action_required'
                    WHEN attempt_count > 0 THEN 'retrying'
                    ELSE 'pending'
                END,
                attempt_count, last_attempt_at, delivered_at, next_attempt_at,
                last_error, last_status_code
            FROM outbox WHERE event_id = ?
            """,
            (event_id,),
        ).fetchone()
        return self._status_from_row(row) if row is not None else None

    @staticmethod
    def _status_from_row(row: tuple) -> DeliveryStatus:
        return DeliveryStatus(
            state=row[0],
            attempt_count=int(row[1]),
            last_attempt_at=datetime.fromisoformat(row[2]) if row[2] else None,
            delivered_at=datetime.fromisoformat(row[3]) if row[3] else None,
            next_attempt_at=datetime.fromisoformat(row[4]) if row[4] else None,
            last_error=row[5],
            last_status_code=row[6],
        )

    def _record_change(self, event_id: str, change_type: str, changed_at: datetime) -> None:
        self._connection.execute(
            "INSERT INTO event_changes (event_id, change_type, changed_at) VALUES (?, ?, ?)",
            (event_id, change_type, changed_at.isoformat()),
        )

    @staticmethod
    def _event_from_row(
        row: tuple[
            str,
            str,
            str,
            str,
            str,
            str | None,
            str | None,
            str | None,
            str | None,
            str | None,
            float | None,
            str | None,
        ],
    ) -> Event:
        return Event(
            event_id=row[0],
            event_type=EventType(row[1]),
            source_id=row[2],
            observed_at=datetime.fromisoformat(row[3]),
            state=EventState(row[4]),
            acknowledged_by=row[5],
            acknowledged_at=datetime.fromisoformat(row[6]) if row[6] is not None else None,
            snapshot_path=row[7],
            model_version=row[8],
            model_checksum=row[9],
            confirmation_latency_seconds=row[10],
            track_ref=row[11],
        )

    def _add_column_if_missing(self, table: str, column: str, definition: str) -> None:
        columns = {
            row[1] for row in self._connection.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in columns:
            with self._connection:
                self._connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _reconcile_snapshots(self, data_dir: Path) -> None:
        snapshot_dir = data_dir / "snapshots"
        if not snapshot_dir.exists():
            return
        data_root = data_dir.resolve()
        snapshot_root = snapshot_dir.resolve()
        rows = self._connection.execute(
            "SELECT snapshot_path, event_id FROM events WHERE snapshot_path IS NOT NULL"
        ).fetchall()
        referenced: dict[str, str] = {}
        invalid_event_ids: list[str] = []
        for snapshot_path, event_id in rows:
            resolved = (data_root / snapshot_path).resolve()
            if resolved.parent != snapshot_root or resolved.suffix.lower() != ".jpg":
                invalid_event_ids.append(event_id)
                continue
            referenced[resolved.name] = event_id
        for snapshot_name in referenced:
            target = snapshot_dir / snapshot_name
            staged = snapshot_dir / f".{Path(snapshot_name).stem}.tmp"
            if not target.exists() and staged.is_file():
                staged.replace(target)
        for snapshot in snapshot_dir.glob("*.jpg"):
            if snapshot.name not in referenced:
                snapshot.unlink()
        for staged in snapshot_dir.glob(".*.tmp"):
            target_name = f"{staged.stem.removeprefix('.')}.jpg"
            age_seconds = datetime.now(UTC).timestamp() - staged.stat().st_mtime
            if target_name not in referenced and age_seconds >= 300:
                staged.unlink()
        missing_event_ids = invalid_event_ids + [
            event_id
            for snapshot_name, event_id in referenced.items()
            if not (snapshot_dir / snapshot_name).is_file()
        ]
        if missing_event_ids:
            with self._connection:
                self._connection.executemany(
                    "UPDATE events SET snapshot_path = NULL WHERE event_id = ?",
                    [(event_id,) for event_id in missing_event_ids],
                )
