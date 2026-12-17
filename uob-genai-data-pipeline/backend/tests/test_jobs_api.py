from typing import Any, Dict
from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.routers import jobs as jobs_router


@pytest.fixture
def client() -> TestClient:
    """Menyediakan TestClient untuk menguji endpoint FastAPI secara sinkron."""
    return TestClient(app)


def test_health_endpoint(client: TestClient) -> None:
    """Memastikan endpoint health check merespons 200 OK."""
    response = client.get("/health")
    assert response.status_code == 200


def test_post_ingest_returns_202_accepted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Memastikan POST /api/ingest mengembalikan 202 Accepted dengan status QUEUED."""
    def fake_create_ingest_job(payload: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "job_id": "job-api-101",
            "celery_task_id": "task-api-101",
            "status": "QUEUED",
            "domain": payload.get("domain", "GENERAL"),
        }

    monkeypatch.setattr(jobs_router, "create_ingest_job", fake_create_ingest_job, raising=False)

    body = {
        "source_system": "GITLAB",
        "target_system": "CHROMA",
        "source_type": "RUNBOOK",
        "domain": "INCIDENT_RUNBOOK",
        "records_expected": 3,
        "chunk_size": 100,
        "overlap": 20,
        "content": "Langkah eskalasi insiden saat worker antrean melambat.",
    }

    response = client.post("/api/ingest", json=body)

    assert response.status_code == 202
    data = response.json()
    assert data["job_id"] == "job-api-101"
    assert data["status"] == "QUEUED"


def test_get_job_not_found_returns_404(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Memastikan GET /api/jobs/{job_id} mengembalikan 404 jika job tidak ditemukan."""
    monkeypatch.setattr(jobs_router, "get_job", lambda _job_id: None, raising=False)

    response = client.get("/api/jobs/job-tidak-ada")

    assert response.status_code == 404


def test_post_ingest_invalid_overlap_returns_422(client: TestClient) -> None:
    """Memastikan validasi Pydantic menolak overlap yang lebih besar atau sama dengan chunk_size."""
    invalid_body = {
        "source_system": "GITLAB",
        "target_system": "CHROMA",
        "source_type": "RUNBOOK",
        "domain": "INCIDENT_RUNBOOK",
        "records_expected": 1,
        "chunk_size": 50,
        "overlap": 50,
        "content": "Teks uji validasi overlap.",
    }

    response = client.post("/api/ingest", json=invalid_body)

    assert response.status_code == 422
