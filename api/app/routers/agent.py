"""Agent orchestration API routes. Composes the task, activity, question and usage routers."""

from fastapi import APIRouter

from app.routers.agent_task_log_routes import router as task_log_router
from app.routers.agent_tasks_routes import router as tasks_router
from app.routers.task_activity_routes import router as task_activity_router
from app.routers.agent_usage_routes import router as usage_router
from app.routers.agent_question_routes import router as question_router

router = APIRouter()

# Prefix /agent for all agent sub-routers. Order: more specific paths first.
router.include_router(task_log_router, prefix="/agent")
router.include_router(task_activity_router, prefix="/agent")
router.include_router(question_router, prefix="/agent")
router.include_router(tasks_router, prefix="/agent")
router.include_router(usage_router, prefix="/agent")
