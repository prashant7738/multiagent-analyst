"""In-process sliding-window rate limiting for credential endpoints.

State lives in process memory, which is enough to blunt online password
guessing on a single instance. The interface is small on purpose so it can be
swapped for a Redis-backed implementation when running multiple instances.
"""

from __future__ import annotations

import threading
import time
from collections import deque


class TooManyAttemptsError(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__("Too many attempts.")
        self.retry_after = max(1, int(retry_after))


class SlidingWindowLimiter:
    """Allow at most ``max_events`` recorded events per key within ``window_seconds``."""

    def __init__(self, max_events: int, window_seconds: float, clock=time.monotonic) -> None:
        self.max_events = max_events
        self.window = window_seconds
        self._clock = clock
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        events = self._events.get(key)
        if events is None:
            return deque()
        while events and now - events[0] >= self.window:
            events.popleft()
        if not events:
            self._events.pop(key, None)
        return events

    def check(self, key: str) -> None:
        """Raise ``TooManyAttemptsError`` if ``key`` is already at its limit."""
        now = self._clock()
        with self._lock:
            events = self._prune(key, now)
            if len(events) >= self.max_events:
                raise TooManyAttemptsError(self.window - (now - events[0]))

    def record(self, key: str) -> None:
        now = self._clock()
        with self._lock:
            self._prune(key, now)
            self._events.setdefault(key, deque()).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)
