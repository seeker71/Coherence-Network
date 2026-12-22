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
a signal. Routes that need authorisation use separate dependencies.
"""

from __future__ import annotations

import logging
import string
from typing import Awaitable, Callable, Optional, Tuple
from urllib.parse import quote

from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp


logger = logging.getLogger(__name__)


AttributionTriple = Tuple[Optional[str], Optional[str], list[str]]


def _header_text(name: str) -> str:
    """The name as a header can carry it: letters outside ASCII are percent-encoded."""
    return quote(name, safe=string.punctuation + " ")


def _presented_keys(headers) -> list[str]:
    """The distinct contributor keys a request carries, the bearer key first."""
    scheme, _, bearer = (headers.get("authorization") or "").partition(" ")
    candidates = [bearer if scheme.lower() == "bearer" else "", headers.get("x-api-key") or ""]
    return list(dict.fromkeys(k.strip() for k in candidates if k.strip().startswith("cc_")))


def _extract(headers) -> AttributionTriple:
    """Pure extraction: given request headers, return (contributor_id, source, scopes).

    Imported from contributor_key_store lazily so the module stays usable
    during tests that monkey-patch the store.
    """
    # 1. A contributor key
    for raw_key in _presented_keys(headers):
        try:
            from app.services import contributor_key_store

            row = contributor_key_store.verify(raw_key)
            if row is not None:
                return row.contributor_id, "verified", list(row.scopes)
        except Exception:
            logger.exception("attribution: key verify raised")
            # Fall through to claimed/none

    # 2. X-Contributor-Id: <handle>  (trust-me-bro signal)
    claimed = headers.get("x-contributor-id")
    if claimed:
        claimed = claimed.strip()
        if claimed:
            return claimed, "claimed", []

    return None, None, []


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
            contributor_id, source, scopes = await run_in_threadpool(_extract, request.headers)
        else:
            contributor_id, source, scopes = _extract(request.headers)
        request.state.contributor_id = contributor_id
        request.state.attribution_source = source
        request.state.contributor_scopes = scopes

        response = await call_next(request)

        if contributor_id:
            response.headers["X-Attributed-To"] = _header_text(contributor_id)
            response.headers["X-Attribution-Source"] = source or "none"
        else:
            response.headers["X-Attribution-Source"] = "none"

        return response
