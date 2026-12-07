from fastapi import APIRouter

from app.repositories.state_store import now_iso

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check():
    return {"status": "ok", "timestamp": now_iso()}
