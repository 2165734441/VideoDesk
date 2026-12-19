"""Deliberate pacing for platform requests.

Douyin shows a slider/verification page when a run scrolls or resolves videos
faster than a person could.  The helpers here only decide *when* a request is
allowed to run: randomized gaps plus a short rest every few videos.  They do
not change what is requested and do not try to bypass any check.
"""
from __future__ import annotations

import random
import threading
import time
from urllib.parse import urlparse

DOUYIN_HOSTS = ('douyin.com', 'iesdouyin.com')

# Seconds between two Douyin video downloads/resolves (randomized per slot).
DY_START_MIN = 2.5
DY_START_MAX = 4.5
DY_MIN_GAP = 4.5
DY_MAX_GAP = 8.0
# After this many slots, take a longer rest so anti-bot counters can cool down.
DY_BURST = 10
DY_REST_MIN = 25.0
DY_REST_MAX = 40.0
# Search/listing pages: delay between scroll steps and after a solved check.
DY_SCROLL_MIN = 2.4
DY_SCROLL_MAX = 4.0
DY_SETTLE_MIN = 2.0
DY_SETTLE_MAX = 3.2
DY_VERIFY_COOLDOWN_MIN = 6.0
DY_VERIFY_COOLDOWN_MAX = 10.0


def is_douyin(url: str) -> bool:
    host = (urlparse(url or '').hostname or '').lower()
    return any(host == name or host.endswith('.' + name) for name in DOUYIN_HOSTS)


def scroll_seconds() -> float:
    return random.uniform(DY_SCROLL_MIN, DY_SCROLL_MAX)


def settle_seconds() -> float:
    return random.uniform(DY_SETTLE_MIN, DY_SETTLE_MAX)


def verify_cooldown_seconds() -> float:
    return random.uniform(DY_VERIFY_COOLDOWN_MIN, DY_VERIFY_COOLDOWN_MAX)


class DouyinPacer:
    """Reserve one spaced slot per Douyin request.

    Slots are reserved under a lock before sleeping, so several download
    workers cannot wake up together.  The lock is released while waiting.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next_at = 0.0
        self._since_rest = 0

    def wait(self, url: str = 'https://www.douyin.com/', cancel=None) -> float:
        if not is_douyin(url):
            return 0.0
        with self._lock:
            now = time.monotonic()
            if self._next_at <= 0:
                target = now + random.uniform(DY_START_MIN, DY_START_MAX)
            else:
                target = max(now, self._next_at + random.uniform(DY_MIN_GAP, DY_MAX_GAP))
            self._since_rest += 1
            if self._since_rest > DY_BURST:
                target += random.uniform(DY_REST_MIN, DY_REST_MAX)
                self._since_rest = 1
            self._next_at = target
        started = time.monotonic()
        while True:
            if cancel is not None:
                cancel()
            remaining = target - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.5, remaining))
        return round(max(0.0, time.monotonic() - started), 2)


DOUYIN = DouyinPacer()


def wait_douyin(url: str, cancel=None) -> float:
    """Wait for this Douyin URL's slot; non-Douyin URLs return immediately."""
    return DOUYIN.wait(url, cancel=cancel)


def reset() -> None:
    """Test helper: forget previous slots and burst count."""
    global DOUYIN
    DOUYIN = DouyinPacer()