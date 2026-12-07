import re
import uuid
from typing import Any, Dict, List


def normalize_text(raw: str) -> str:
    cleaned = re.sub(r"\r\n", "\n", raw)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def chunk_text(text: str, chunk_size: int, overlap: int) -> List[str]:
    words = text.split()
    if not words:
        return []
    safe_overlap = min(max(0, overlap), max(0, chunk_size - 1))
    step = max(1, chunk_size - safe_overlap)
    chunks: List[str] = []
    for start in range(0, len(words), step):
        piece = " ".join(words[start : start + chunk_size]).strip()
        if piece:
            chunks.append(piece)
        if start + chunk_size >= len(words):
            break
    return chunks


def compute_dq_score(normalized: str, records_expected: int, chunks_count: int) -> tuple[float, int]:
    has_content = 1.0 if len(normalized) >= 20 else 0.5
    has_chunks = 1.0 if chunks_count > 0 else 0.0
    records_processed = max(1, min(records_expected, chunks_count if chunks_count > 0 else 1))
    reconciliation_ratio = min(1.0, records_processed / max(1, records_expected))
    score = round(
        ((has_content * 0.35) + (has_chunks * 0.35) + (reconciliation_ratio * 0.30)) * 100,
        1,
    )
    return score, records_processed


def build_enriched_chunks(
    job_id: str,
    payload: Dict[str, Any],
    raw_chunks: List[str],
    dq_score: float,
) -> List[Dict[str, Any]]:
    enriched: List[Dict[str, Any]] = []
    for idx, text_piece in enumerate(raw_chunks):
        enriched.append(
            {
                "chunk_id": f"chk-{uuid.uuid4().hex[:8]}",
                "job_id": job_id,
                "document_title": payload["document_title"],
                "domain": payload["domain"],
                "source_system": payload["source_system"],
                "chunk_index": idx,
                "text": text_piece,
                "metadata": {
                    "target_system": payload.get("target_system", "GENAI_RAG_STORE"),
                    "source_type": payload["source_type"],
                    "word_count": len(text_piece.split()),
                    "dq_score": dq_score,
                    "rag_ready": True,
                },
            }
        )
    return enriched
