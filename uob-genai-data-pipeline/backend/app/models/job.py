from typing import Literal, Optional
from pydantic import BaseModel, Field

SourceType = Literal["API_FEED", "SFTP_BATCH_FILE", "POLICY_DOC"]
DomainTag = Literal["OPERATIONS_SOP", "PRODUCT_GUIDE", "INCIDENT_RUNBOOK", "TRADE_COMPLIANCE"]
JobStatus = Literal["QUEUED", "RUNNING", "COMPLETED", "FAILED"]


class IngestRequest(BaseModel):
    source_system: str = Field(..., min_length=2, example="CORE_DOC_REPO")
    target_system: str = Field(default="GENAI_RAG_STORE")
    source_type: SourceType = "POLICY_DOC"
    domain: DomainTag = "OPERATIONS_SOP"
    document_title: str = Field(..., min_length=3, example="FX Settlement Exception Handling SOP")
    raw_content: str = Field(..., min_length=10)
    records_expected: int = Field(default=1, ge=1)
    chunk_size: int = Field(default=350, ge=100, le=1500)
    overlap: int = Field(default=50, ge=0, le=300)


class IngestResponse(BaseModel):
    job_id: str
    celery_task_id: Optional[str] = None
    status: JobStatus
    stage: str
    message: str


class JobSummary(BaseModel):
    job_id: str
    celery_task_id: Optional[str] = None
    source_system: str
    target_system: str
    source_type: SourceType
    domain: DomainTag
    document_title: str
    status: JobStatus
    stage: str
    records_expected: int
    records_processed: int
    dq_score: float
    chunks_created: int
    error_message: Optional[str] = None
    created_at: str
    updated_at: str
