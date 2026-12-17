import uuid
from typing import Dict, Optional

from app.models.chunk import PipelineOverview
from app.models.job import IngestRequest
from app.repositories.broker import BrokerDispatchError, dispatch_ingestion_job
from app.repositories.state_store import get_job, list_chunks, list_jobs, now_iso, upsert_job

_ALLOWED_SOURCE_TYPES = {"API_FEED", "SFTP_BATCH_FILE", "POLICY_DOC"}
_ALLOWED_DOMAINS = {"OPERATIONS_SOP", "PRODUCT_GUIDE", "INCIDENT_RUNBOOK", "TRADE_COMPLIANCE"}


def _normalize_overview_job(job: dict) -> dict:
    item = dict(job)
    job_id = str(item.get("job_id") or "")
    is_nhp = job_id.startswith("nhp-ingest-") or "records_total" in item

    fallback_ts = item.get("updated_at") or now_iso()

    item.setdefault(
        "source_system",
        "NHP_CATALOG_XLSX" if is_nhp else "UPSTREAM_SOURCE",
    )
    item.setdefault(
        "target_system",
        "CHROMA_PRODUCT_DB" if is_nhp else "CHROMA_VECTOR_DB",
    )

    default_source_type = "SFTP_BATCH_FILE" if is_nhp else "API_FEED"
    raw_source_type = item.get("source_type")
    if raw_source_type not in _ALLOWED_SOURCE_TYPES:
        item["source_type"] = default_source_type

    default_domain = "PRODUCT_GUIDE" if is_nhp else "OPERATIONS_SOP"
    raw_domain = item.get("domain")
    if raw_domain not in _ALLOWED_DOMAINS:
        item["domain"] = default_domain

    item.setdefault(
        "document_title",
        item.get("sheet_name") or item.get("collection") or job_id or "NHP Catalog",
    )
    item.setdefault(
        "records_expected",
        int(item.get("records_total") or item.get("records_processed") or 0),
    )
    item.setdefault(
        "records_processed",
        int(item.get("records_processed") or 0),
    )
    item.setdefault(
        "dq_score",
        float(item.get("dq_score") if item.get("dq_score") is not None else 100.0),
    )
    item.setdefault(
        "chunks_created",
        int(
            item.get("chunks_created")
            if item.get("chunks_created") is not None
            else item.get("chunks_indexed", 0)
        ),
    )
    item.setdefault("created_at", fallback_ts)
    item.setdefault("updated_at", fallback_ts)
    return item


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
    normalized_jobs = [_normalize_overview_job(j) for j in jobs]
    chunks = list_chunks()

    completed = sum(1 for j in normalized_jobs if j.get("status") == "COMPLETED")
    failed = sum(1 for j in normalized_jobs if j.get("status") == "FAILED")
    active = sum(1 for j in normalized_jobs if j.get("status") in ("QUEUED", "RUNNING"))

    scores = [
        float(j.get("dq_score", 0.0))
        for j in normalized_jobs
        if j.get("status") == "COMPLETED"
    ]
    avg_dq = round(sum(scores) / len(scores), 1) if scores else 0.0

    return PipelineOverview(
        total_jobs=len(normalized_jobs),
        completed_jobs=completed,
        running_or_queued_jobs=active,
        failed_jobs=failed,
        total_rag_chunks=len(chunks),
        avg_dq_score=avg_dq,
        jobs=normalized_jobs,
    )


def get_job_or_none(job_id: str) -> Optional[dict]:
    return get_job(job_id)
