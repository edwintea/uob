import hashlib
import math
import os
import time
from pathlib import Path
from typing import List, Optional

from celery import shared_task

from app.models.product import NHP_PRODUCT_KIND, ProductRecord, RecordKind
from app.repositories.product_repo import ProductVectorRepository
from app.repositories.state_store import get_job, replace_job_chunks, upsert_job
from app.repositories.vector_repo import upsert_chunks_to_vectordb
from app.services.catalog_ingestion import build_product_chunks
from app.services.ingestion import (
    build_enriched_chunks,
    chunk_text,
    compute_dq_score,
    normalize_text,
)
from app.services.nhp_xlsx_parser import parse_xlsx_path_records, resolve_record_kind

NHP_INGEST_BATCH_SIZE = 250
NHP_JOB_UPDATE_INTERVAL = 250
NHP_LOCAL_EMBED_DIM = int(os.getenv("NHP_LOCAL_EMBED_DIM", "768"))

_worker_product_repo: Optional[ProductVectorRepository] = None


# --- Flow RAG_DOC (tidak diubah) ---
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
            "vectdb": vdb_info,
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


# --- Helper & Task khusus NHP_PRODUCT (tanpa Ollama) ---
def _persist_nhp_job(job_id: str, **updates) -> None:
    existing = get_job(job_id) or {"job_id": job_id}
    merged = {**existing, **updates, "job_id": job_id}
    upsert_job(job_id, merged)


def _text_to_local_vector(text: str, dim: int = NHP_LOCAL_EMBED_DIM) -> List[float]:
    if dim <= 0:
        raise ValueError("NHP_LOCAL_EMBED_DIM must be greater than 0")

    tokens = [tok.strip().lower() for tok in (text or "").split() if tok.strip()]
    if not tokens:
        tokens = ["<empty>"]

    vec = [0.0] * dim
    for idx, token in enumerate(tokens):
        digest = hashlib.blake2b(f"{idx}:{token}".encode("utf-8"), digest_size=16).digest()
        bucket = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        weight = 1.0 + (digest[5] / 255.0) * 0.25
        vec[bucket] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        vec = [float(v / norm) for v in vec]
    else:
        vec[0] = 1.0
    return vec


def _local_embed_fn(texts: List[str]) -> List[List[float]]:
    if not texts:
        return []
    return [_text_to_local_vector(t, dim=NHP_LOCAL_EMBED_DIM) for t in texts]


def _build_worker_product_repo() -> ProductVectorRepository:
    persist_dir = (
        os.getenv("CHROMA_PERSIST_DIR")
        or os.getenv("PRODUCT_CHROMA_DIR")
        or os.path.join(os.getenv("PIPELINE_DATA_DIR", "/app/data"), "chroma")
    )
    collection_name = os.getenv("NHP_PRODUCT_COLLECTION", "nhp_products")

    candidates = [
        {"persist_dir": persist_dir, "embed_fn": _local_embed_fn, "collection_name": collection_name},
        {"persist_dir": persist_dir, "embed_fn": _local_embed_fn},
    ]
    for kwargs in candidates:
        try:
            return ProductVectorRepository(**kwargs)
        except TypeError:
            continue

    return ProductVectorRepository(persist_dir, _local_embed_fn)


def _resolve_worker_product_repo() -> ProductVectorRepository:
    global _worker_product_repo

    from app.routers.products import _get_product_repo

    repo = _get_product_repo()
    if repo is not None:
        return repo

    if _worker_product_repo is None:
        _worker_product_repo = _build_worker_product_repo()

    return _worker_product_repo


def _execute_nhp_records_ingestion(job_id: str, records: List[ProductRecord]) -> dict:
    repo = _resolve_worker_product_repo()

    total_records = len(records)
    _persist_nhp_job(
        job_id,
        celery_task_id=getattr(ingest_nhp_records_task.request, "id", None)
        or getattr(ingest_nhp_xlsx_task.request, "id", None),
        status="RUNNING",
        stage="2/3 Building chunks & upserting products",
        progress_percent=20 if total_records > 0 else 100,
        records_total=total_records,
        records_processed=0,
        chunks_indexed=0,
        collection=repo.collection.name,
    )

    total_chunks = 0
    processed = 0
    resolved_record_kind: RecordKind = NHP_PRODUCT_KIND

    for start_idx in range(0, total_records, NHP_INGEST_BATCH_SIZE):
        batch = records[start_idx : start_idx + NHP_INGEST_BATCH_SIZE]

        for rec in batch:
            chunks = build_product_chunks(rec)
            if chunks:
                resolved_record_kind = resolve_record_kind(chunks, fallback=rec.record_kind)
                total_chunks += repo.upsert_product_chunks(rec.sku, chunks)
            processed += 1

        if processed % NHP_JOB_UPDATE_INTERVAL == 0 or processed == total_records:
            pct = 20 + int((processed / max(total_records, 1)) * 75)
            _persist_nhp_job(
                job_id,
                stage=f"2/3 Upserting products ({processed}/{total_records})",
                progress_percent=min(pct, 95),
                records_processed=processed,
                chunks_indexed=total_chunks,
                record_kind=resolved_record_kind,
            )

    result = {
        "status": "COMPLETED",
        "stage": "3/3 Completed",
        "progress_percent": 100,
        "records_total": total_records,
        "records_processed": total_records,
        "chunks_indexed": total_chunks,
        "collection": repo.collection.name,
        "record_kind": resolved_record_kind,
        "error_message": None,
    }
    _persist_nhp_job(job_id, **result)
    return result


@shared_task(bind=True, name="pipeline.ingest_nhp_xlsx")
def ingest_nhp_xlsx_task(
    self,
    job_id: str,
    temp_file_path: str,
    sheet_name: str,
    record_kind: str = NHP_PRODUCT_KIND,
):
    path_obj = Path(temp_file_path)
    try:
        _persist_nhp_job(
            job_id,
            celery_task_id=self.request.id,
            status="RUNNING",
            stage=f"1/3 Parsing Excel ({sheet_name})...",
            progress_percent=10,
        )

        if not path_obj.exists():
            raise FileNotFoundError(f"Temporary Excel file not found: {temp_file_path}")

        records = parse_xlsx_path_records(
            file_path=path_obj,
            sheet_name=sheet_name,
            record_kind=record_kind,
        )
        if not records:
            raise ValueError(f"No valid product rows found in sheet '{sheet_name}'")

        _persist_nhp_job(
            job_id,
            status="RUNNING",
            stage=f"2/3 Parsed {len(records)} rows; starting chunk & upsert...",
            progress_percent=15,
            records_total=len(records),
            records_processed=0,
        )

        return _execute_nhp_records_ingestion(job_id=job_id, records=records)

    except Exception as exc:
        _persist_nhp_job(
            job_id,
            status="FAILED",
            stage="FAILED during processing",
            error_message=str(exc),
        )
        raise
    finally:
        try:
            if path_obj.exists():
                path_obj.unlink()
        except OSError:
            pass


@shared_task(bind=True, name="pipeline.ingest_nhp_records")
def ingest_nhp_records_task(self, job_id: str, raw_records: List[dict]):
    try:
        _persist_nhp_job(
            job_id,
            celery_task_id=self.request.id,
            status="RUNNING",
            stage="1/3 Validating NHP product records...",
            progress_percent=10,
        )
        records = [ProductRecord(**item) for item in raw_records]
        return _execute_nhp_records_ingestion(job_id=job_id, records=records)
    except Exception as exc:
        _persist_nhp_job(
            job_id,
            status="FAILED",
            stage="FAILED during processing",
            error_message=str(exc),
        )
        raise
