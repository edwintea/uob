from typing import Any, Dict

from app.workers.tasks import ingest_and_prepare_rag


class BrokerDispatchError(RuntimeError):
    """Dilempar ketika task gagal dikirim ke broker/backend antrean."""


def dispatch_ingestion_job(job_id: str, payload: Dict[str, Any]) -> str:
    try:
        async_result = ingest_and_prepare_rag.delay(job_id, payload)
        return str(async_result.id)
    except Exception as exc:
        raise BrokerDispatchError(f"Broker dispatch error: {exc}") from exc
