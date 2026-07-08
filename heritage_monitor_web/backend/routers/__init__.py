from fastapi import APIRouter
from .buildings import router as buildings_router
from .inspections import router as inspections_router
from .history import router as history_router
from .reports import router as reports_router

api_router = APIRouter()
api_router.include_router(buildings_router)
api_router.include_router(inspections_router)
api_router.include_router(history_router)
api_router.include_router(reports_router)
