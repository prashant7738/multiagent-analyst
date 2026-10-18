"""Bounded worker pool for pipeline runs.

Each pipeline is CPU- and memory-heavy, so at most ``workers`` run at once and
the rest wait in a FIFO queue instead of each upload spawning its own thread.
Workers are daemon threads (like the old thread-per-job model) so a shutdown is
never held up waiting for a long analysis to finish.
"""

from __future__ import annotations

import logging
import queue
import threading
from typing import Any, Callable

logger = logging.getLogger("api.job_scheduler")


class JobScheduler:
    def __init__(self, workers: int) -> None:
        self.workers = max(1, int(workers))
        self._queue: queue.Queue[tuple[Callable[..., Any], tuple, dict]] = queue.Queue()
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._running = 0
        self._waiting = 0

    def _ensure_workers(self) -> None:
        while len(self._threads) < self.workers:
            thread = threading.Thread(
                target=self._worker, name=f"pipeline-worker-{len(self._threads) + 1}", daemon=True
            )
            thread.start()
            self._threads.append(thread)

    def submit(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> int:
        """Queue ``fn``. Returns how many jobs are ahead of it (0 = starts immediately)."""
        with self._lock:
            self._ensure_workers()
            ahead = max(0, self._running + self._waiting - self.workers + 1)
            self._waiting += 1
        self._queue.put((fn, args, kwargs))
        return ahead

    def _worker(self) -> None:
        while True:
            fn, args, kwargs = self._queue.get()
            with self._lock:
                self._waiting -= 1
                self._running += 1
            try:
                fn(*args, **kwargs)
            except Exception:  # noqa: BLE001 — a failing job must never kill its worker
                logger.exception("Pipeline task crashed outside its own error handling.")
            finally:
                with self._lock:
                    self._running -= 1
                self._queue.task_done()

    @property
    def backlog(self) -> int:
        """Jobs running or waiting."""
        with self._lock:
            return self._running + self._waiting
