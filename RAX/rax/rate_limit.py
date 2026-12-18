"""
Centralized sliding-window rate limiter for external LLM/embedding APIs.

Single shared throttle for: embeddings, contextualization (LLM), query expansion (LLM).
"""
from __future__ import annotations

import threading
import time
import logging
from collections import deque

logger = logging.getLogger(__name__)


class RateLimiter:
    """
    Sliding-window rate limiter. Thread-safe.

    Usage:
        limiter = RateLimiter(max_calls=28, window_s=60)  # 28/min to leave headroom
        limiter.wait()  # blocks until a call slot is available
        # ... make API call ...
    """

    def __init__(self, max_calls: int = 28, window_s: float = 60.0):
        self.max_calls = max_calls
        self.window_s = window_s
        self._timestamps: deque = deque()
        self._lock = threading.Lock()

    def wait(self, n: int = 1):
        """Block until n call slots are available. Call before each API request."""
        sleep_s = 0
        with self._lock:
            now = time.monotonic()
            # Prune old timestamps
            cutoff = now - self.window_s
            while self._timestamps and self._timestamps[0] < cutoff:
                self._timestamps.popleft()

            if len(self._timestamps) + n > self.max_calls:
                # Wait until enough slots free up
                slots_needed = len(self._timestamps) + n - self.max_calls
                # The slot-th oldest timestamp needs to fall out
                wait_until = self._timestamps[slots_needed - 1] + self.window_s
                sleep_s = max(0, wait_until - now)
                if sleep_s > 0:
                    logger.info(f"Rate limiter: waiting {sleep_s:.1f}s ({len(self._timestamps)}/{self.max_calls} in last {self.window_s:.0f}s, need {n} slots)")

            # Record n calls
            self._timestamps.extend([now] * n)

        # Sleep outside lock so other threads can proceed
        if sleep_s > 0:
            time.sleep(sleep_s)

    @property
    def usage(self) -> tuple[int, int]:
        """Return (recent_calls, max_calls) for monitoring."""
        now = time.monotonic()
        cutoff = now - self.window_s
        with self._lock:
            while self._timestamps and self._timestamps[0] < cutoff:
                self._timestamps.popleft()
            return len(self._timestamps), self.max_calls


# ── Global singleton: shared across API calls ─────────────────────

# 28 calls per 60s = conservative default headroom
_tu_limiter = RateLimiter(max_calls=28, window_s=60.0)


def tu_wait(n: int = 1):
    """Wait for API rate limit slot. Call before rate-limited API requests.
    
    Args:
        n: Number of slots to reserve (e.g. 2 for contextualize+embed pair).
    """
    _tu_limiter.wait(n)


def tu_limiter() -> RateLimiter:
    """Access the global rate limiter for monitoring."""
    return _tu_limiter
