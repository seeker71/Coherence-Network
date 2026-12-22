"""Attribution middleware — populates request.state with WHO is calling.

Two paths, checked in order:

1. `Authorization: Bearer cc_<contributor>_<hex>`, or the same key in
   `X-API-Key` — looked up against the
   `contributor_key_store`. If the store recognises the key and the key
   is not revoked, `request.state.attribution_source = "verified"` and
   scopes are populated from the stored row.

2. `X-Contributor-Id: <handle>` — taken as-is with no proof.
   `request.state.attribution_source = "claimed"` and scopes are empty.

Neither → `request.state.contributor_id = None`, source = None.

Every response carries two echo headers so clients can see exactly what
the server attributed their call to:

    X-Attributed-To: <contributor_id>  (absent when None)
    X-Attribution-Source: verified|claimed|none

This middleware does NOT authenticate or authorise anything. It records
a signal. Routes decide with the dependencies in `app/deps/identity.py`.
"""

from __future__ import annotations

import logging
import string
from typing import Awaitable, Callable, NamedTuple
from urllib.parse import quote

from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp


logger = logging.getLogger(__name__)


class Seen(NamedTuple):
    """Who a request says it is from, and the key that proves it if there is one."""

    contributor_id: str | None = None
    source: str | None = None
    scopes: list[str] = []
    key: str | None = None


def _header_text(name: str) -> str:
    """The name as a header can carry it: letters outside ASCII are percent-encoded."""
    return quote(name, safe=string.punctuation + " ")


def _presented_keys(headers) -> list[str]:
    """The distinct contributor keys a request carries, the bearer key first."""
    scheme, _, bearer = (headers.get("authorization") or "").partition(" ")
    candidates = [bearer if scheme.lower() == "bearer" else "", headers.get("x-api-key") or ""]
    return list(dict.fromkeys(k.strip() for k in candidates if k.strip().startswith("cc_")))


def _extract(headers) -> Seen:
    """Read the attribution out of request headers.

    Imported from contributor_key_store lazily so the module stays usable
    during tests that monkey-patch the store.
    """
    # 1. A contributor key
    for key in _presented_keys(headers):
        try:
            from app.services import contributor_key_store

            row = contributor_key_store.verify(key)
            if row is not None:
                return Seen(row.contributor_id, "verified", list(row.scopes), key)
        except Exception:
            logger.exception("attribution: key verify raised")
            # Fall through to claimed/none

    # 2. X-Contributor-Id: <handle>  (trust-me-bro signal)
    claimed = (headers.get("x-contributor-id") or "").strip()
    return Seen(claimed, "claimed") if claimed else Seen()


class AttributionMiddleware(BaseHTTPMiddleware):
    """Populates request.state and echoes the result on the response."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if _presented_keys(request.headers):
            # Reads the database, so it runs beside the event loop, not on it.
            seen = await run_in_threadpool(_extract, request.headers)
        else:
            seen = _extract(request.headers)
        request.state.contributor_id = seen.contributor_id
        request.state.attribution_source = seen.source
        request.state.contributor_scopes = list(seen.scopes)
        request.state.contributor_key = seen.key

        response = await call_next(request)

        if seen.contributor_id:
            response.headers["X-Attributed-To"] = _header_text(seen.contributor_id)
        response.headers["X-Attribution-Source"] = seen.source or "none"

        return response
