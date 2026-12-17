from pathlib import Path
import pytest

from app.repositories import state_store


@pytest.fixture
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Mengisolasi penyimpanan state ke direktori sementara per test."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    # Sesuaikan nama atribut/env sesuai implementasi state_store.py dan config.py kamu
    monkeypatch.setenv("PIPELINE_DATA_DIR", str(data_dir))
    if hasattr(state_store, "DATA_DIR"):
        monkeypatch.setattr(state_store, "DATA_DIR", data_dir)
    if hasattr(state_store, "STATE_DIR"):
        monkeypatch.setattr(state_store, "STATE_DIR", data_dir)
    return data_dir


def test_create_and_get_job_state(isolated_data_dir: Path) -> None:
    """Memastikan record job tersimpan dan dapat dibaca kembali dengan field yang sesuai."""
    job_payload = {
        "job_id": "job-001",
        "status": "QUEUED",
        "source_system": "ERP",
        "target_system": "RAG_STORE",
        "source_type": "RUNBOOK",
        "domain": "INCIDENT_RUNBOOK",
        "records_expected": 10,
    }

    state_store.save_job(job_payload)
    loaded = state_store.get_job("job-001")

    assert loaded is not None
    assert loaded["job_id"] == "job-001"
    assert loaded["status"] == "QUEUED"
    assert loaded["domain"] == "INCIDENT_RUNBOOK"


def test_update_job_state_atomically(isolated_data_dir: Path) -> None:
    """Memastikan pembaruan status dan metrik job berjalan konsisten tanpa menyisakan file temp."""
    state_store.save_job({
        "job_id": "job-002",
        "status": "QUEUED",
        "records_expected": 5,
    })

    updated = state_store.update_job("job-002", {
        "status": "COMPLETED",
        "chunks_created": 4,
        "dq_score": 92.5,
    })

    assert updated is not None
    assert updated["status"] == "COMPLETED"
    assert updated["chunks_created"] == 4
    assert updated["dq_score"] == 92.5

    # Pastikan tidak ada file sementara (.tmp) yang tertinggal setelah atomic replace
    leftover_temps = list(isolated_data_dir.rglob("*.tmp"))
    assert leftover_temps == []


def test_get_missing_job_returns_none(isolated_data_dir: Path) -> None:
    """Memastikan pencarian job_id yang tidak ada mengembalikan None secara aman."""
    assert state_store.get_job("job-tidak-ada") is None
