from typing import Any, Dict, List
from pydantic import BaseModel

from app.models.job import DomainTag, JobSummary


class RagChunk(BaseModel):
    chunk_id: str
    job_id: str
    document_title: str
    domain: DomainTag
    source_system: str
    chunk_index: int
    text: str
    metadata: Dict[str, Any]


class PipelineOverview(BaseModel):
    total_jobs: int
    completed_jobs: int
    running_or_queued_jobs: int
    failed_jobs: int
    total_rag_chunks: int
    avg_dq_score: float
    jobs: List[JobSummary]


class VectorSearchResult(BaseModel):
    chunk_id: str
    text: str
    distance: float
    metadata: Dict[str, Any]
