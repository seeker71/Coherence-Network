"""The household and groceries service: /api/household, /api/grocery and /api/ping."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.base import BaseHTTPMiddleware

from app.config_loader import get_bool
from app.middleware.rate_limit import RateLimitMiddleware
from app.routers import grocery, household
from app.services import unified_db
from app.services.config_service import get_cors_origins, get_database_url

_startup_logger = logging.getLogger("coherence.api.startup")


def _warn_on_suspect_cors_config() -> None:
    _ao_list = get_cors_origins()
    _ao = _ao_list[0] if _ao_list else "http://localhost:3000"
    if _ao == "http://localhost:3000" and "postgres" in get_database_url():
        _startup_logger.warning(
            "CORS_DEFAULT_IN_PRODUCTION ALLOWED_ORIGINS is still 'http://localhost:3000' "
            "but database contains 'postgres', indicating a production database. "
            "Set CORS origins in config to your production domain(s)."
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    _warn_on_suspect_cors_config()
    # Database schema readiness is a startup gate: a failure must reach the
    # supervisor so it retries a clean process.
    unified_db.ensure_schema()
    yield


app = FastAPI(
    title="Coherence Network household and groceries",
    version="1.0.0",
    lifespan=lifespan,
    openapi_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "Authorization",
        "X-Request-ID",
        "X-Agent-Execute-Token",
        "X-Admin-Key",
        "X-API-Key",
        "X-Idea-ID",
        "X-Contributor-Id",
        "X-Session-Fingerprint",
        "X-Referrer-Contributor-Id",
    ],
    expose_headers=["X-Request-ID"],
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to all responses per OWASP best practices."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if get_bool("server", "enable_hsts", default=False):
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Generate or propagate X-Request-ID for tracing across services."""

    async def dispatch(self, request: Request, call_next):
        request_id = None
        for key in ("x-request-id", "x-amzn-trace-id", "cf-ray"):
            value = request.headers.get(key)
            if value:
                request_id = value
                break
        if not request_id:
            request_id = str(uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestIDMiddleware)
app.add_middleware(RateLimitMiddleware)


class PingResponse(BaseModel):
    """GET /api/ping response."""

    model_config = ConfigDict(extra="forbid")
    pong: Annotated[bool, Field(description="Always true when API is reachable")]
    timestamp: Annotated[str, Field(description="ISO8601 UTC")]


@app.get("/api/ping", response_model=PingResponse, summary="Lightweight liveness ping with current UTC timestamp")
async def ping():
    """Lightweight liveness ping with current UTC timestamp."""
    now = datetime.now(timezone.utc)
    return PingResponse(pong=True, timestamp=now.strftime("%Y-%m-%dT%H:%M:%SZ"))


app.include_router(household.router, prefix="/api", tags=["household"])
app.include_router(grocery.router, prefix="/api", tags=["grocery"])
