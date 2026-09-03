import time
from datetime import UTC, datetime

from wbgt_pilot.event_store import EventStore
from wbgt_pilot.notifications import NotificationDispatcher, NtfyNotifier
from wbgt_pilot.settings import Settings


def main() -> None:
    settings = Settings.model_validate({})
    if settings.ntfy_endpoint is None:
        raise SystemExit("NTFY_ENDPOINT is required")
    store = EventStore(settings.data_dir)
    notifier = NtfyNotifier(
        str(settings.ntfy_endpoint),
        settings.ntfy_token.get_secret_value() if settings.ntfy_token else None,
    )
    dispatcher = NotificationDispatcher(store, notifier)
    try:
        while True:
            worked = dispatcher.run_once(datetime.now(UTC))
            time.sleep(0.1 if worked else settings.notification_poll_seconds)
    except KeyboardInterrupt:
        pass
    finally:
        store.close()


if __name__ == "__main__":
    main()
