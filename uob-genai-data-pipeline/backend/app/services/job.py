import uuid
from typing import Dict, Optional

from app.models.chunk import PipelineOverview
from app.models.job import IngestRequest
from app.repositories.broker import BrokerDispatchError, dispatch_ingestion_job
from app.repositories.state_store import get_job, list_chunks, list_jobs, now_iso, upsert_job


def create_and_dispatch_job(req: IngestRequest) -> Dict[str, str]:
    job_id = f"job-{uuid.uuid4().hex[:8]}"
    created = now_iso()

    job_record = {
        "job_id": job_id,
        "celery_task_id": None,
        "source_system": req.source_system,
        "target_system": req.target_system,
        "source_type": req.source_type,
        "domain": req.domain,
        "document_title": req.document_title,
        "status": "QUEUED",
        "stage": "Queued in Celery Broker",
        "records_expected": req.records_expected,
        "records_processed": 0,
        "dq_score": 0.0,
        "chunks_created": 0,
        "error_message": None,
        "created_at": created,
        "updated_at": created,
    }
    upsert_job(job_id, job_record)

    try:
        celery_task_id = dispatch_ingestion_job(job_id, req.model_dump())
    except BrokerDispatchError as exc:
        upsert_job(
            job_id,
            {
                "status": "FAILED",
                "stage": "FAILED dispatching to Celery Broker",
                "error_message": str(exc),
            },
        )
        raise

    upsert_job(job_id, {"celery_task_id": celery_task_id})
    return {
        "message": "Ingestion job dispatched to Celery queue.",
        "job_id": job_id,
        "celery_task_id": celery_task_id,
        "status": "QUEUED",
    }


def get_pipeline_overview() -> PipelineOverview:
    jobs = list_jobs()
    chunks = list_chunks()

    completed = sum(1 for j in jobs if j.get("status") == "COMPLETED")
    failed = sum(1 for j in jobs if j.get("status") == "FAILED")
    active = sum(1 for j in jobs if j.get("status") in ("QUEUED", "RUNNING"))

    scores = [float(j.get("dq_score", 0.0)) for j in jobs if j.get("status") == "COMPLETED"]
    avg_dq = round(sum(scores) / len(scores), 1) if scores else 0.0

    return PipelineOverview(
        total_jobs=len(jobs),
        completed_jobs=completed,
        running_or_queued_jobs=active,
        failed_jobs=failed,
        total_rag_chunks=len(chunks),
        avg_dq_score=avg_dq,
        jobs=jobs,
    )


def get_job_or_none(job_id: str) -> Optional[dict]:
    return get_job(job_id)
