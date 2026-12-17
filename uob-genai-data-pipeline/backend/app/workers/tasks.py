import time
from celery import shared_task

from app.repositories.state_store import replace_job_chunks, upsert_job
from app.repositories.vector_repo import upsert_chunks_to_vectordb
from app.services.ingestion import (
    build_enriched_chunks,
    chunk_text,
    compute_dq_score,
    normalize_text,
)


@shared_task(bind=True, name="pipeline.ingest_and_prepare_rag")
def ingest_and_prepare_rag(self, job_id: str, payload: dict):
    try:
        upsert_job(
            job_id,
            {
                "celery_task_id": self.request.id,
                "status": "RUNNING",
                "stage": "1/5 Extracting & Normalizing Upstream Payload",
            },
        )
        time.sleep(0.8)

        normalized = normalize_text(payload["raw_content"])
        if not normalized:
            raise ValueError("Konten kosong setelah normalisasi.")

        upsert_job(job_id, {"stage": "2/5 Running Data Quality & Schema Checks"})
        time.sleep(0.8)

        chunk_size = int(payload.get("chunk_size", 350))
        overlap = int(payload.get("overlap", 50))
        raw_chunks = chunk_text(normalized, chunk_size=chunk_size, overlap=overlap)

        dq_score, records_processed = compute_dq_score(
            normalized=normalized,
            records_expected=int(payload.get("records_expected", 1)),
            chunks_count=len(raw_chunks),
        )

        upsert_job(
            job_id,
            {
                "stage": "3/5 Enriching Metadata & Chunking for RAG",
                "dq_score": dq_score,
                "records_processed": records_processed,
            },
        )
        time.sleep(0.8)

        enriched_chunks = build_enriched_chunks(
            job_id=job_id,
            payload=payload,
            raw_chunks=raw_chunks,
            dq_score=dq_score,
        )

        upsert_job(job_id, {"stage": "4/5 Generating Embeddings & Upserting to Vector DB"})
        vdb_info = upsert_chunks_to_vectordb(job_id=job_id, chunks=enriched_chunks)

        upsert_job(job_id, {"stage": "5/5 Reconciling & Persisting State"})
        replace_job_chunks(job_id, enriched_chunks)
        time.sleep(0.5)

        upsert_job(
            job_id,
            {
                "status": "COMPLETED",
                "stage": f"COMPLETED - Indexed in ChromaDB ({vdb_info['embedding_provider']})",
                "chunks_created": len(enriched_chunks),
                "records_processed": records_processed,
                "dq_score": dq_score,
                "error_message": None,
            },
        )
        return {
            "job_id": job_id,
            "chunks_created": len(enriched_chunks),
            "dq_score": dq_score,
            "vectordb": vdb_info,
        }

    except Exception as exc:
        upsert_job(
            job_id,
            {
                "status": "FAILED",
                "stage": "FAILED during processing",
                "error_message": str(exc),
            },
        )
        raise
