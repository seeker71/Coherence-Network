"""Release/public gate API routes for machine access."""

from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, HTTPException, Query

from app.services import release_gate_service as gates
from app.services.config_service import get_config, get_github_token

router = APIRouter()


def _github_token() -> str | None:
    return get_github_token()


@router.get("/gates/main-head", summary="Gates Main Head")
async def gates_main_head(
    repo: str = Query("seeker71/Coherence-Network"),
    branch: str = Query("main"),
    timeout_seconds: float = Query(6.0, ge=1.0, le=60.0),
) -> dict:
    try:
        sha = gates.get_branch_head_sha(
            repo,
            branch,
            github_token=_github_token(),
            timeout=timeout_seconds,
        )
    except Exception:
        raise HTTPException(status_code=500, detail="Unable to resolve branch head SHA")
    if not sha:
        raise HTTPException(status_code=502, detail="Could not resolve branch head SHA")
    return {"repo": repo, "branch": branch, "sha": sha}
