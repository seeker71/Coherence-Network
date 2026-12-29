"""Agent usage, visibility, orchestration guidance, and integration routes."""

from fastapi import APIRouter

from app.services import agent_service

router = APIRouter()


@router.get("/visibility", summary="Unified visibility for pipeline execution, usage telemetry, and remaining tracking gaps")
async def get_visibility() -> dict:
    """Unified visibility for pipeline execution, usage telemetry, and remaining tracking gaps."""
    return agent_service.get_visibility_summary()


@router.get("/invitation", summary="Shared invitation for AI agents entering through web, API, CLI, MCP, Form, or source")
async def get_agent_invitation() -> dict:
    """Shared invitation for AI agents entering through web, API, CLI, MCP, Form, or source."""
    return agent_service.get_agent_invitation()
