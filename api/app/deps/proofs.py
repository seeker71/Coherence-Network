"""How refusals of an identity proof are answered over HTTP."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException

from app.services.identity_proof_service import ProofRejected, ProofUnavailable


@contextmanager
def proof_errors(rejected: int = 400) -> Iterator[None]:
    try:
        yield
    except ProofRejected as exc:
        raise HTTPException(rejected, str(exc)) from exc
    except ProofUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
