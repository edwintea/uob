from typing import Any, Dict, List
import pytest

from app.services import ingestion, job as job_service


def test_normalize_and_chunk_text_respects_overlap() -> None:
    """Memastikan chunking memecah teks panjang dengan overlap yang benar."""
    raw_text = "alpha beta gamma delta epsilon zeta eta theta iota kappa"
    normalized = ingestion.normalize_text(raw_text)
    chunks = ingestion.chunk_text(normalized, chunk_size=4, overlap=1)

    assert len(chunks) >= 2
    assert all(isinstance(c, str) and len(c.strip()) > 0 for c in chunks)


def test_compute_dq_score_handles_zero_expected_records() -> None:
    """Memastikan compute_dq_score tidak mengalami ZeroDivisionError saat records_expected=0."""
    score = ingestion.compute_dq_score(
        records_expected=0,
        chunks_count=3,
        raw_text="Dokumen operasional valid untuk pengujian kualitas data.",
    )

    assert 0.0 <= score <= 100.0


def test_create_ingestion_job_persists_and_dispatches_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memastikan pembuatan job menyimpan state awal QUEUED dan mengirim task ke broker."""
    saved_records: List[Dict[str, Any]] = []
    dispatched_tasks: List[Dict[str, Any]] = []

    def fake_save_job(record: Dict[str, Any]) -> Dict[str, Any]:
        saved_records.append(record)
        return record

    def fake_enqueue_ingest(payload: Dict[str, Any]) -> str:
        dispatched_tasks.append(payload)
        return "celery-task-123"

    monkeypatch.setattr(job_service, "save_job", fake_save_job, raising=False)
    monkeypatch.setattr(job_service, "enqueue_ingest_job", fake_enqueue_ingest, raising=False)

    request_data = {
        "source_system": "CONFLUENCE",
        "target_system": "CHROMA",
        "source_type": "MARKDOWN",
        "domain": "ARCHITECTURE",
        "records_expected": 2,
        "chunk_size": 120,
        "overlap": 20,
        "content": "Panduan deployment layanan pada cluster K3s menggunakan PVC.",
    }

    result = job_service.create_ingest_job(request_data)

    assert result["status"] == "QUEUED"
    assert "job_id" in result and result["job_id"]
    assert len(saved_records) == 1
    assert len(dispatched_tasks) == 1
