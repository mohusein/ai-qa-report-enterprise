
from __future__ import annotations

import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator


@dataclass
class OperationMetrics:
    """Aggregated measurements for one worker operation."""

    started: int = 0
    completed: int = 0
    failed: int = 0
    total_seconds: float = 0.0
    min_seconds: float | None = None
    max_seconds: float | None = None

    @property
    def average_seconds(self) -> float:
        finished = self.completed + self.failed
        return self.total_seconds / finished if finished else 0.0


@dataclass
class WorkerMetrics:
    """Thread-safe, in-memory worker performance telemetry."""

    _operations: dict[str, OperationMetrics] = field(
        default_factory=lambda: defaultdict(OperationMetrics),
        init=False,
        repr=False,
    )
    _lock: threading.Lock = field(
        default_factory=threading.Lock,
        init=False,
        repr=False,
    )
    _started_at: float = field(
        default_factory=time.monotonic,
        init=False,
        repr=False,
    )

    @contextmanager
    def track(self, operation: str) -> Iterator[None]:
        """Measure an operation and record success or failure."""
        if not operation:
            raise ValueError("Operation name cannot be empty")

        with self._lock:
            self._operations[operation].started += 1

        start = time.perf_counter()
        succeeded = False

        try:
            yield
            succeeded = True
        finally:
            elapsed = time.perf_counter() - start

            with self._lock:
                stats = self._operations[operation]

                if succeeded:
                    stats.completed += 1
                else:
                    stats.failed += 1

                stats.total_seconds += elapsed

                if (
                    stats.min_seconds is None
                    or elapsed < stats.min_seconds
                ):
                    stats.min_seconds = elapsed

                if (
                    stats.max_seconds is None
                    or elapsed > stats.max_seconds
                ):
                    stats.max_seconds = elapsed

    def snapshot(self) -> dict[str, dict[str, float | int | None]]:
        """Return an independent snapshot of collected metrics."""
        with self._lock:
            result = {}

            for name, stats in self._operations.items():
                finished = stats.completed + stats.failed

                result[name] = {
                    "started": stats.started,
                    "completed": stats.completed,
                    "failed": stats.failed,
                    "active": stats.started - finished,
                    "total_seconds": stats.total_seconds,
                    "average_seconds": stats.average_seconds,
                    "min_seconds": stats.min_seconds,
                    "max_seconds": stats.max_seconds,
                }

            return result

    def uptime_seconds(self) -> float:
        """Return elapsed time since metrics initialization."""
        return time.monotonic() - self._started_at

    def throughput_per_hour(self, operation: str) -> float:
        """Return average successful operations per hour."""
        with self._lock:
            completed = self._operations.get(operation)
            count = completed.completed if completed else 0

        uptime = self.uptime_seconds()
        return count * 3600.0 / uptime if uptime > 0 else 0.0

    def reset(self) -> None:
        """Clear collected measurements."""
        with self._lock:
            self._operations.clear()
            self._started_at = time.monotonic()


# Shared metrics collector for this Python process.
worker_metrics = WorkerMetrics()
