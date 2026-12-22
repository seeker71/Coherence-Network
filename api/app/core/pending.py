"""Things a caller started and has to finish: held in this process, for a while, once.

A restart forgets them and several processes do not share them; the caller then
starts again. That suits short exchanges such as a challenge or a sign-in.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


class PendingFull(Exception):
    """As many exchanges are open as this store holds."""


class Pending(Generic[K, V]):
    """A bounded map whose entries end after ``seconds`` or when they are taken."""

    def __init__(self, seconds: float, limit: int = 10_000) -> None:
        self._seconds = seconds
        self._limit = limit
        self._entries: OrderedDict[K, tuple[V, float]] = OrderedDict()
        self._lock = threading.Lock()

    def put(self, key: K, value: V) -> None:
        """Hold ``value``; an earlier entry under the same key is replaced."""
        now = time.monotonic()
        with self._lock:
            self._entries.pop(key, None)
            # Every entry lives equally long, so the oldest always ends first.
            while self._entries and self._ended(next(iter(self._entries.values())), now):
                self._entries.popitem(last=False)
            if len(self._entries) >= self._limit:
                raise PendingFull
            self._entries[key] = (value, now)

    def get(self, key: K) -> V | None:
        with self._lock:
            return self._read(key)

    def take(self, key: K, expected: V | None = None) -> V | None:
        """Remove and return the entry. With ``expected``, only when it is still that value."""
        with self._lock:
            value = self._read(key)
            if value is None or (expected is not None and value != expected):
                return None
            del self._entries[key]
            return value

    def _read(self, key: K) -> V | None:
        entry = self._entries.get(key)
        return None if entry is None or self._ended(entry, time.monotonic()) else entry[0]

    def _ended(self, entry: tuple[V, float], now: float) -> bool:
        return now - entry[1] > self._seconds
