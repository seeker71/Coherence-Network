"""Short-lived facts held in this process: each ends after a while or when it is taken.

A restart forgets them and several processes do not share them; a caller in the
middle of an exchange then starts again.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


class PendingFull(Exception):
    """This store holds as many entries as it may."""


class Pending(Generic[K, V]):
    """A bounded map whose entries end after ``seconds``. Safe to use from several threads."""

    def __init__(self, seconds: float, limit: int = 10_000) -> None:
        self._seconds = seconds
        self._limit = limit
        self._entries: OrderedDict[K, tuple[V, float]] = OrderedDict()
        self._lock = threading.Lock()

    def add(self, key: K, value: V) -> bool:
        """Hold ``value``. False, changing nothing, when the key is held already."""
        with self._lock:
            self._drop_ended()
            if key in self._entries:
                return False
            if len(self._entries) >= self._limit:
                raise PendingFull
            self._entries[key] = (value, time.monotonic())
            return True

    def take(self, key: K) -> V | None:
        """Remove and return the entry, or None when it ended or was never held."""
        with self._lock:
            self._drop_ended()
            value, _ = self._entries.pop(key, (None, 0.0))
            return value

    def _drop_ended(self) -> None:
        # Every entry lives equally long, so the oldest always ends first.
        end = time.monotonic() - self._seconds
        while self._entries and next(iter(self._entries.values()))[1] < end:
            self._entries.popitem(last=False)
