"""Values this process hands out and recognises again without keeping a list of them.

The key is made anew with each process: a restart ends whatever was handed out,
and several processes do not accept each other's values.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time

_key = secrets.token_bytes(32)


def digest(*parts: str) -> str:
    """A digest of these parts that only this process can make."""
    return hmac.new(_key, json.dumps(parts).encode(), hashlib.sha256).hexdigest()


def end_after(seconds: int) -> str:
    """A moment to put into a value, for ``is_open`` to read later."""
    return str(int(time.time()) + seconds)


def is_open(end: str) -> bool:
    return end.isascii() and end.isdigit() and len(end) < 12 and time.time() < int(end)
