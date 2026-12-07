from typing import Optional

from fastapi import APIRouter, Query

from app.models.chunk import RagChunk, VectorSearchResult
from app.services.search import get_chunks_filtered, search_semantic_chunks

router = APIRouter(prefix="/api", tags=["RAG Chunks"])


@router.get("/chunks", response_model=list[RagChunk])
def get_rag_chunks(job_id: Optional[str] = None, domain: Optional[str] = None):
    return get_chunks_filtered(job_id=job_id, domain=domain)


@router.get(
    "/search",
    response_model=list[VectorSearchResult],
    summary="Pencarian semantik di Vector DB (ChromaDB)",
    description="Melakukan query embedding dan mengambil chunk paling mirip dari ChromaDB beserta skor jarak (distance) dan metadata.",
)
def search_rag_vectors(
    q: str = Query(
        ...,
        min_length=2,
        description="Kata kunci atau pertanyaan untuk dicari kemiripan semantiknya.",
    ),
    top_k: int = Query(
        default=3,
        ge=1,
        le=10,
        description="Jumlah chunk teratas yang dikembalikan.",
    ),
    domain: Optional[str] = Query(default=None, description="Filter domain opsional."),
    job_id: Optional[str] = Query(default=None, description="Filter job_id opsional."),
):
    return search_semantic_chunks(query=q, top_k=top_k, domain=domain, job_id=job_id)
