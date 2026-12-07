from fastapi import APIRouter, HTTPException, status

from app.models.chunk import PipelineOverview
from app.models.job import IngestRequest
from app.repositories.broker import BrokerDispatchError
from app.services.job import create_and_dispatch_job, get_job_or_none, get_pipeline_overview

router = APIRouter(prefix="/api", tags=["Jobs"])


@router.post("/ingest", status_code=status.HTTP_202_ACCEPTED)
def trigger_ingestion(req: IngestRequest):
    try:
        return create_and_dispatch_job(req)
    except BrokerDispatchError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Failed to queue ingestion job: {exc}",
        ) from exc


@router.get("/overview", response_model=PipelineOverview)
def get_overview():
    return get_pipeline_overview()


@router.get("/jobs/{job_id}")
def get_job_detail(job_id: str):
    job = get_job_or_none(job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job
