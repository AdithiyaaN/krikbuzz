from fastapi import APIRouter

from app.api.routes.health import router as health_router
from app.api.routes.auth import router as auth_router
from app.api.routes.admin import match_simulator_router, router as admin_router
from app.api.routes.matches import router as matches_router
from app.api.routes.predictions import router as predictions_router
from app.api.routes.chat import router as chat_router
from app.api.routes.ai import router as ai_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(matches_router)
api_router.include_router(admin_router)
api_router.include_router(match_simulator_router)
api_router.include_router(predictions_router)
api_router.include_router(chat_router)
api_router.include_router(ai_router)
