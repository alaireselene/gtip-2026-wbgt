from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx

from wbgt_pilot.event_store import EventStore, OutboxDelivery


@dataclass(frozen=True, slots=True)
class NotificationResult:
    delivered: bool
    status_code: int | None = None
    retry_after: timedelta | None = None
    error: str | None = None


class NtfyNotifier:
    """Send a generic text-only wake-up without event or person metadata."""

    def __init__(
        self,
        endpoint: str,
        token: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._endpoint = endpoint
        self._token = token
        self._transport = transport

    def send(self, now: datetime) -> NotificationResult:
        headers = {"Content-Type": "text/plain; charset=utf-8", "Title": "Safety alert"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            with httpx.Client(transport=self._transport, timeout=5.0) as client:
                response = client.post(
                    self._endpoint,
                    headers=headers,
                    content="Open the local supervisor dashboard: an alert requires review.",
                )
        except httpx.HTTPError as exc:
            return NotificationResult(delivered=False, error=type(exc).__name__)
        if 200 <= response.status_code < 300:
            return NotificationResult(delivered=True, status_code=response.status_code)
        return NotificationResult(
            delivered=False,
            status_code=response.status_code,
            retry_after=_parse_retry_after(response.headers.get("Retry-After"), now),
            error=f"notification provider returned HTTP {response.status_code}",
        )


class NotificationDispatcher:
    def __init__(
        self,
        store: EventStore,
        notifier: NtfyNotifier,
        *,
        max_attempts: int = 6,
        lease_duration: timedelta = timedelta(seconds=30),
        base_retry: timedelta = timedelta(seconds=5),
        max_retry: timedelta = timedelta(minutes=15),
    ) -> None:
        self._store = store
        self._notifier = notifier
        self._max_attempts = max_attempts
        self._lease_duration = lease_duration
        self._base_retry = base_retry
        self._max_retry = max_retry

    def run_once(self, now: datetime | None = None) -> bool:
        attempted_at = now or datetime.now(UTC)
        delivery = self._store.claim_next_delivery(attempted_at, self._lease_duration)
        if delivery is None:
            return False
        result = self._notifier.send(attempted_at)
        if result.delivered:
            self._store.mark_delivery_succeeded(delivery, attempted_at)
            return True
        terminal = _is_terminal(result, delivery, self._max_attempts)
        retry_at = None if terminal else attempted_at + self._retry_delay(delivery, result)
        self._store.mark_delivery_failed(
            delivery,
            retry_at=retry_at,
            terminal=terminal,
            error=result.error or "notification delivery failed",
            status_code=result.status_code,
        )
        return True

    def _retry_delay(
        self, delivery: OutboxDelivery, result: NotificationResult
    ) -> timedelta:
        if result.retry_after is not None:
            return max(result.retry_after, timedelta(0))
        multiplier = 2 ** max(0, delivery.attempt_count - 1)
        return min(self._base_retry * multiplier, self._max_retry)


def _is_terminal(
    result: NotificationResult, delivery: OutboxDelivery, max_attempts: int
) -> bool:
    if delivery.attempt_count >= max_attempts:
        return True
    if result.status_code is None:
        return False
    return 400 <= result.status_code < 500 and result.status_code not in {408, 429}


def _parse_retry_after(value: str | None, now: datetime) -> timedelta | None:
    if value is None:
        return None
    try:
        return timedelta(seconds=max(0, int(value)))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return max(parsed - now, timedelta(0))
