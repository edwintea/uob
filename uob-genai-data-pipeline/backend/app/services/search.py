from typing import Any, Dict, List, Optional

from app.repositories.state_store import list_chunks
from app.repositories.vector_repo import search_vectors


def get_chunks_filtered(
    job_id: Optional[str] = None,
    domain: Optional[str] = None,
) -> List[Dict[str, Any]]:
    return list_chunks(job_id=job_id, domain=domain)


def search_semantic_chunks(
    query: str,
    top_k: int = 3,
    domain: Optional[str] = None,
    job_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    return search_vectors(query=query, top_k=top_k, domain=domain, job_id=job_id)
