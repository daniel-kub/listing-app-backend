"""Prosty limiter w pamięci procesu (okno przesuwne).

Działa poprawnie przy jednym procesie (np. `fastapi run`). Przy kilku workerach
każdy ma własne liczniki; wtedy trzeba przenieść je np. do Redisa albo bazy.
"""
import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        hits = self._hits[key]
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        return hits

    def retry_after(self, key: str) -> int:
        """0 gdy limit nie jest przekroczony, inaczej liczba sekund do odblokowania."""
        now = time.monotonic()
        with self._lock:
            hits = self._prune(key, now)
            if len(hits) < self.limit:
                if not hits:
                    del self._hits[key]
                return 0
            return max(1, int(hits[0] + self.window - now) + 1)

    def hit(self, key: str):
        now = time.monotonic()
        with self._lock:
            self._prune(key, now).append(now)

    def reset(self, key: str):
        with self._lock:
            self._hits.pop(key, None)
