import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import isfinite
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from wbgt_pilot.source_health import HealthState, SourceHealth, utc_now
from wbgt_worker.model import ModelIdentity


class VideoCapture(Protocol):
    def isOpened(self) -> bool: ...
    def read(self) -> tuple[bool, np.ndarray[Any, Any]]: ...
    def get(self, property_id: int) -> float: ...
    def release(self) -> None: ...


class HealthWriter(Protocol):
    def write(self, health: SourceHealth) -> None: ...


@dataclass(frozen=True, slots=True)
class CapturedFrame:
    sequence: int
    observed_at: datetime
    image: np.ndarray[Any, Any]


class LatestFrameCapture:
    """Owns one source and exposes only its newest frame to inference."""

    def __init__(
        self,
        *,
        source: str,
        source_id: str,
        health_store: HealthWriter,
        model_identity: ModelIdentity,
        replay: bool = False,
        reconnect_initial: float = 1.0,
        reconnect_max: float = 30.0,
        health_interval: timedelta = timedelta(seconds=1),
        capture_factory: Callable[[str], VideoCapture] = cv2.VideoCapture,
        replay_queue_size: int = 32,
    ) -> None:
        self._source = source
        self._source_id = source_id
        self._health_store = health_store
        self._model_identity = model_identity
        self._replay = replay
        self._reconnect_initial = reconnect_initial
        self._reconnect_max = reconnect_max
        self._health_interval = health_interval
        self._capture_factory = capture_factory
        self._replay_queue_size = replay_queue_size
        self._condition = threading.Condition()
        self._stop = threading.Event()
        self._frames: deque[CapturedFrame] = deque()
        self._sequence = 0
        self._thread: threading.Thread | None = None
        self._active_capture: VideoCapture | None = None
        self._last_frame_at: datetime | None = None

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("capture already started")
        self._thread = threading.Thread(
            target=self._run_guarded, name="fall-capture", daemon=True
        )
        self._thread.start()

    def next_frame(self, after_sequence: int, timeout: float) -> CapturedFrame | None:
        with self._condition:
            self._condition.wait_for(
                lambda: any(frame.sequence > after_sequence for frame in self._frames)
                or self._stop.is_set(),
                timeout=timeout,
            )
            eligible = [frame for frame in self._frames if frame.sequence > after_sequence]
            if not eligible:
                return None
            frame = eligible[0] if self._replay else eligible[-1]
            while self._frames and self._frames[0].sequence <= frame.sequence:
                self._frames.popleft()
            self._condition.notify_all()
            return frame

    def stop(self) -> None:
        self._stop.set()
        with self._condition:
            if self._active_capture is not None:
                self._active_capture.release()
            self._condition.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        reconnect_delay = self._reconnect_initial
        reconnect_attempts = 0
        last_frame_at: datetime | None = None
        while not self._stop.is_set():
            self._write_health("connecting", last_frame_at, reconnect_attempts)
            capture = self._capture_factory(self._source)
            with self._condition:
                self._active_capture = capture
            if not capture.isOpened():
                capture.release()
                with self._condition:
                    self._active_capture = None
                reconnect_attempts += 1
                self._write_health(
                    "stale", last_frame_at, reconnect_attempts, "source could not be opened"
                )
                if self._replay or self._stop.wait(reconnect_delay):
                    break
                reconnect_delay = min(reconnect_delay * 2, self._reconnect_max)
                continue

            reconnect_delay = self._reconnect_initial
            last_health_write: datetime | None = None
            replay_origin = self._replay_origin()
            replay_frame_index = 0
            replay_fps = capture.get(cv2.CAP_PROP_FPS) if self._replay else 0.0
            if not isfinite(replay_fps) or replay_fps <= 0:
                replay_fps = 30.0
            while not self._stop.is_set():
                success, image = capture.read()
                if not success:
                    capture.release()
                    with self._condition:
                        self._active_capture = None
                    reconnect_attempts += 1
                    self._write_health(
                        "stale", last_frame_at, reconnect_attempts, "frame read failed"
                    )
                    break
                observed_at = utc_now()
                if self._replay:
                    position_ms = capture.get(cv2.CAP_PROP_POS_MSEC)
                    fallback_ms = replay_frame_index * 1000.0 / replay_fps
                    if not isfinite(position_ms) or position_ms < 0:
                        position_ms = fallback_ms
                    observed_at = replay_origin + timedelta(
                        milliseconds=max(position_ms, fallback_ms)
                    )
                    replay_frame_index += 1
                last_frame_at = observed_at
                self._last_frame_at = observed_at
                with self._condition:
                    if self._replay:
                        self._condition.wait_for(
                            lambda: len(self._frames) < self._replay_queue_size
                            or self._stop.is_set()
                        )
                        if self._stop.is_set():
                            break
                    else:
                        self._frames.clear()
                    self._sequence += 1
                    self._frames.append(CapturedFrame(self._sequence, observed_at, image))
                    self._condition.notify_all()
                if (
                    last_health_write is None
                    or observed_at - last_health_write >= self._health_interval
                ):
                    reconnect_attempts = 0
                    self._write_health("live", observed_at, reconnect_attempts)
                    last_health_write = observed_at
            if self._replay:
                break
            if not self._stop.wait(reconnect_delay):
                reconnect_delay = min(reconnect_delay * 2, self._reconnect_max)

        with self._condition:
            if self._active_capture is not None:
                self._active_capture.release()
                self._active_capture = None
        self._write_health("stopped", last_frame_at, reconnect_attempts)

    def _run_guarded(self) -> None:
        try:
            self._run()
        except Exception as error:
            self._write_health(
                "stopped",
                self._last_frame_at,
                0,
                f"capture failed: {type(error).__name__}",
            )
        finally:
            with self._condition:
                if self._active_capture is not None:
                    self._active_capture.release()
                    self._active_capture = None
                self._condition.notify_all()

    def _replay_origin(self) -> datetime:
        if not self._replay:
            return utc_now()
        try:
            return datetime.fromtimestamp(Path(self._source).stat().st_mtime, UTC)
        except OSError:
            return datetime.fromtimestamp(0, UTC)

    def _write_health(
        self,
        state: HealthState,
        last_frame_at: datetime | None,
        reconnect_attempts: int,
        error: str | None = None,
    ) -> None:
        self._health_store.write(
            SourceHealth(
                source_id=self._source_id,
                state=state,
                updated_at=utc_now(),
                last_frame_at=last_frame_at,
                reconnect_attempts=reconnect_attempts,
                model_version=self._model_identity.version,
                model_checksum=self._model_identity.checksum,
                last_error=error,
            )
        )
