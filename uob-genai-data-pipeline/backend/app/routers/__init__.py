from fastapi import APIRouter

from app.routers import chunks, health, jobs,products

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(jobs.router)
api_router.include_router(chunks.router)
api_router.include_router(products.router)
